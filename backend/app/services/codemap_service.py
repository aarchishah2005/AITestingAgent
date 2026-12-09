"""Shared 'analyze if needed' helper (same steps as POST /analyze; that endpoint is left untouched)."""

import asyncio
from typing import Any

from app.core.config import Settings
from app.models.codemap import CodeMap
from app.services.analyzer import resolve_project_root
from app.services.parser import build_codemap


class WorkspaceMissingError(Exception):
    pass


async def ensure_codemap(project: dict[str, Any], settings: Settings, repo: Any, *, force: bool = False) -> CodeMap:
    project_id: str = project["_id"]
    if not force:
        doc = await repo.get(project_id)
        if doc is not None:
            return CodeMap.model_validate(doc["codemap"])
    workspace = settings.workspaces_dir / project_id
    if not workspace.is_dir():
        raise WorkspaceMissingError(project_id)
    root = await asyncio.to_thread(resolve_project_root, workspace)
    codemap = await asyncio.to_thread(
        build_codemap, project_id, root, root.relative_to(workspace).as_posix(), settings.max_parse_bytes
    )
    await repo.save(project_id, codemap.model_dump(mode="json"), project["expires_at"])
    return codemap