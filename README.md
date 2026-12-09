# UML + Testing Platform (Week 1)

## Run with Docker
```bash
docker compose up --build
```
- UI: http://localhost:5173
- API docs: http://localhost:8000/docs
- Optional: `export GEMINI_API_KEY=...` before `docker compose up` (not used until Week 2).

Smoke test:
```bash
curl -F "file=@my-app.zip" http://localhost:8000/api/projects/upload
curl http://localhost:8000/api/projects/<projectId>
```

## Run locally (no Docker for the app)
```bash
# infra
docker compose up -d mongo redis

# backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000

# optional ARQ worker (cleanup cron; API already runs a cleanup loop by default)
arq app.workers.settings.WorkerSettings

# frontend
cd ../frontend
npm install
npm run dev
```

## Tests
```bash
cd backend
pytest -q
```
Tests need no MongoDB or Redis (in-memory repository, lifespan not started).

## Safety notes
- Uploaded code is only extracted and statically parsed. It is never executed.
- Extraction rejects zip-slip, absolute paths, symlinks/special files, encrypted archives, disallowed extensions, and oversize/too-many-file archives.
- `node_modules`, `.git`, `dist`, `build` and real `.env` files are skipped.
- Workspaces are deleted after `WORKSPACE_TTL_SECONDS`.