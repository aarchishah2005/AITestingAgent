import io
import json
import stat
import uuid
import zipfile
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_repo
from app.core.config import Settings, get_settings
from app.main import app

SAMPLE_APP: dict[str, str] = {
    "sample-app/README.md": "# sample",
    "sample-app/frontend/package.json": json.dumps(
        {
            "name": "sample-frontend",
            "scripts": {"dev": "vite", "build": "tsc && vite build"},
            "dependencies": {"react": "^18.3.1", "react-dom": "^18.3.1"},
            "devDependencies": {"vite": "^5.4.0", "typescript": "^5.6.0", "vitest": "^2.0.0"},
        }
    ),
    "sample-app/frontend/pnpm-lock.yaml": "lockfileVersion: '9.0'\n",
    "sample-app/frontend/tsconfig.json": "{}",
    "sample-app/frontend/index.html": "<div id='root'></div>",
    "sample-app/frontend/vite.config.ts": "export default {}",
    "sample-app/frontend/src/main.tsx": "console.log('main')",
    "sample-app/frontend/src/App.tsx": "export default function App() { return null }",
    "sample-app/backend/package.json": json.dumps(
        {
            "name": "sample-backend",
            "main": "server.js",
            "scripts": {"start": "node server.js", "dev": "nodemon server.js", "test": "jest"},
            "dependencies": {"express": "^4.19.0", "mongoose": "^8.0.0", "mysql2": "^3.0.0"},
            "devDependencies": {"jest": "^29.0.0", "supertest": "^7.0.0"},
        }
    ),
    "sample-app/backend/package-lock.json": "{}",
    "sample-app/backend/server.js": "const express = require('express');",
    "sample-app/backend/models/user.js": "module.exports = {};",
    # must be skipped, not rejected:
    "sample-app/backend/node_modules/express/index.js": "// skipped",
    "sample-app/backend/.env": "SECRET=1",
}


def _build_zip(entries: dict[str, str | bytes], symlinks: dict[str, str] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target)
    return buf.getvalue()


@pytest.fixture
def build_zip() -> Callable[..., bytes]:
    return _build_zip


@pytest.fixture
def sample_zip() -> bytes:
    return _build_zip(dict(SAMPLE_APP))


@pytest.fixture
def write_tree() -> Callable[[Path, dict[str, str]], Path]:
    def _write(base: Path, entries: dict[str, str]) -> Path:
        for rel, content in entries.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        return base

    return _write


class InMemoryRepo:
    def __init__(self) -> None:
        self.projects: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}

    async def insert_project(self, doc: dict[str, Any]) -> None:
        self.projects[doc["_id"]] = doc

    async def get_project(self, project_id: str) -> dict[str, Any] | None:
        return self.projects.get(project_id)

    async def list_expired_ids(self, now: datetime) -> list[str]:
        return [i for i, d in self.projects.items() if d["status"] == "ready" and d["expires_at"] <= now]

    async def mark_expired(self, project_id: str) -> None:
        self.projects[project_id]["status"] = "expired"

    async def create_session(self, project_id: str) -> str:
        session_id = uuid.uuid4().hex
        self.sessions[session_id] = {"_id": session_id, "project_id": project_id}
        return session_id


@pytest.fixture
def repo() -> InMemoryRepo:
    return InMemoryRepo()


@pytest.fixture
def api(tmp_path: Path, repo: InMemoryRepo) -> Iterator[tuple[TestClient, Settings]]:
    settings = Settings(workspaces_dir=tmp_path / "ws", _env_file=None)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_repo] = lambda: repo
    # No `with` block: lifespan (Mongo/cleanup loop) is intentionally not started in tests.
    yield TestClient(app), settings
    app.dependency_overrides.clear()