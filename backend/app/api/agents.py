import posixpath
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi import Path as PathParam
from pydantic import Field

from app.agents.context import AgentContext, SandboxClient, SandboxPort
from app.agents.contract import AgentResult
from app.agents.registry import AgentRegistry, registry as default_registry
from app.agents.runner import run_agent
from app.api.codemap import get_codemap_repo
from app.api.deps import require_project
from app.api.features import get_feature_repo, get_llm
from app.core.config import Settings, get_settings
from app.models.base import CamelModel
from app.models.feature import FeaturesResponse
from app.models.stack import StackProfile
from app.services.analyzer import resolve_project_root
from app.services.codemap_service import WorkspaceMissingError, ensure_codemap
from app.services.llm import LLMService

router = APIRouter(prefix="/api/projects/{project_id}/agents", tags=["agents"])
NAME_PATTERN = r"^[a-z][a-z0-9_]{0,40}$"


def get_registry() -> AgentRegistry:
    return default_registry


def get_sandbox() -> SandboxPort:
    return SandboxClient()


class RunAgentRequest(CamelModel):
    scope_files: list[str] | None = Field(default=None, max_length=5000)
    feature_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,80}$")


class AgentInfo(CamelModel):
    name: str
    description: str
    applicable: bool
    reason: str | None = None


async def _scope(body: RunAgentRequest | None, project_id: str, root: Any, feature_repo: Any) -> list[str] | None:
    paths: list[str] | None = None
    if body and body.feature_id:
        stored = await feature_repo.get(project_id)
        if stored is None:
            raise HTTPException(409, {"code": "features_not_ready", "message": "Run POST /uml/start first."})
        features = FeaturesResponse.model_validate(stored["response"])
        feature = next((f for f in features.features if f.id == body.feature_id), None)
        if feature is None:
            raise HTTPException(404, "Feature not found.")
        paths = list(feature.files)
    if body and body.scope_files is not None:
        paths = (paths or []) + body.scope_files
    if paths is None:
        return None
    clean: list[str] = []
    bad: list[str] = []
    root_resolved = root.resolve()
    for p in dict.fromkeys(paths):
        n = posixpath.normpath(p.replace("\\", "/"))
        target = root / n
        if n.startswith(("/", "..")) or n == "." or not target.is_file() or not target.resolve().is_relative_to(root_resolved):
            bad.append(p)
        else:
            clean.append(n)
    if bad or not clean:
        raise HTTPException(422, {"code": "invalid_scope", "message": f"Unknown or empty scope: {bad[:5]}"})
    return clean


async def _context(
    project: dict[str, Any], body: RunAgentRequest | None, settings: Settings, cm_repo: Any,
    feature_repo: Any, llm: LLMService, sandbox: SandboxPort,
) -> AgentContext:
    try:
        cm = await ensure_codemap(project, settings, cm_repo)
    except WorkspaceMissingError as exc:
        raise HTTPException(410, "Workspace no longer exists. Please upload again.") from exc
    root = resolve_project_root(settings.workspaces_dir / project["_id"])
    return AgentContext(
        project_id=project["_id"], root=root, stack_profile=StackProfile.model_validate(project["stack"]),
        code_map=cm, sandbox=sandbox, settings=settings, llm=llm,
        scope_files=await _scope(body, project["_id"], root, feature_repo),
    )


@router.get("", response_model=list[AgentInfo])
async def list_agents(
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    cm_repo: Any = Depends(get_codemap_repo),
    feature_repo: Any = Depends(get_feature_repo),
    llm: LLMService = Depends(get_llm),
    sandbox: SandboxPort = Depends(get_sandbox),
    reg: AgentRegistry = Depends(get_registry),
) -> list[AgentInfo]:
    ctx = await _context(project, None, settings, cm_repo, feature_repo, llm, sandbox)
    out: list[AgentInfo] = []
    for name in reg.names():
        cls = reg.get(name)
        reason = cls.applicability(ctx)
        out.append(AgentInfo(name=name, description=cls.description, applicable=reason is None, reason=reason))
    return out


@router.post("/{name}/run", response_model=AgentResult)
async def run_agent_endpoint(
    name: str = PathParam(pattern=NAME_PATTERN),
    body: RunAgentRequest | None = None,
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    cm_repo: Any = Depends(get_codemap_repo),
    feature_repo: Any = Depends(get_feature_repo),
    llm: LLMService = Depends(get_llm),
    sandbox: SandboxPort = Depends(get_sandbox),
    reg: AgentRegistry = Depends(get_registry),
) -> AgentResult:
    """Manual run of one agent. Optional body: {"scopeFiles": [...], "featureId": "..."}."""
    try:
        agent_cls = reg.get(name)
    except KeyError as exc:
        raise HTTPException(404, f"Unknown agent: {name}") from exc
    ctx = await _context(project, body, settings, cm_repo, feature_repo, llm, sandbox)
    reason = agent_cls.applicability(ctx)
    if reason is not None:
        raise HTTPException(409, {"code": "not_applicable", "message": reason})
    return await run_agent(agent_cls, ctx)