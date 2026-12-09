"""Integration tests. Skipped automatically when Docker or the sandbox image is unavailable.

Build the image first:  docker build -t uml-sandbox-node20:latest sandbox/
"""

import uuid

import pytest

from app.core.config import Settings
from app.services.sandbox import LABEL, SandboxCommand, SandboxRunner

IMAGE = "uml-sandbox-node20:latest"


@pytest.fixture(scope="module")
def docker_client():
    try:
        import docker

        client = docker.from_env()
        client.ping()
        client.images.get(IMAGE)
    except Exception as exc:  # no docker, no daemon, or image not built
        pytest.skip(f"Docker sandbox not available: {exc}")
    return client


@pytest.fixture
def sandbox(tmp_path, docker_client, write_tree):
    settings = Settings(workspaces_dir=tmp_path, sandbox_image=IMAGE, _env_file=None)
    project_id = uuid.uuid4().hex
    write_tree(tmp_path / project_id, {"package.json": "{}", "src/a.js": "console.log('a')"})
    return SandboxRunner(settings=settings, client=docker_client), project_id, docker_client


def _leftovers(client, project_id):
    flt = {"label": f"{LABEL}.project={project_id}"}
    return client.containers.list(all=True, filters=flt), client.volumes.list(filters=flt)


def test_trivial_command_runs_and_cleans_up(sandbox):
    runner, pid, client = sandbox
    result = runner.run(pid, commands=["echo hello && cat package.json"], install=False)
    assert result.ok and result.error is None
    step = result.steps[0]
    assert step.exit_code == 0 and not step.timed_out and step.network is False
    assert "hello" in step.stdout and "{}" in step.stdout
    assert result.file_count == 2
    assert _leftovers(client, pid) == ([], [])


def test_exit_code_and_stderr_captured(sandbox):
    runner, pid, _ = sandbox
    result = runner.run(pid, commands=["echo oops 1>&2; exit 3"], install=False)
    assert not result.ok
    assert result.steps[0].exit_code == 3 and "oops" in result.steps[0].stderr


def test_timeout_kills_container(sandbox):
    runner, pid, client = sandbox
    result = runner.run(pid, commands=[SandboxCommand("sleep 60", name="slow")], timeout=2, install=False)
    assert result.steps[0].timed_out and not result.ok
    assert result.duration_s < 45
    assert _leftovers(client, pid) == ([], [])


def test_test_commands_have_no_network(sandbox):
    runner, pid, _ = sandbox
    probe = "node -e \"const n=require('os').networkInterfaces();process.exit(Object.keys(n).every(k=>k==='lo')?0:1)\""
    result = runner.run(pid, commands=[probe], install=False, network=False)
    assert result.ok, result.steps[0].stderr


def test_scope_limits_copied_files(sandbox):
    runner, pid, _ = sandbox
    result = runner.run(pid, commands=["ls src; test ! -e tests"], files_scope=["src"], install=False)
    assert result.ok and "a.js" in result.steps[0].stdout


def test_root_filesystem_is_read_only(sandbox):
    runner, pid, _ = sandbox
    result = runner.run(pid, commands=["touch /etc/pwned"], install=False)
    assert not result.ok