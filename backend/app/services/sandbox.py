"""Docker sandbox runner.

Flow: temp volume -> copy workspace in via put_archive (no host paths needed, works from inside
the API container) -> optional install step (network allowed only if configured) -> test commands
with network disabled. Every container/volume is removed in `finally`; `cleanup_orphans` handles
crashes. Uploaded code is never executed on the host.
"""

import logging
import os
import posixpath
import re
import tarfile
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO

import docker
from docker.errors import DockerException, ImageNotFound
from docker.models.containers import Container
from docker.types import LogConfig

from app.core.config import Settings, get_settings
from app.models.sandbox import SandboxResult, StepResult
from app.services.analyzer import resolve_project_root

logger = logging.getLogger(__name__)

LABEL = "uml-sandbox"
_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_MEM_RE = re.compile(r"^\d+[kKmMgG]$")
SKIP_DIRS = frozenset({"node_modules", ".git", "__macosx"})
SANDBOX_UID = "1000:1000"  # `node` user in the sandbox image


class SandboxError(Exception):
    pass


@dataclass(frozen=True)
class SandboxCommand:
    command: str | tuple[str, ...]  # str -> `sh -c`, tuple -> exec form
    workdir: str = "."  # relative to the project root
    name: str | None = None


def normalize_workdir(workdir: str) -> str:
    p = posixpath.normpath(workdir.replace("\\", "/"))
    if p.startswith("/") or p == ".." or p.startswith("../"):
        raise SandboxError(f"Invalid workdir: {workdir!r}")
    return p


def _safe_rel(root: Path, rel: str) -> Path:
    target = (root / rel).resolve()
    if not target.is_relative_to(root.resolve()):
        raise SandboxError(f"Path escapes the workspace: {rel!r}")
    return target


def collect_files(
    root: Path, scope: Sequence[str] | None, top_level_dirs: Sequence[str] = ()
) -> dict[str, Path]:
    """Regular files to copy: `scope` (files/dirs; None = everything) plus the top-level
    files (manifest, lockfile, configs) of each install dir. Symlinks and node_modules skipped."""
    root = root.resolve()
    selected: dict[str, Path] = {}

    def add_file(path: Path) -> None:
        if path.is_symlink() or not path.is_file():
            return
        selected[path.resolve().relative_to(root).as_posix()] = path

    def add_tree(path: Path) -> None:
        if path.is_file():
            add_file(path)
        elif path.is_dir():
            for dirpath, dirnames, filenames in os.walk(path):
                dirnames[:] = [d for d in dirnames if d.lower() not in SKIP_DIRS]
                for name in filenames:
                    add_file(Path(dirpath) / name)

    if scope is None:
        add_tree(root)
    else:
        for item in scope:
            add_tree(_safe_rel(root, item))
    for directory in top_level_dirs:
        base = _safe_rel(root, directory)
        if base.is_dir():
            for child in base.iterdir():
                add_file(child)
    return dict(sorted(selected.items()))


def build_workspace_tar(
    root: Path, scope: Sequence[str] | None, top_level_dirs: Sequence[str], max_bytes: int
) -> tuple[IO[bytes], int, int]:
    files = collect_files(root, scope, top_level_dirs)
    if not files:
        raise SandboxError("No files to copy into the sandbox.")
    tmp = tempfile.TemporaryFile()
    total = 0
    try:
        with tarfile.open(fileobj=tmp, mode="w") as tar:
            for rel, path in files.items():
                total += path.stat().st_size
                if total > max_bytes:
                    raise SandboxError("Workspace is larger than the sandbox copy limit.")
                info = tar.gettarinfo(str(path), arcname=rel)
                info.uid = info.gid = 1000
                info.uname = info.gname = ""
                with path.open("rb") as fh:
                    tar.addfile(info, fh)
    except BaseException:
        tmp.close()
        raise
    tmp.seek(0)
    return tmp, len(files), total


def _clip(data: bytes, limit: int) -> str:
    if len(data) > limit:
        return "[truncated]\n" + data[-limit:].decode("utf-8", errors="replace")
    return data.decode("utf-8", errors="replace")


def _parse_ts(value: str | None) -> datetime:
    if not value:
        return datetime.now(UTC)
    try:
        cleaned = re.sub(r"\.\d+", "", value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(cleaned)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except ValueError:
        return datetime.now(UTC)


class SandboxRunner:
    def __init__(self, settings: Settings | None = None, client: docker.DockerClient | None = None) -> None:
        self.settings = settings or get_settings()
        self._client = client

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()
        return self._client

    # ------------------------------------------------------------------ public
    def run(
        self,
        project_id: str,
        image: str | None = None,
        commands: Sequence[str | SandboxCommand] = (),
        files_scope: Sequence[str] | None = None,
        timeout: int | None = None,
        mem: str | None = None,
        cpu: float | None = None,
        network: bool = False,
        *,
        install: bool = True,
        install_dirs: Sequence[str] = (".",),
        install_network: bool | None = None,
        stop_on_failure: bool = False,
    ) -> SandboxResult:
        """`timeout` is per test command (seconds); installs use SANDBOX_INSTALL_TIMEOUT_SECONDS.
        `network` applies to test commands only; the install step follows `install_network`
        (default: SANDBOX_ALLOW_INSTALL_NETWORK)."""
        s = self.settings
        if not _ID_RE.fullmatch(project_id):
            raise SandboxError("Invalid project id.")
        image = image or s.sandbox_image
        timeout = timeout or s.sandbox_default_timeout_seconds
        mem = mem or s.sandbox_default_mem
        cpu = cpu or s.sandbox_default_cpu
        if timeout < 1 or not _MEM_RE.fullmatch(mem) or not (0 < cpu <= 8):
            raise SandboxError("Invalid timeout, mem or cpu value.")
        cmds = [c if isinstance(c, SandboxCommand) else SandboxCommand(command=c) for c in commands]
        dirs = [normalize_workdir(d) for d in install_dirs]

        workspace = s.workspaces_dir / project_id
        if not workspace.is_dir():
            raise SandboxError("Workspace not found (expired?).")
        root = resolve_project_root(workspace)
        self._ensure_image(image)

        run_id = uuid.uuid4().hex[:12]
        labels = {LABEL: "1", f"{LABEL}.project": project_id, f"{LABEL}.run": run_id}
        started = time.monotonic()
        steps: list[StepResult] = []
        error: str | None = None
        volume = None
        file_count = total_bytes = 0
        try:
            volume = self.client.volumes.create(name=f"sbx-{project_id[:12]}-{run_id}", labels=labels)
            file_count, total_bytes = self._copy_in(volume.name, image, root, files_scope, dirs, labels, run_id)

            if install:
                allow = s.sandbox_allow_install_network if install_network is None else install_network
                flags = "--no-audit --no-fund" + (" --ignore-scripts" if s.sandbox_install_ignore_scripts else "")
                for directory in dirs:
                    if not (root / directory / "package.json").is_file():
                        continue
                    has_lock = any((root / directory / f).is_file() for f in ("package-lock.json", "npm-shrinkwrap.json"))
                    cmd = f"npm ci {flags} || npm install {flags}" if has_lock else f"npm install {flags}"
                    step = self._run_container(
                        image=image, argv=["sh", "-c", cmd], volume=volume.name, workdir=directory,
                        network=allow, mem=mem, cpu=cpu, timeout=s.sandbox_install_timeout_seconds,
                        labels=labels, run_id=run_id, name=f"install:{directory}", phase="install",
                    )
                    steps.append(step)
                    if not step.passed():
                        error = "install_failed"
                        break

            if error is None:
                for index, cmd in enumerate(cmds):
                    argv = ["sh", "-c", cmd.command] if isinstance(cmd.command, str) else list(cmd.command)
                    step = self._run_container(
                        image=image, argv=argv, volume=volume.name, workdir=normalize_workdir(cmd.workdir),
                        network=network, mem=mem, cpu=cpu, timeout=timeout, labels=labels, run_id=run_id,
                        name=cmd.name or f"command:{index}", phase="command",
                    )
                    steps.append(step)
                    if stop_on_failure and not step.passed():
                        break
        except DockerException as exc:
            raise SandboxError(f"Docker error: {exc}") from exc
        finally:
            self._remove_volume(volume)

        return SandboxResult(
            project_id=project_id, image=image, ok=error is None and all(st.passed() for st in steps),
            steps=steps, file_count=file_count, total_bytes=total_bytes,
            duration_s=round(time.monotonic() - started, 3), error=error,
        )

    def cleanup_orphans(self, max_age_seconds: int = 3600) -> dict[str, int]:
        """Remove labelled containers/volumes left behind by a crashed run."""
        cutoff = datetime.now(UTC) - timedelta(seconds=max_age_seconds)
        removed = {"containers": 0, "volumes": 0}
        for container in self.client.containers.list(all=True, filters={"label": f"{LABEL}=1"}):
            if _parse_ts(container.attrs.get("Created")) < cutoff:
                self._remove_container(container)
                removed["containers"] += 1
        for volume in self.client.volumes.list(filters={"label": f"{LABEL}=1"}):
            if _parse_ts(volume.attrs.get("CreatedAt")) < cutoff:
                try:
                    volume.remove(force=True)
                    removed["volumes"] += 1
                except DockerException:
                    logger.warning("could not remove volume %s", volume.name)
        return removed

    # ----------------------------------------------------------------- internals
    def _ensure_image(self, image: str) -> None:
        try:
            self.client.images.get(image)
        except ImageNotFound as exc:
            raise SandboxError(
                f"Sandbox image '{image}' not found. Build it: docker build -t {image} sandbox/"
            ) from exc
        except DockerException as exc:
            raise SandboxError(f"Cannot reach Docker: {exc}") from exc

    def _copy_in(
        self, volume: str, image: str, root: Path, scope: Sequence[str] | None,
        dirs: Sequence[str], labels: dict[str, str], run_id: str,
    ) -> tuple[int, int]:
        fileobj, count, total = build_workspace_tar(root, scope, dirs, self.settings.max_uncompressed_bytes)
        helper: Container | None = None
        try:
            helper = self.client.containers.create(
                image=image, command=["chown", "-R", SANDBOX_UID, "/work"], name=f"sbx-{run_id}-prep",
                user="0:0", volumes={volume: {"bind": "/work", "mode": "rw"}}, network_mode="none",
                cap_drop=["ALL"], cap_add=["CHOWN", "DAC_OVERRIDE", "FOWNER"], mem_limit="128m",
                labels=labels,
            )
            if not helper.put_archive("/work", fileobj):
                raise SandboxError("Failed to copy the workspace into the sandbox volume.")
            helper.start()
            if self._wait(helper, 120):
                raise SandboxError("Timed out preparing the sandbox volume.")
            helper.reload()
            code = helper.attrs.get("State", {}).get("ExitCode", -1)
            if code != 0:
                raise SandboxError(f"Preparing the sandbox volume failed (exit {code}).")
        finally:
            fileobj.close()
            if helper is not None:
                self._remove_container(helper)
        return count, total

    def _run_container(
        self, *, image: str, argv: list[str], volume: str, workdir: str, network: bool, mem: str,
        cpu: float, timeout: int, labels: dict[str, str], run_id: str, name: str, phase: str,
    ) -> StepResult:
        s = self.settings
        env = {
            "HOME": "/tmp",
            "npm_config_cache": "/work/.npm-cache",
            "npm_config_update_notifier": "false",
            "CI": "true",
            "FORCE_COLOR": "0",
            "NO_COLOR": "1",
        }
        if phase == "command":
            env["NODE_ENV"] = "test"
        container: Container | None = None
        started = time.monotonic()
        try:
            container = self.client.containers.create(
                image=image,
                command=argv,
                name=f"sbx-{run_id}-{uuid.uuid4().hex[:6]}",
                working_dir="/work" if workdir == "." else f"/work/{workdir}",
                user=SANDBOX_UID,
                environment=env,
                volumes={volume: {"bind": "/work", "mode": "rw"}},
                network_mode=s.sandbox_install_network if network else "none",
                mem_limit=mem,
                memswap_limit=mem,  # no swap
                nano_cpus=int(cpu * 1_000_000_000),
                pids_limit=s.sandbox_pids_limit,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges:true"],
                read_only=True,
                tmpfs={"/tmp": "rw,exec,nosuid,size=256m"},
                init=True,
                labels=labels,
                log_config=LogConfig(type=LogConfig.types.JSON, config={"max-size": "1m", "max-file": "1"}),
            )
            container.start()
            timed_out = self._wait(container, timeout)
            container.reload()
            state = container.attrs.get("State", {})
            stdout = container.logs(stdout=True, stderr=False)
            stderr = container.logs(stdout=False, stderr=True)
        except DockerException as exc:
            raise SandboxError(f"Docker error in step '{name}': {exc}") from exc
        finally:
            if container is not None:
                self._remove_container(container)
        return StepResult(
            name=name, phase=phase, command=argv, workdir=workdir, network=network,
            exit_code=int(state.get("ExitCode", -1)), timed_out=timed_out,
            oom_killed=bool(state.get("OOMKilled", False)),
            duration_s=round(time.monotonic() - started, 3),
            stdout=_clip(stdout, s.sandbox_max_output_bytes), stderr=_clip(stderr, s.sandbox_max_output_bytes),
        )

    @staticmethod
    def _wait(container: Container, timeout: float) -> bool:
        """Poll until the container exits. Returns True if it hit the timeout and was killed."""
        deadline = time.monotonic() + timeout
        while True:
            container.reload()
            if container.status in ("exited", "dead"):
                return False
            if time.monotonic() >= deadline:
                try:
                    container.kill()
                except DockerException:
                    pass  # already exited
                grace = time.monotonic() + 10
                while time.monotonic() < grace:
                    container.reload()
                    if container.status in ("exited", "dead"):
                        break
                    time.sleep(0.1)
                return True
            time.sleep(0.2)

    @staticmethod
    def _remove_container(container: Container) -> None:
        try:
            container.remove(force=True, v=True)
        except DockerException:
            logger.warning("could not remove container %s", getattr(container, "name", "?"))

    @staticmethod
    def _remove_volume(volume: object | None) -> None:
        if volume is None:
            return
        try:
            volume.remove(force=True)  # type: ignore[attr-defined]
        except DockerException:
            logger.warning("could not remove volume %s", getattr(volume, "name", "?"))


_default_runner: SandboxRunner | None = None


def run_in_sandbox(
    project_id: str,
    image: str | None,
    commands: Sequence[str | SandboxCommand],
    files_scope: Sequence[str] | None = None,
    timeout: int | None = None,
    mem: str | None = None,
    cpu: float | None = None,
    network: bool = False,
    *,
    install: bool = True,
    install_dirs: Sequence[str] = (".",),
    install_network: bool | None = None,
    stop_on_failure: bool = False,
) -> SandboxResult:
    global _default_runner
    if _default_runner is None:
        _default_runner = SandboxRunner()
    return _default_runner.run(
        project_id, image, commands, files_scope, timeout, mem, cpu, network,
        install=install, install_dirs=install_dirs, install_network=install_network,
        stop_on_failure=stop_on_failure,
    )


async def arun_in_sandbox(*args: object, **kwargs: object) -> SandboxResult:
    import asyncio

    return await asyncio.to_thread(run_in_sandbox, *args, **kwargs)  # type: ignore[arg-type]