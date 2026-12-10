"""UML generation: static Mermaid diagrams + one small cached Gemini call for overview and key flows."""

import json
from datetime import UTC, datetime

from app.core.config import Settings
from app.models.codemap import CodeMap
from app.models.feature import Feature
from app.models.uml import Diagram, UmlResponse
from app.prompts import get_prompt
from app.services.llm.backend import LLMConfigError, LLMError
from app.services.llm.service import LLMService
from app.services.uml.diagrams import build_route_index, class_diagram, component_diagram, sequence_diagrams
from app.services.uml.schema import UmlSummaryOutput

PROMPT = "uml_summary"
SYSTEM_PROMPT = "uml_summary_system"


def _fallback_overview(f: Feature) -> str:
    return f"{f.name}: {len(f.routes)} routes, {len(f.models)} models, {len(f.components)} components."


def _summary_payload(cm: CodeMap, f: Feature, diagrams: list[Diagram]) -> str:
    files = set(f.files)
    tables = sorted({t for q in cm.sql_queries if q.file in files for t in q.tables})
    return json.dumps(
        {
            "feature": f.name,
            "description": f.description,
            "routes": [f"{r.method} {r.path}" + (f" -> {r.handler}" if r.handler else "") for r in f.routes[:15]],
            "models": f.models[:10],
            "components": f.components[:12],
            "hooks": f.hooks[:8],
            "tables": tables[:8],
            "diagrams": [d.title for d in diagrams],
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )


class UmlGenerator:
    def __init__(self, llm: LLMService | None, settings: Settings) -> None:
        self.llm = llm
        self.settings = settings

    async def generate(self, cm: CodeMap, feature: Feature) -> UmlResponse:
        index = build_route_index(cm)
        diagrams: list[Diagram] = []
        for d in (class_diagram(cm, feature), component_diagram(cm, feature, index)):
            if d is not None:
                diagrams.append(d)
        diagrams.extend(sequence_diagrams(cm, feature, index))

        warnings: list[str] = []
        overview = _fallback_overview(feature)
        flows = [f"{r.method} {r.path}" for r in feature.routes[:4]]
        source, model, cached = "heuristic", None, False

        if not diagrams:
            warnings.append("No diagrams could be built: this feature has no models, routes, services or components.")
        elif self.llm is None:
            warnings.append("No LLM configured; overview was generated without Gemini.")
        else:
            try:
                template = get_prompt(PROMPT)
                hashes = {f.path: f.hash for f in cm.files}
                resp = await self.llm.generate_structured(
                    template.render(summary=_summary_payload(cm, feature, diagrams)),
                    UmlSummaryOutput,
                    system=get_prompt(SYSTEM_PROMPT).render(),
                    prompt_id=template.id,
                    file_hashes=[hashes[p] for p in feature.files if p in hashes],
                )
                overview = " ".join(resp.data.overview.split())[:600] or overview
                flows = [" ".join(x.split())[:120] for x in resp.data.key_flows[:4] if x.strip()] or flows
                source, model, cached = "llm", resp.meta.model, resp.meta.cached
            except LLMConfigError:
                warnings.append("Gemini is not configured (set GEMINI_API_KEY); overview was generated without it.")
            except LLMError as exc:
                warnings.append(f"Gemini call failed; overview was generated without it: {exc}")

        return UmlResponse(
            project_id=cm.project_id, feature_id=feature.id, feature_name=feature.name,
            fingerprint=cm.fingerprint, overview=overview, key_flows=flows, diagrams=diagrams,
            source=source, model=model, cached=cached, warnings=warnings,  # type: ignore[arg-type]
            generated_at=datetime.now(UTC),
        )