import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi import Path as PathParam
from fastapi.responses import PlainTextResponse
from pydantic import Field

from app.agents.registry import AgentRegistry
from app.api.agents import RunAgentRequest, _context, get_registry, get_sandbox
from app.api.codemap import get_codemap_repo
from app.api.deps import require_project
from app.api.features import get_feature_repo, get_llm
from app.api.uml import get_session_repo
from app.core.config import Settings, get_settings
from app.core.db import mongo
from app.models.base import CamelModel
from app.models.feature import FeaturesResponse
from app.models.run import RunRecord, snapshot
from app.services.testing import MasterAgent, RunManager, RunRepository, to_markdown

router = APIRouter(prefix="/api/projects/{project_id}/testing", tags=["testing"])
RUN_ID = r"^[0-9a-f]{32}$"
FEATURE_ID = r"^[a-z0-9][a-z0-9-]{0,80}$"
manager = RunManager()


def get_manager() -> RunManager:
    return manager


def get_run_repo() -> RunRepository:
    return RunRepository(mongo.db)


def get_master(reg: AgentRegistry = Depends(get_registry)) -> MasterAgent:
    return MasterAgent(reg)


class StartRunRequest(CamelModel):
    feature_id: str | None = Field(default=None, pattern=FEATURE_ID)
    scope_files: list[str] | None = Field(default=None, max_length=5000)
    agents: list[str] | None = Field(default=None, max_length=20)


async def _load(mgr: RunManager, repo: Any, project_id: str, run_id: str) -> RunRecord:
    live = mgr.live(run_id)
    if live is not None and live.project_id == project_id:
        return live
    run = await repo.get(project_id, run_id)
    if run is None:
        raise HTTPException(404, "Run not found.")
    return run


@router.post("/run", response_model=RunRecord, status_code=202)
async def start_run(
    body: StartRunRequest | None = None,
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    cm_repo: Any = Depends(get_codemap_repo),
    feature_repo: Any = Depends(get_feature_repo),
    llm: Any = Depends(get_llm),
    sandbox: Any = Depends(get_sandbox),
    reg: AgentRegistry = Depends(get_registry),
    master: MasterAgent = Depends(get_master),
    repo: Any = Depends(get_run_repo),
    session_repo: Any = Depends(get_session_repo),
    mgr: RunManager = Depends(get_manager),
) -> RunRecord:
    """Start a test run (whole project, or scoped to one feature). Progress: WebSocket or GET /runs/{id}."""
    pid: str = project["_id"]
    requested: list[str] | None = None
    if body and body.agents:
        unknown = [a for a in body.agents if a not in reg.names()]
        if unknown:
            raise HTTPException(422, {"code": "unknown_agent", "message": f"Unknown agents: {unknown}"})
        requested = list(dict.fromkeys(body.agents))

    ctx = await _context(
        project, RunAgentRequest(feature_id=body.feature_id if body else None, scope_files=body.scope_files if body else None),
        settings, cm_repo, feature_repo, llm, sandbox,
    )
    feature_name: str | None = None
    if body and body.feature_id:
        stored = await feature_repo.get(pid)
        if stored is not None:
            feats = FeaturesResponse.model_validate(stored["response"]).features
            feature_name = next((f.name for f in feats if f.id == body.feature_id), None)

    if mgr.active_run(pid):
        raise HTTPException(409, "A test run is already running for this project.")
    run = RunRecord(
        run_id=uuid.uuid4().hex, project_id=pid, feature_id=body.feature_id if body else None,
        feature_name=feature_name, scope_file_count=None if ctx.scope_files is None else len(ctx.scope_files),
    )
    await session_repo.set_state(pid, "test_requested", run.feature_id)
    await mgr.start(run, ctx, requested, master, repo, project["expires_at"])
    return run


@router.get("/latest", response_model=RunRecord)
async def latest_run(
    project: dict[str, Any] = Depends(require_project),
    repo: Any = Depends(get_run_repo),
    mgr: RunManager = Depends(get_manager),
) -> RunRecord:
    active = mgr.active_run(project["_id"])
    live = mgr.live(active) if active else None
    run = live or await repo.latest(project["_id"])
    if run is None:
        raise HTTPException(404, "No test runs yet.")
    return run


@router.get("/runs/{run_id}", response_model=RunRecord)
async def get_run(
    run_id: str = PathParam(pattern=RUN_ID),
    project: dict[str, Any] = Depends(require_project),
    repo: Any = Depends(get_run_repo),
    mgr: RunManager = Depends(get_manager),
) -> RunRecord:
    return await _load(mgr, repo, project["_id"], run_id)


@router.get("/runs/{run_id}/report.md", response_class=PlainTextResponse)
async def get_report_markdown(
    run_id: str = PathParam(pattern=RUN_ID),
    project: dict[str, Any] = Depends(require_project),
    repo: Any = Depends(get_run_repo),
    mgr: RunManager = Depends(get_manager),
) -> PlainTextResponse:
    run = await _load(mgr, repo, project["_id"], run_id)
    if run.report is None:
        raise HTTPException(409, "Report is not ready yet.")
    return PlainTextResponse(to_markdown(run), media_type="text/markdown")


@router.websocket("/runs/{run_id}/ws")
async def run_events(
    websocket: WebSocket,
    run_id: str = PathParam(pattern=RUN_ID),
    project: dict[str, Any] = Depends(require_project),
    repo: Any = Depends(get_run_repo),
    mgr: RunManager = Depends(get_manager),
) -> None:
    """Sends {"type":"snapshot"} first, then {"type":"status"|"agent"|"done"} events until the run ends."""
    await websocket.accept()
    queue = mgr.bus.subscribe(run_id)  # subscribe before the snapshot so no event is missed
    try:
        try:
            run = await _load(mgr, repo, project["_id"], run_id)
        except HTTPException:
            await websocket.send_json({"type": "error", "message": "Run not found."})
            return
        await websocket.send_json({"type": "snapshot", "run": snapshot(run)})
        if run.status in ("completed", "failed") or mgr.live(run_id) is None:
            return
        while True:
            event = await queue.get()
            if event is None:
                break
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        mgr.bus.unsubscribe(run_id, queue)
        try:
            await websocket.close()
        except RuntimeError:
            pass