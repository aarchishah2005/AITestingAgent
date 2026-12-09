import asyncio
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import require_project
from app.core.config import Settings, get_settings
from app.core.db import mongo
from app.models.codemap import AnalyzeResponse, CodeMap
from app.services.analyzer import resolve_project_root
from app.services.codemap_repository import CodeMapRepository
from app.services.parser import build_codemap

router = APIRouter(prefix="/api/projects/{project_id}", tags=["codemap"])


def get_codemap_repo() -> CodeMapRepository:
    return CodeMapRepository(mongo.db)


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_project(
    force: bool = False,
    project: dict[str, Any] = Depends(require_project),
    settings: Settings = Depends(get_settings),
    repo: CodeMapRepository = Depends(get_codemap_repo),
) -> AnalyzeResponse:
    project_id: str = project["_id"]
    if not force:
        existing = await repo.get(project_id)
        if existing is not None:
            return AnalyzeResponse(
                project_id=project_id,
                fingerprint=existing["fingerprint"],
                cached=True,
                stats=existing["stats"],
                warning_count=existing.get("warning_count", 0),
            )

    workspace = settings.workspaces_dir / project_id
    if not workspace.is_dir():
        raise HTTPException(status_code=410, detail="Workspace no longer exists. Please upload again.")
    root = await asyncio.to_thread(resolve_project_root, workspace)
    root_dir = root.relative_to(workspace).as_posix()
    codemap = await asyncio.to_thread(build_codemap, project_id, root, root_dir, settings.max_parse_bytes)
    await repo.save(project_id, codemap.model_dump(mode="json"), project["expires_at"])
    return AnalyzeResponse(
        project_id=project_id,
        fingerprint=codemap.fingerprint,
        cached=False,
        stats=codemap.stats,
        warning_count=len(codemap.warnings),
    )


@router.get("/codemap", response_model=CodeMap)
async def get_codemap(
    project: dict[str, Any] = Depends(require_project),
    repo: CodeMapRepository = Depends(get_codemap_repo),
) -> CodeMap:
    doc = await repo.get(project["_id"])
    if doc is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "not_analyzed", "message": "Run POST /analyze for this project first."},
        )
    return CodeMap.model_validate(doc["codemap"])