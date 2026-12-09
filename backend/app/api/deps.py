from typing import Any

from fastapi import Depends, HTTPException
from fastapi import Path as PathParam

from app.core.config import Settings, get_settings  # noqa: F401  (re-exported)
from app.core.db import mongo
from app.services.repository import ProjectRepository

PROJECT_ID_PATTERN = r"^[0-9a-f]{32}$"


def get_repo() -> ProjectRepository:
    return ProjectRepository(mongo.db)


async def require_project(
    project_id: str = PathParam(pattern=PROJECT_ID_PATTERN),
    repo: ProjectRepository = Depends(get_repo),
) -> dict[str, Any]:
    doc = await repo.get_project(project_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="Project not found.")
    if doc.get("status") == "expired":
        raise HTTPException(status_code=410, detail="Project workspace expired. Please upload again.")
    return doc