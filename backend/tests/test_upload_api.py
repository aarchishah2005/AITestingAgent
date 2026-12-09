ZIP = "application/zip"
MISSING_ID = "0" * 32


def test_upload_then_get_stack(api, sample_zip):
    client, settings = api
    res = client.post("/api/projects/upload", files={"file": ("app.zip", sample_zip, ZIP)})
    assert res.status_code == 201
    body = res.json()
    project_id = body["projectId"]
    assert len(project_id) == 32 and body["sessionId"]
    assert (settings.workspaces_dir / project_id / "sample-app/frontend/package.json").is_file()

    got = client.get(f"/api/projects/{project_id}")
    assert got.status_code == 200
    stack = got.json()["stack"]
    assert stack["frontendDir"] == "frontend" and stack["backendDir"] == "backend"
    assert {m["path"] for m in stack["modules"]} == {"frontend", "backend"}

    flow = client.post(f"/api/projects/{project_id}/uml")
    assert flow.status_code == 200 and flow.json()["status"] == "not_implemented"
    assert client.post(f"/api/projects/{project_id}/testing").json()["flow"] == "testing"


def test_zip_slip_upload_rejected_and_nothing_left_behind(api, build_zip):
    client, settings = api
    data = build_zip({"app/index.js": "ok", "../evil.js": "pwned"})
    res = client.post("/api/projects/upload", files={"file": ("app.zip", data, ZIP)})
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "unsafe_path"
    leftovers = [p.name for p in settings.workspaces_dir.iterdir() if p.name != ".tmp"]
    assert leftovers == []


def test_rejects_non_zip_extension(api):
    client, _ = api
    res = client.post("/api/projects/upload", files={"file": ("app.txt", b"x", "text/plain")})
    assert res.status_code == 415


def test_rejects_oversized_upload(api, sample_zip):
    client, settings = api
    settings.max_upload_bytes = 10
    res = client.post("/api/projects/upload", files={"file": ("app.zip", sample_zip, ZIP)})
    assert res.status_code == 413


def test_unknown_and_malformed_ids(api):
    client, _ = api
    assert client.get(f"/api/projects/{MISSING_ID}").status_code == 404
    assert client.get("/api/projects/not-a-valid-id").status_code == 422