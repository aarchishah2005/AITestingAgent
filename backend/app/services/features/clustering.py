"""Heuristic feature clustering from a CodeMap. Pure Python, no LLM.

File key priority: feature/page folder > route prefix > file-name token > role-folder name.
Unkeyed files join the single cluster they connect to (imports + frontend->backend API calls);
files touching 2+ clusters, entry files and widely imported helpers become shared code.
"""

import posixpath
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.models.codemap import CodeMap, RouteInfo

GENERIC_NAMES = frozenset(
    {
        "app", "main", "index", "server", "db", "database", "config", "client", "api", "utils", "util",
        "helpers", "helper", "lib", "constants", "types", "routes", "router", "layout", "root", "store",
        "setup", "common", "shared", "core", "base", "logger", "middleware",
    }
)
ENTRY_NAMES = frozenset({"app", "main", "index", "server"})
SUFFIX_WORDS = frozenset(
    {
        "controller", "controllers", "service", "services", "route", "routes", "router", "model", "models",
        "schema", "repository", "repo", "list", "card", "form", "page", "view", "screen", "detail", "details",
        "item", "items", "table", "modal", "dialog", "container", "component", "provider", "context", "hook",
        "slice", "handler", "handlers", "dto", "entity", "manager",
    }
)
FEATURE_DIRS = frozenset({"features", "modules", "domains", "pages", "views", "screens"})
UTILITY_DIRS = frozenset({"middleware", "middlewares", "utils", "util", "helpers", "lib", "config", "common", "shared", "core", "types"})
ROLE_DIRS = frozenset({"routes", "controllers", "services", "models", "components", "hooks", "store", "context", "contexts", "redux", "repositories", "schemas"})
SKIP_SEGMENTS = frozenset({"api", "rest", "public"})
BACKEND_ROLES = frozenset({"route", "controller", "service", "model"})
SHARED_ROLES = frozenset({"service", "hook", "other", "component"})
_EXCLUDED_RE = re.compile(
    r"(\.(test|spec)\.[cm]?[jt]sx?$)|(/(__tests__|__mocks__|tests?|e2e|cypress|mocks?)/)|(\.config\.[cm]?[jt]s$)|(\.d\.ts$)",
    re.I,
)


@dataclass
class Cluster:
    key: str
    files: set[str] = field(default_factory=set)
    routes: list[RouteInfo] = field(default_factory=list)
    api_links: set[str] = field(default_factory=set)


@dataclass
class ClusteringResult:
    clusters: list[Cluster]
    shared_files: list[str]
    shared_routes: list[RouteInfo]
    warnings: list[str]


# ----------------------------------------------------------------- name helpers
def split_words(text: str) -> list[str]:
    text = re.sub(r"[-_.\s]+", " ", text)
    words: list[str] = []
    for chunk in text.split():
        words.extend(w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", chunk))
    return words


def singular(word: str) -> str:
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("sses", "shes", "ches", "xes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")) and len(word) > 3:
        return word[:-1]
    return word


def normalize_key(text: str) -> str | None:
    words = split_words(text)
    if not words:
        return None
    words[-1] = singular(words[-1])
    return "-".join(words)


def name_key(stem: str) -> str | None:
    words = split_words(stem)
    if len(words) > 1 and words[0] == "use":
        words = words[1:]
    while len(words) > 1 and words[-1] in SUFFIX_WORDS:
        words = words[:-1]
    if not words or (len(words) == 1 and (words[0] in SUFFIX_WORDS or words[0] in GENERIC_NAMES)):
        return None
    words[-1] = singular(words[-1])
    key = "-".join(words)
    return None if key in GENERIC_NAMES else key


def route_key(path: str) -> str | None:
    for seg in path.split("/"):
        if not seg or seg.startswith((":", "{", "*")) or seg.lower() in SKIP_SEGMENTS or re.fullmatch(r"v\d+", seg.lower()):
            continue
        key = normalize_key(seg)
        if key:
            return key
    return None


def is_excluded(path: str) -> bool:
    return bool(_EXCLUDED_RE.search("/" + path))


def file_key(path: str, route_keys: Counter[str]) -> str | None:
    parts = path.split("/")
    stem = posixpath.splitext(parts[-1])[0]
    dirs = parts[:-1]
    for i, d in enumerate(dirs):
        if d.lower() in FEATURE_DIRS and i + 1 < len(dirs):
            return normalize_key(dirs[i + 1])
    if stem.lower() in ENTRY_NAMES or any(d.lower() in UTILITY_DIRS for d in dirs):
        return None
    if route_keys:
        return route_keys.most_common(1)[0][0]
    key = name_key(stem)
    if key:
        return key
    if len(dirs) >= 2 and dirs[-2].lower() in ROLE_DIRS and dirs[-1].lower() not in ROLE_DIRS | UTILITY_DIRS:
        return normalize_key(dirs[-1])
    return None


def title_from_key(key: str) -> str:
    return key.replace("-", " ").title()


# ------------------------------------------------------------ api url matching
def url_segments(url: str) -> list[str]:
    u = re.sub(r"^[A-Za-z][\w+.-]*://[^/]+", "", url.strip().strip("`'\""))
    u = re.sub(r"^\{[^}/]*\}(?=/)", "", u)
    u = re.split(r"[?#]", u, maxsplit=1)[0]
    return ["*" if s.startswith((":", "{")) or "{" in s else s.lower() for s in u.split("/") if s]


def _match(call: list[str], route: list[str]) -> bool:
    return len(call) == len(route) and all(a == b or a == "*" or b == "*" for a, b in zip(call, route))


def _suffix_match(call: list[str], route: list[str]) -> bool:
    n = len(call)
    return 0 < n < len(route) and any(s != "*" for s in call) and all(a == b or a == "*" for a, b in zip(call, route[-n:]))


def _match_routes(method: str, call: list[str], index: list[tuple[RouteInfo, list[str], str]]) -> list[str]:
    pool = [e for e in index if _match(call, e[1])] or [e for e in index if _suffix_match(call, e[1])]
    same = [e for e in pool if e[0].method in (method.upper(), "ALL")]
    return sorted({e[2] for e in (same or pool)})


# --------------------------------------------------------------------- driver
def cluster_codemap(cm: CodeMap, *, max_clusters: int = 60, shared_min_clusters: int = 3) -> ClusteringResult:
    files = {f.path: f for f in cm.files if not is_excluded(f.path)}
    routes_by_file: dict[str, list[RouteInfo]] = defaultdict(list)
    for r in cm.routes:
        if r.file in files:
            routes_by_file[r.file].append(r)

    assign: dict[str, str] = {}
    shared: set[str] = set()
    unkeyed: list[str] = []
    for path in files:
        keys = Counter(k for r in routes_by_file.get(path, []) if (k := route_key(r.full_path)))
        key = file_key(path, keys)
        stem = posixpath.splitext(posixpath.basename(path))[0].lower()
        if key:
            assign[path] = key
        elif stem in ENTRY_NAMES:
            shared.add(path)
        else:
            unkeyed.append(path)

    adj: dict[str, set[str]] = defaultdict(set)
    importers: dict[str, set[str]] = defaultdict(set)
    for e in cm.dependency_graph:
        if e.source in files and e.target in files:
            adj[e.source].add(e.target)
            adj[e.target].add(e.source)
            importers[e.target].add(e.source)

    # frontend file -> backend clusters it calls
    route_index = [
        (r, url_segments(r.full_path), route_key(r.full_path) or assign.get(r.file, ""))
        for r in cm.routes
        if r.file in files
    ]
    route_index = [e for e in route_index if e[2]]
    file_links: dict[str, set[str]] = defaultdict(set)
    for call in cm.api_calls:
        if call.file in files:
            segs = url_segments(call.url)
            if segs:
                file_links[call.file].update(_match_routes(call.method, segs, route_index))

    pending = unkeyed
    for _ in range(3):
        remaining: list[str] = []
        changed = False
        for path in pending:
            neigh = {assign[n] for n in adj[path] if n in assign} | file_links.get(path, set())
            if len(neigh) == 1:
                assign[path] = next(iter(neigh))
                changed = True
            elif len(neigh) >= 2:
                shared.add(path)
            else:
                remaining.append(path)
        pending = remaining
        if not changed:
            break
    shared.update(pending)

    for path, key in list(assign.items()):  # widely imported helpers/components -> shared
        if files[path].role in SHARED_ROLES:
            users = {assign[i] for i in importers.get(path, ()) if i in assign and assign[i] != key}
            if len(users) >= shared_min_clusters:
                shared.add(path)
                del assign[path]

    clusters: dict[str, Cluster] = {}
    for path, key in assign.items():
        clusters.setdefault(key, Cluster(key)).files.add(path)
    shared_routes: list[RouteInfo] = []
    for r in cm.routes:
        if r.file not in files:
            continue
        key = route_key(r.full_path) or assign.get(r.file)
        if key:
            clusters.setdefault(key, Cluster(key)).routes.append(r)
        else:
            shared_routes.append(r)

    for path, targets in file_links.items():
        src = assign.get(path)
        if src in clusters:
            clusters[src].api_links.update(t for t in targets if t != src and t in clusters)

    for key, c in list(clusters.items()):  # UI-only cluster calling exactly one backend cluster -> merge
        if key not in clusters or c.routes or any(files[f].role in BACKEND_ROLES for f in c.files if f in files):
            continue
        if len(c.api_links) == 1:
            target = clusters[next(iter(c.api_links))]
            target.files |= c.files
            target.api_links |= c.api_links - {target.key}
            del clusters[key]
            for other in clusters.values():
                if key in other.api_links:
                    other.api_links.discard(key)
                    if other.key != target.key:
                        other.api_links.add(target.key)

    for c in clusters.values():
        c.files |= {r.file for r in c.routes}

    ordered = sorted(clusters.values(), key=lambda c: (-(len(c.files) + len(c.routes)), c.key))
    warnings: list[str] = []
    if len(ordered) > max_clusters:
        extra, ordered = ordered[max_clusters:], ordered[:max_clusters]
        for c in extra:
            shared.update(c.files)
            shared_routes.extend(c.routes)
        warnings.append(f"{len(extra)} small clusters were folded into shared code (limit {max_clusters}).")
    return ClusteringResult(ordered, sorted(shared), shared_routes, warnings)