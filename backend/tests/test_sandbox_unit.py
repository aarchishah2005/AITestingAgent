import os
import tarfile

import pytest

from app.core.config import Settings
from app.services.sandbox import (
    SandboxError,
    SandboxRunner,
    build_workspace_tar,
    collect_files,
    normalize_workdir,
)

TREE = {
    "package.json": "{}",
    "package-lock.json": "{}",
    "src/a.js": "1",
    "tests/a.test.js": "2",
    "other/b.js": "3",
    "node_modules/x/i.js": "4",
    "backend/package.json": "{}",
    "backend/server.js": "5",
    "backend/deep/c.js": "6",
}


def test_scope_includes_top_level_files_and_skips_node_modules(tmp_path, write_tree):
    write_tree(tmp_path, TREE)
    files = collect_files(tmp_path, scope=["src"], top_level_dirs=["."])
    assert set(files) == {"package.json", "package-lock.json", "src/a.js"}


def test_no_scope_copies_everything_except_node_modules(tmp_path, write_tree):
    write_tree(tmp_path, TREE)
    files = collect_files(tmp_path, scope=None)
    assert "node_modules/x/i.js" not in files and "other/b.js" in files


def test_install_dir_top_level_files_always_included(tmp_path, write_tree):
    write_tree(tmp_path, TREE)
    files = collect_files(tmp_path, scope=["src"], top_level_dirs=["backend"])
    assert {"backend/package.json", "backend/server.js", "src/a.js"} == set(files)  # not backend/deep


def test_scope_cannot_escape_workspace(tmp_path, write_tree):
    root = tmp_path / "ws"
    write_tree(root, {"a.js": "1"})
    (tmp_path / "secret.txt").write_text("s")
    with pytest.raises(SandboxError):
        collect_files(root, scope=["../secret.txt"])


def test_symlinks_are_not_copied(tmp_path, write_tree):
    root = tmp_path / "ws"
    write_tree(root, {"a.js": "1"})
    (tmp_path / "secret.txt").write_text("s")
    try:
        os.symlink(tmp_path / "secret.txt", root / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not supported here")
    assert set(collect_files(root, scope=None)) == {"a.js"}


def test_build_tar_contents_and_limit(tmp_path, write_tree):
    write_tree(tmp_path, TREE)
    fileobj, count, total = build_workspace_tar(tmp_path, ["src"], ["."], max_bytes=10_000)
    try:
        with tarfile.open(fileobj=fileobj) as tar:
            assert sorted(tar.getnames()) == ["package-lock.json", "package.json", "src/a.js"]
            assert all(m.uid == 1000 and m.gid == 1000 for m in tar.getmembers())
    finally:
        fileobj.close()
    assert (count, total) == (3, 5)

    with pytest.raises(SandboxError):
        build_workspace_tar(tmp_path, None, [], max_bytes=3)


def test_empty_selection_is_an_error(tmp_path, write_tree):
    write_tree(tmp_path, {"node_modules/x/i.js": "4"})
    with pytest.raises(SandboxError):
        build_workspace_tar(tmp_path, None, [], max_bytes=1000)


def test_normalize_workdir():
    assert normalize_workdir(".") == "."
    assert normalize_workdir("backend/") == "backend"
    assert normalize_workdir("a\\b") == "a/b"
    for bad in ("../x", "/etc", "a/../.."):
        with pytest.raises(SandboxError):
            normalize_workdir(bad)


def test_run_validates_arguments_before_touching_docker(tmp_path):
    runner = SandboxRunner(settings=Settings(workspaces_dir=tmp_path, _env_file=None))
    with pytest.raises(SandboxError):
        runner.run("not-a-valid-id", commands=["echo hi"])
    with pytest.raises(SandboxError):
        runner.run("0" * 32, commands=["echo hi"], mem="lots")
    with pytest.raises(SandboxError):
        runner.run("0" * 32, commands=["echo hi"], cpu=64)
    with pytest.raises(SandboxError, match="Workspace not found"):
        runner.run("0" * 32, commands=["echo hi"])