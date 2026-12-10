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

## Week 2: Code Parser + Sandbox

```bash
# 1. build the sandbox image once (docker compose up --build also does it)
docker build -t uml-sandbox-node20:latest sandbox/

# 2. upload, then analyze and read the CodeMap
curl -F "file=@my-app.zip" http://localhost:8000/api/projects/upload
curl -X POST "http://localhost:8000/api/projects/<id>/analyze"          # add ?force=true to re-parse
curl http://localhost:8000/api/projects/<id>/codemap

# 3. tests (parser tests need no Docker; Docker tests skip if the image is missing)
cd backend && pip install -r requirements-dev.txt && pytest -q
```
Linux + compose: `export DOCKER_GID=$(getent group docker | cut -d: -f3)` before `docker compose up`.
Mounting `docker.sock` into the API container is root-equivalent on the host. Use it for local development only.

## Week 3: Gemini + Feature detection

Put your key in a `.env` file next to `docker-compose.yml` (compose reads it):
```
GEMINI_API_KEY=your-key
GEMINI_MODEL=gemini-2.5-flash
```
```powershell
$id = "PROJECT_ID"
curl.exe -X POST "http://localhost:8000/api/projects/$id/uml/start"   # analyze if needed + detect features
curl.exe "http://localhost:8000/api/projects/$id/features"
```
In the UI: upload, then click **UML**. Without a key, features come from heuristics only (a warning is shown).
Tests: `cd backend && pytest -q` (Gemini is mocked, no key needed).

## Week 4: UML generation

The frontend gained a dependency (mermaid), so rebuild it: `docker compose build frontend && docker compose up`.
```powershell
$id = "PROJECT_ID"
curl.exe -X POST "http://localhost:8000/api/projects/$id/uml/start"               # detect features (note a feature id)
curl.exe -X POST "http://localhost:8000/api/projects/$id/features/FEATURE_ID/uml" # generate diagrams
curl.exe -X POST "http://localhost:8000/api/projects/$id/terminate"               # delete workspace + derived data
```
UI: upload, click **UML**, pick a feature, view the diagrams, then answer "Test this functionality?".
Tests: `cd backend && pytest -q` (no new backend dependencies).

## Week 5: Testing agents
`GET /api/projects/{id}/agents` lists agents and whether they apply. `POST /api/projects/{id}/agents/{name}/run` runs one
(`static`, `unit_test`). Optional JSON body: `{"scopeFiles": ["backend/a.js"], "featureId": "user-management"}`.
Generated tests exist only inside the sandbox copy and are never written to your workspace.

## Week 6: Master Agent
```powershell
$id = "PROJECT_ID"
curl.exe -X POST "http://localhost:8000/api/projects/$id/testing/run" -H "Content-Type: application/json" -d '{\"featureId\":\"user-management\"}'
curl.exe "http://localhost:8000/api/projects/$id/testing/latest"
```
UI: pick a functionality, then "Yes, test it" shows live agent progress and the Bug & Fix report. The **Testing** button on the stack page runs the whole project.