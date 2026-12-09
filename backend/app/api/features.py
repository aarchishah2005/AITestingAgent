import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.codemap import get_codemap_repo
from app.api.deps import require_project
from app.core.config import Settings, get_settings
from app.core.db import mongo
from app.models.feature import FeaturesResponse
from app.services.codemap_service import WorkspaceMissingError, ensure_codemap
from app.services.features import FeatureDetector
from app.services.features.repository import FeatureRepository
from app.services.llm import LLMService, build_llm_service

router = APIRouter(prefix="/api/projects/{project_id}", tags=["features"])
_locks: dict[str, asyncio.Lock] = {}


def get_feature_repo() -> FeatureRepository:
    return FeatureRepository(mongo.db)


def get_llm(settings: Settings = Depends(get_settings)) -> LLMService:
    return build_llm_service(settings, mongo.db)


@router.post("/uml/start", response_model=FeaturesResponse)
async def start_uml(
    force: bool = False,
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    cm_repo: Any = Depends(get_codemap_repo),
    feature_repo: Any = Depends(get_feature_repo),
    llm: LLMService = Depends(get_llm),
) -> FeaturesResponse:
    """Analyze if needed, then detect features. Cached per codemap fingerprint; ?force=true re-detects."""
    project_id: str = project["_id"]
    async with _locks.setdefault(project_id, asyncio.Lock()):
        try:
            codemap = await ensure_codemap(project, settings, cm_repo, force=force)
        except WorkspaceMissingError as exc:
            raise HTTPException(status_code=410, detail="Workspace no longer exists. Please upload again.") from exc
        if not force:
            stored = await feature_repo.get(project_id)
            if stored is not None and stored["fingerprint"] == codemap.fingerprint:
                return FeaturesResponse.model_validate(stored["response"])
        response = await FeatureDetector(llm, settings).detect(codemap)
        await feature_repo.save(project_id, response.model_dump(mode="json"), project["expires_at"])
        return response


@router.get("/features", response_model=FeaturesResponse)
async def get_features(
    project: dict[str, Any] = Depends(require_project),
    feature_repo: Any = Depends(get_feature_repo),
) -> FeaturesResponse:
    stored = await feature_repo.get(project["_id"])
    if stored is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "features_not_ready", "message": "Run POST /uml/start for this project first."},
        )
    return FeaturesResponse.model_validate(stored["response"])