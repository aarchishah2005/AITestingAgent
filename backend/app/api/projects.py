import asyncio
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.api.deps import get_repo, require_project
from app.core.config import TMP_DIRNAME, Settings, get_settings
from app.models.project import ProjectOut, UploadResponse
from app.services.analyzer import analyze_workspace
from app.services.repository import ProjectRepository
from app.services.zip_extractor import ExtractionLimits, ZipValidationError, extract_zip

router = APIRouter(prefix="/api/projects", tags=["projects"])

_STATUS_BY_CODE = {"too_large": 413, "file_too_large": 413, "too_many_files": 413}


async def _save_upload(file: UploadFile, dest: Path, max_bytes: int) -> None:
    size = 0
    with dest.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail={"code": "upload_too_large", "message": f"Upload exceeds {max_bytes} bytes."},
                )
            await asyncio.to_thread(out.write, chunk)
    if size == 0:
        raise HTTPException(
            status_code=422, detail={"code": "empty_upload", "message": "Uploaded file is empty."}
        )


@router.post("/upload", response_model=UploadResponse, status_code=201)
async def upload_project(
    file: UploadFile = File(...),
    settings: Settings = Depends(get_settings),
    repo: ProjectRepository = Depends(get_repo),
) -> UploadResponse:
    filename = file.filename or "upload.zip"
    if not filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=415, detail={"code": "bad_extension", "message": "Only .zip files are accepted."}
        )

    tmp_dir = settings.workspaces_dir / TMP_DIRNAME
    tmp_dir.mkdir(parents=True, exist_ok=True)
    project_id = uuid.uuid4().hex
    tmp_zip = tmp_dir / f"{project_id}.zip"
    workspace = settings.workspaces_dir / project_id
    limits = ExtractionLimits(
        max_files=settings.max_files,
        max_total_bytes=settings.max_uncompressed_bytes,
        max_file_bytes=settings.max_single_file_bytes,
    )

    try:
        await _save_upload(file, tmp_zip, settings.max_upload_bytes)
        report = await asyncio.to_thread(extract_zip, tmp_zip, workspace, limits)
        stack = await asyncio.to_thread(analyze_workspace, workspace)

        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=settings.workspace_ttl_seconds)
        await repo.insert_project(
            {
                "_id": project_id,
                "status": "ready",
                "original_filename": filename,
                "file_count": report.file_count,
                "total_bytes": report.total_bytes,
                "created_at": now,
                "expires_at": expires_at,
                "stack": stack.model_dump(mode="json"),
            }
        )
        session_id = await repo.create_session(project_id)
    except ZipValidationError as exc:
        shutil.rmtree(workspace, ignore_errors=True)
        raise HTTPException(
            status_code=_STATUS_BY_CODE.get(exc.code, 422),
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except BaseException:
        shutil.rmtree(workspace, ignore_errors=True)
        raise
    finally:
        tmp_zip.unlink(missing_ok=True)

    return UploadResponse(
        project_id=project_id,
        session_id=session_id,
        status="ready",
        file_count=report.file_count,
        expires_at=expires_at,
    )


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project: dict[str, Any] = Depends(require_project)) -> ProjectOut:
    return ProjectOut.model_validate({**project, "project_id": project["_id"]})