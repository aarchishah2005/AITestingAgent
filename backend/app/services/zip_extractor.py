"""Safe ZIP extraction: size/count limits, extension allow-list, zip-slip and symlink protection.

Two phases: validate every entry first (no writes), then extract with streaming byte
limits (declared sizes in a ZIP header can lie).
"""

import re
import shutil
import stat
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

ALLOWED_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts",
        ".json", ".html", ".htm", ".css", ".scss", ".sass", ".less",
        ".md", ".txt", ".yml", ".yaml", ".sql", ".lock", ".lockb",
        ".svg", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp",
        ".woff", ".woff2", ".ttf",
    }
)
ALLOWED_FILENAMES: frozenset[str] = frozenset(
    {
        "dockerfile", "license", "readme", "makefile", ".gitignore", ".dockerignore",
        ".npmrc", ".nvmrc", ".prettierrc", ".eslintrc", ".editorconfig", ".babelrc",
        ".gitattributes", ".env.example", ".env.sample", ".env.template",
    }
)
SKIPPED_DIRS: frozenset[str] = frozenset(
    {"node_modules", ".git", "__macosx", ".idea", ".vscode", "dist", "build",
     "coverage", ".next", ".cache"}
)
SKIPPED_FILES: frozenset[str] = frozenset({".ds_store", "thumbs.db"})
ENV_TEMPLATES: frozenset[str] = frozenset({".env.example", ".env.sample", ".env.template"})

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_CHUNK = 64 * 1024
_MAX_ENTRIES_FACTOR = 20


class ZipValidationError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ExtractionLimits:
    max_files: int
    max_total_bytes: int
    max_file_bytes: int
    allowed_extensions: frozenset[str] = ALLOWED_EXTENSIONS


@dataclass
class ExtractionReport:
    file_count: int = 0
    total_bytes: int = 0
    skipped_count: int = 0
    skipped_sample: list[str] = field(default_factory=list)


def _safe_parts(name: str) -> tuple[str, ...]:
    if "\x00" in name:
        raise ZipValidationError("unsafe_path", "Archive contains an invalid file name.")
    norm = name.replace("\\", "/")
    if norm.startswith("/") or _DRIVE_RE.match(norm):
        raise ZipValidationError("unsafe_path", f"Absolute path in archive: {name!r}")
    parts = tuple(p for p in norm.split("/") if p not in ("", "."))
    if any(p == ".." for p in parts):
        raise ZipValidationError("unsafe_path", f"Path traversal in archive: {name!r}")
    return parts


def _check_type(info: zipfile.ZipInfo) -> None:
    fmt = stat.S_IFMT(info.external_attr >> 16)
    if fmt == stat.S_IFLNK:
        raise ZipValidationError("symlink", f"Symlinks are not allowed: {info.filename!r}")
    if fmt not in (0, stat.S_IFREG, stat.S_IFDIR):
        raise ZipValidationError("special_file", f"Special file not allowed: {info.filename!r}")


def _is_skipped(parts: tuple[str, ...]) -> bool:
    if any(p.lower() in SKIPPED_DIRS for p in parts[:-1]):
        return True
    name = parts[-1].lower()
    if name in SKIPPED_FILES:
        return True
    return name.startswith(".env") and name not in ENV_TEMPLATES


def _is_allowed(name: str, allowed: frozenset[str]) -> bool:
    lower = name.lower()
    return lower in ALLOWED_FILENAMES or PurePosixPath(lower).suffix in allowed


def _validate(
    zf: zipfile.ZipFile, dest: Path, limits: ExtractionLimits, report: ExtractionReport
) -> list[tuple[zipfile.ZipInfo, Path]]:
    infos = zf.infolist()
    if len(infos) > limits.max_files * _MAX_ENTRIES_FACTOR:
        raise ZipValidationError("too_many_files", "Archive has too many entries.")

    plan: list[tuple[zipfile.ZipInfo, Path]] = []
    total = 0
    for info in infos:
        parts = _safe_parts(info.filename)
        _check_type(info)
        if info.flag_bits & 0x1:
            raise ZipValidationError("encrypted", "Encrypted archives are not supported.")
        if not parts or info.is_dir():
            continue
        if _is_skipped(parts):
            report.skipped_count += 1
            if len(report.skipped_sample) < 10:
                report.skipped_sample.append("/".join(parts))
            continue
        if not _is_allowed(parts[-1], limits.allowed_extensions):
            raise ZipValidationError(
                "disallowed_extension", f"File type not allowed: {'/'.join(parts)}"
            )
        if info.file_size > limits.max_file_bytes:
            raise ZipValidationError("file_too_large", f"File too large: {'/'.join(parts)}")
        total += info.file_size
        if total > limits.max_total_bytes:
            raise ZipValidationError("too_large", "Uncompressed archive size exceeds the limit.")
        if len(plan) + 1 > limits.max_files:
            raise ZipValidationError("too_many_files", "Archive has too many files.")
        target = dest.joinpath(*parts).resolve()
        if not target.is_relative_to(dest):
            raise ZipValidationError("unsafe_path", f"Path escapes workspace: {info.filename!r}")
        plan.append((info, target))

    if not plan:
        raise ZipValidationError("empty_archive", "Archive contains no supported source files.")
    return plan


def _write(
    zf: zipfile.ZipFile,
    plan: list[tuple[zipfile.ZipInfo, Path]],
    limits: ExtractionLimits,
    report: ExtractionReport,
) -> None:
    for info, target in plan:
        target.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with zf.open(info) as src, open(target, "wb") as out:
            while chunk := src.read(_CHUNK):
                written += len(chunk)
                report.total_bytes += len(chunk)
                if written > limits.max_file_bytes or report.total_bytes > limits.max_total_bytes:
                    raise ZipValidationError("too_large", "Archive expands beyond the size limit.")
                out.write(chunk)
        report.file_count += 1


def extract_zip(zip_path: Path, dest: Path, limits: ExtractionLimits) -> ExtractionReport:
    """Extract zip_path into a NEW directory dest. On any failure dest is removed."""
    if not zipfile.is_zipfile(zip_path):
        raise ZipValidationError("not_a_zip", "Uploaded file is not a valid ZIP archive.")
    dest.mkdir(parents=True, exist_ok=False)
    dest_resolved = dest.resolve()
    report = ExtractionReport()
    try:
        with zipfile.ZipFile(zip_path) as zf:
            plan = _validate(zf, dest_resolved, limits, report)
            _write(zf, plan, limits, report)
    except ZipValidationError:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as exc:
        shutil.rmtree(dest, ignore_errors=True)
        raise ZipValidationError("invalid_archive", f"Archive could not be extracted: {exc}") from exc
    return report