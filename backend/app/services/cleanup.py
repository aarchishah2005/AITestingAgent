import asyncio
import contextlib
import logging
import re
import shutil
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import TMP_DIRNAME, Settings

logger = logging.getLogger(__name__)
_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def remove_workspace(workspaces_dir: Path, project_id: str) -> bool:
    if not _ID_RE.fullmatch(project_id):
        raise ValueError(f"Invalid project id: {project_id!r}")
    target = workspaces_dir / project_id
    if not target.exists():
        return False
    shutil.rmtree(target, ignore_errors=True)
    return True


def sweep_stale(
    workspaces_dir: Path, max_age_seconds: float, now_ts: float | None = None
) -> list[str]:
    """Delete orphaned workspace dirs and leftover temp uploads older than max_age_seconds."""
    now_ts = time.time() if now_ts is None else now_ts
    removed: list[str] = []
    if not workspaces_dir.is_dir():
        return removed
    for entry in workspaces_dir.iterdir():
        with contextlib.suppress(OSError):
            if entry.name == TMP_DIRNAME and entry.is_dir():
                for tmp in entry.iterdir():
                    if tmp.is_file() and now_ts - tmp.stat().st_mtime >= max_age_seconds:
                        tmp.unlink(missing_ok=True)
            elif (
                _ID_RE.fullmatch(entry.name)
                and entry.is_dir()
                and not entry.is_symlink()
                and now_ts - entry.stat().st_mtime >= max_age_seconds
            ):
                shutil.rmtree(entry, ignore_errors=True)
                removed.append(entry.name)
    return removed


async def run_cleanup_once(
    repo: Any, settings: Settings, now: datetime | None = None
) -> dict[str, list[str]]:
    now = now or datetime.now(UTC)
    expired: list[str] = []
    for project_id in await repo.list_expired_ids(now):
        await asyncio.to_thread(remove_workspace, settings.workspaces_dir, project_id)
        await repo.mark_expired(project_id)
        expired.append(project_id)
    swept = await asyncio.to_thread(
        sweep_stale, settings.workspaces_dir, settings.workspace_ttl_seconds * 2, now.timestamp()
    )
    if expired or swept:
        logger.info("cleanup: expired=%d swept=%d", len(expired), len(swept))
    return {"expired": expired, "swept": swept}


async def cleanup_loop(repo: Any, settings: Settings) -> None:
    while True:
        try:
            await run_cleanup_once(repo, settings)
        except Exception:  # keep the loop alive
            logger.exception("workspace cleanup failed")
        await asyncio.sleep(settings.cleanup_interval_seconds)