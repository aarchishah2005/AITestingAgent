import io
import zipfile
from pathlib import Path

import pytest

from app.services.zip_extractor import ExtractionLimits, ZipValidationError, extract_zip

LIMITS = ExtractionLimits(max_files=100, max_total_bytes=1_000_000, max_file_bytes=500_000)


def _extract(tmp_path: Path, data: bytes, limits: ExtractionLimits = LIMITS):
    zip_path = tmp_path / "in.zip"
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    zip_path.write_bytes(data)
    dest = tmp_path / "ws" / "project"
    return dest, extract_zip(zip_path, dest, limits)


def test_extracts_valid_sample_and_skips_junk(tmp_path, sample_zip):
    dest, report = _extract(tmp_path, sample_zip)
    assert report.file_count == 12
    assert report.skipped_count == 2  # node_modules file + .env
    assert (dest / "sample-app/backend/server.js").is_file()
    assert not (dest / "sample-app/backend/node_modules").exists()
    assert not (dest / "sample-app/backend/.env").exists()


@pytest.mark.parametrize(
    "name",
    ["../evil.js", "a/../../evil.js", "/tmp/evil.js", "..\\evil.js", "C:/evil.js", "ok/../../../evil.js"],
)
def test_rejects_zip_slip(tmp_path, build_zip, name):
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, build_zip({"app/index.js": "ok", name: "pwned"}))
    assert exc.value.code == "unsafe_path"
    assert not (tmp_path / "evil.js").exists()
    assert not (tmp_path / "ws" / "project").exists()  # destination cleaned up


def test_rejects_symlink(tmp_path, build_zip):
    data = build_zip({"app/index.js": "ok"}, symlinks={"app/link.js": "/etc/passwd"})
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, data)
    assert exc.value.code == "symlink"
    assert not (tmp_path / "ws" / "project").exists()


def test_rejects_disallowed_extension(tmp_path, build_zip):
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, build_zip({"app/index.js": "ok", "app/run.exe": "MZ"}))
    assert exc.value.code == "disallowed_extension"


def test_enforces_file_count(tmp_path, build_zip):
    limits = ExtractionLimits(max_files=2, max_total_bytes=10_000, max_file_bytes=1_000)
    data = build_zip({"a.js": "1", "b.js": "2", "c.js": "3"})
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, data, limits)
    assert exc.value.code == "too_many_files"


def test_enforces_total_and_single_file_size(tmp_path, build_zip):
    limits = ExtractionLimits(max_files=10, max_total_bytes=150, max_file_bytes=100)
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, build_zip({"a.js": "x" * 200}), limits)
    assert exc.value.code == "file_too_large"
    with pytest.raises(ZipValidationError) as exc2:
        _extract(tmp_path / "second", build_zip({"a.js": "x" * 90, "b.js": "y" * 90}), limits)
    assert exc2.value.code == "too_large"


def test_rejects_non_zip(tmp_path):
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, b"definitely not a zip")
    assert exc.value.code == "not_a_zip"


def test_rejects_empty_archive(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("node_modules/x.js", "skipped")
    with pytest.raises(ZipValidationError) as exc:
        _extract(tmp_path, buf.getvalue())
    assert exc.value.code == "empty_archive"