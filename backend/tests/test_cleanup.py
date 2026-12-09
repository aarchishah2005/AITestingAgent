import asyncio
import os
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.core.config import Settings
from app.services.cleanup import remove_workspace, run_cleanup_once, sweep_stale


def _workspace(base, project_id=None):
    pid = project_id or uuid.uuid4().hex
    (base / pid).mkdir()
    (base / pid / "a.js").write_text("x")
    return pid


def test_expired_workspace_removed_and_marked(tmp_path, repo):
    settings = Settings(workspaces_dir=tmp_path, workspace_ttl_seconds=60, _env_file=None)
    expired, fresh = _workspace(tmp_path), _workspace(tmp_path)
    now = datetime.now(UTC)
    repo.projects[expired] = {"_id": expired, "status": "ready", "expires_at": now - timedelta(seconds=1)}
    repo.projects[fresh] = {"_id": fresh, "status": "ready", "expires_at": now + timedelta(hours=1)}

    result = asyncio.run(run_cleanup_once(repo, settings))

    assert result["expired"] == [expired]
    assert not (tmp_path / expired).exists()
    assert (tmp_path / fresh).exists()
    assert repo.projects[expired]["status"] == "expired"


def test_sweep_stale_removes_old_orphans_and_tmp_files(tmp_path):
    orphan, young = _workspace(tmp_path), _workspace(tmp_path)
    tmp_dir = tmp_path / ".tmp"
    tmp_dir.mkdir()
    old_zip = tmp_dir / "old.zip"
    old_zip.write_text("x")
    old = time.time() - 10_000
    os.utime(tmp_path / orphan, (old, old))
    os.utime(old_zip, (old, old))

    removed = sweep_stale(tmp_path, max_age_seconds=3600)

    assert removed == [orphan]
    assert (tmp_path / young).exists()
    assert not old_zip.exists()


def test_remove_workspace_rejects_unsafe_id(tmp_path):
    with pytest.raises(ValueError):
        remove_workspace(tmp_path, "../etc")