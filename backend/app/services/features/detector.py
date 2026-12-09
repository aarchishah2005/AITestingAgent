"""Feature detection: heuristic clusters -> compact summary -> Gemini (name/merge/split/flag shared)."""

import re
from collections import defaultdict
from datetime import UTC, datetime

from app.core.config import Settings
from app.models.codemap import CodeMap, RouteInfo
from app.models.feature import Feature, FeaturesResponse, FeatureRoute, SharedCode
from app.prompts import get_prompt
from app.services.features.clustering import Cluster, ClusteringResult, cluster_codemap, title_from_key
from app.services.features.schema import FeatureDetectionOutput
from app.services.features.summary import build_summary
from app.services.llm.backend import LLMConfigError, LLMError
from app.services.llm.service import LLMService

PROMPT = "feature_detection"
SYSTEM_PROMPT = "feature_detection_system"


def _to_route(r: RouteInfo) -> FeatureRoute:
    return FeatureRoute(method=r.method, path=r.full_path, file=r.file, line=r.line, handler=r.handler)


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "feature"


def _assign_ids(features: list[Feature]) -> None:
    seen: dict[str, int] = {}
    for f in features:
        base = _slug(f.name)
        seen[base] = seen.get(base, 0) + 1
        f.id = base if seen[base] == 1 else f"{base}-{seen[base]}"


class _Index:
    def __init__(self, cm: CodeMap) -> None:
        self.models: dict[str, list[str]] = defaultdict(list)
        self.components: dict[str, list[str]] = defaultdict(list)
        self.hooks: dict[str, list[str]] = defaultdict(list)
        for m in cm.models:
            self.models[m.file].append(m.name)
        for c in cm.components:
            self.components[c.file].append(c.name)
        for h in cm.hooks:
            self.hooks[h.file].append(h.name)

    def build(
        self, *, name: str, description: str, files: set[str], routes: list[RouteInfo],
        cluster_ids: list[str], source: str,
    ) -> Feature:
        ordered = sorted(files)

        def collect(table: dict[str, list[str]]) -> list[str]:
            return list(dict.fromkeys(n for f in ordered for n in table.get(f, [])))

        return Feature(
            id="", name=name, description=description, files=ordered,
            routes=[_to_route(r) for r in routes], models=collect(self.models),
            components=collect(self.components), hooks=collect(self.hooks),
            file_count=len(ordered), source=source, cluster_ids=cluster_ids,  # type: ignore[arg-type]
        )


def _auto_description(c: Cluster) -> str:
    return f"{len(c.files)} files and {len(c.routes)} API routes grouped by naming and imports."


def heuristic_features(result: ClusteringResult, cm: CodeMap) -> tuple[list[Feature], SharedCode]:
    idx = _Index(cm)
    features = [
        idx.build(
            name=title_from_key(c.key), description=_auto_description(c), files=c.files,
            routes=c.routes, cluster_ids=[c.key], source="heuristic",
        )
        for c in result.clusters
    ]
    _assign_ids(features)
    shared = SharedCode(
        files=list(result.shared_files), routes=[_to_route(r) for r in result.shared_routes],
        note="Entry points and helpers used across features.",
    )
    return features, shared


def apply_plan(
    plan: FeatureDetectionOutput, result: ClusteringResult, cm: CodeMap
) -> tuple[list[Feature], SharedCode, list[str]]:
    """Validate and apply the LLM grouping. Unknown ids/files are dropped; uncovered clusters fall back."""
    idx = _Index(cm)
    by_id = {c.key: c for c in result.clusters}
    warnings: list[str] = []

    unknown = sorted({i for i in plan.shared_cluster_ids if i not in by_id})
    if unknown:
        warnings.append(f"LLM referenced unknown shared cluster ids: {', '.join(unknown)}")
    shared_ids = [i for i in dict.fromkeys(plan.shared_cluster_ids) if i in by_id]
    shared_set = set(shared_ids)

    entries: list[tuple[str, str, list[str], list[str]]] = []
    for lf in plan.features:
        ids = [i for i in dict.fromkeys(lf.cluster_ids) if i in by_id and i not in shared_set]
        name = " ".join(lf.name.split())[:60]
        if not ids or not name:
            warnings.append(f"Ignored LLM feature '{lf.name}': no valid cluster ids.")
            continue
        entries.append((name, " ".join(lf.description.split())[:200], ids, lf.files))

    built: dict[int, Feature] = {}
    claimed: set[str] = set()
    touched: set[str] = set()
    for pos, (name, desc, ids, wanted) in enumerate(entries):  # pass 1: explicit splits
        if not wanted:
            continue
        pool_files = set().union(*(by_id[i].files for i in ids))
        pool_routes = [r for i in ids for r in by_id[i].routes]
        files = {f for f in wanted if f in pool_files} - claimed
        if not files:
            warnings.append(f"Ignored split feature '{name}': none of its files were valid.")
            continue
        claimed |= files
        touched.update(ids)
        built[pos] = idx.build(
            name=name, description=desc, files=files, routes=[r for r in pool_routes if r.file in files],
            cluster_ids=ids, source="llm",
        )

    covered: set[str] = set()
    for pos, (name, desc, ids, wanted) in enumerate(entries):  # pass 2: whole/merged clusters
        if wanted:
            continue
        ids = [i for i in ids if i not in covered]
        if not ids:
            warnings.append(f"Ignored duplicate feature '{name}'.")
            continue
        covered.update(ids)
        files = set().union(*(by_id[i].files for i in ids)) - claimed
        routes = [r for i in ids for r in by_id[i].routes if r.file not in claimed]
        if files or routes:
            built[pos] = idx.build(
                name=name, description=desc, files=files, routes=routes, cluster_ids=ids, source="llm"
            )

    features = [built[p] for p in sorted(built)]
    omitted: list[str] = []
    for c in result.clusters:  # coverage guarantee
        if c.key in shared_set or c.key in covered:
            continue
        files = c.files - claimed
        routes = [r for r in c.routes if r.file not in claimed]
        if not files and not routes:
            continue
        if c.key not in touched:
            omitted.append(c.key)
        title = title_from_key(c.key) + (" (other)" if c.key in touched else "")
        features.append(
            idx.build(
                name=title, description=_auto_description(c), files=files, routes=routes,
                cluster_ids=[c.key], source="heuristic",
            )
        )
    if omitted:
        warnings.append(f"LLM omitted clusters, grouped heuristically: {', '.join(omitted)}")
    _assign_ids(features)

    shared_files = set(result.shared_files)
    shared_routes = list(result.shared_routes)
    for i in shared_ids:
        shared_files |= by_id[i].files
        shared_routes += by_id[i].routes
    shared = SharedCode(
        files=sorted(shared_files), routes=[_to_route(r) for r in shared_routes],
        note=" ".join(plan.shared_note.split())[:200],
    )
    return features, shared, warnings


class FeatureDetector:
    def __init__(self, llm: LLMService | None, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def detect(self, cm: CodeMap) -> FeaturesResponse:
        result = cluster_codemap(
            cm, max_clusters=self.settings.feature_max_clusters,
            shared_min_clusters=self.settings.feature_shared_min_clusters,
        )
        warnings = list(result.warnings)
        features: list[Feature] | None = None
        shared = SharedCode()
        model: str | None = None
        cached = False

        if not result.clusters:
            warnings.append("No routes, models or components were found, so no features could be detected.")
            features = []
        elif self.llm is None:
            warnings.append("No LLM configured; used heuristic grouping.")
        else:
            try:
                summary = build_summary(cm, result)
                template = get_prompt(PROMPT)
                resp = await self.llm.generate_structured(
                    template.render(summary=summary.text),
                    FeatureDetectionOutput,
                    system=get_prompt(SYSTEM_PROMPT).render(),
                    prompt_id=template.id,
                    file_hashes=summary.file_hashes,
                )
                features, shared, extra = apply_plan(resp.data, result, cm)
                warnings.extend(extra)
                model, cached = resp.meta.model, resp.meta.cached
            except LLMConfigError:
                warnings.append("Gemini is not configured (set GEMINI_API_KEY); used heuristic grouping.")
            except LLMError as exc:
                warnings.append(f"Gemini call failed; used heuristic grouping: {exc}")

        if features is None:
            features, shared = heuristic_features(result, cm)
        source = "llm" if any(f.source == "llm" for f in features) else "heuristic"
        return FeaturesResponse(
            project_id=cm.project_id, fingerprint=cm.fingerprint, features=features, shared=shared,
            source=source, model=model, cached=cached, warnings=warnings,  # type: ignore[arg-type]
            generated_at=datetime.now(UTC),
        )