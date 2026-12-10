import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi import Path as PathParam

from app.api.codemap import get_codemap_repo
from app.api.deps import get_repo, require_project
from app.api.features import get_feature_repo, get_llm
from app.core.config import Settings, get_settings
from app.core.db import mongo
from app.models.feature import Feature, FeaturesResponse
from app.models.project import FlowResponse
from app.models.uml import TerminateResponse, UmlResponse
from app.services.cleanup import remove_workspace
from app.services.codemap_service import WorkspaceMissingError, ensure_codemap
from app.services.llm import LLMService
from app.services.uml import UmlGenerator
from app.services.uml.repository import DerivedDataPurger, SessionRepository, UmlRepository

router = APIRouter(prefix="/api/projects/{project_id}", tags=["uml"])
FEATURE_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,80}$"


def get_uml_repo() -> UmlRepository:
    return UmlRepository(mongo.db)


def get_session_repo() -> SessionRepository:
    return SessionRepository(mongo.db)


def get_purger() -> DerivedDataPurger:
    return DerivedDataPurger(mongo.db)


async def _find_feature(project_id: str, feature_id: str, feature_repo: Any) -> tuple[FeaturesResponse, Feature]:
    stored = await feature_repo.get(project_id)
    if stored is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "features_not_ready", "message": "Run POST /uml/start for this project first."},
        )
    features = FeaturesResponse.model_validate(stored["response"])
    feature = next((f for f in features.features if f.id == feature_id), None)
    if feature is None:
        raise HTTPException(status_code=404, detail="Feature not found.")
    return features, feature


@router.post("/features/{feature_id}/uml", response_model=UmlResponse)
async def generate_uml(
    feature_id: str = PathParam(pattern=FEATURE_ID_PATTERN),
    force: bool = False,
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    cm_repo: Any = Depends(get_codemap_repo),
    feature_repo: Any = Depends(get_feature_repo),
    uml_repo: Any = Depends(get_uml_repo),
    session_repo: Any = Depends(get_session_repo),
    llm: LLMService = Depends(get_llm),
) -> UmlResponse:
    project_id: str = project["_id"]
    features, feature = await _find_feature(project_id, feature_id, feature_repo)
    try:
        codemap = await ensure_codemap(project, settings, cm_repo)
    except WorkspaceMissingError as exc:
        raise HTTPException(status_code=410, detail="Workspace no longer exists. Please upload again.") from exc
    if codemap.fingerprint != features.fingerprint:
        raise HTTPException(
            status_code=409,
            detail={"code": "features_stale", "message": "Code changed. Run POST /uml/start?force=true."},
        )

    await session_repo.set_state(project_id, "uml_generated", feature_id)
    if not force:
        stored = await uml_repo.get(project_id, feature_id)
        if stored is not None and stored["fingerprint"] == codemap.fingerprint:
            return UmlResponse.model_validate(stored["response"])

    response = await UmlGenerator(llm, settings).generate(codemap, feature)
    await uml_repo.save(
        project_id, feature_id, response.model_dump(mode="json"), codemap.fingerprint, project["expires_at"]
    )
    return response


@router.get("/features/{feature_id}/uml", response_model=UmlResponse)
async def get_uml(
    feature_id: str = PathParam(pattern=FEATURE_ID_PATTERN),
    project: dict[str, Any] = Depends(require_project),
    uml_repo: Any = Depends(get_uml_repo),
) -> UmlResponse:
    stored = await uml_repo.get(project["_id"], feature_id)
    if stored is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "uml_not_ready", "message": "Run POST /features/{id}/uml first."},
        )
    return UmlResponse.model_validate(stored["response"])


@router.post("/features/{feature_id}/test", response_model=FlowResponse)
async def test_feature(
    feature_id: str = PathParam(pattern=FEATURE_ID_PATTERN),
    project: dict[str, Any] = Depends(require_project),
    feature_repo: Any = Depends(get_feature_repo),
    session_repo: Any = Depends(get_session_repo),
) -> FlowResponse:
    """Placeholder for the scoped-testing step ("test this functionality? yes")."""
    await _find_feature(project["_id"], feature_id, feature_repo)
    await session_repo.set_state(project["_id"], "test_requested", feature_id)
    return FlowResponse(
        project_id=project["_id"], flow="testing", status="not_implemented",
        message="Scoped testing for this functionality arrives in Week 5 (Master Agent + testing agents).",
    )


@router.post("/terminate", response_model=TerminateResponse)
async def terminate(
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    repo: Any = Depends(get_repo),
    purger: Any = Depends(get_purger),
    session_repo: Any = Depends(get_session_repo),
) -> TerminateResponse:
    project_id: str = project["_id"]
    await asyncio.to_thread(remove_workspace, settings.workspaces_dir, project_id)
    await purger.purge(project_id)
    await session_repo.set_state(project_id, "terminated")
    await repo.mark_expired(project_id)
    return TerminateResponse(project_id=project_id)