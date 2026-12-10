"""Mermaid-safe identifiers and labels. Uploaded code is untrusted, so everything is sanitized."""

import re

_ID_BAD = re.compile(r"[^0-9A-Za-z_]")
_LABEL_BAD = re.compile(r'["`<>\[\]{}|#;\\]')


def ident(text: str, prefix: str = "n") -> str:
    s = _ID_BAD.sub("_", text).strip("_") or prefix
    return s if s[0].isalpha() else f"{prefix}_{s}"


def label(text: str, limit: int = 60) -> str:
    t = " ".join(_LABEL_BAD.sub(" ", text).split())
    return t if len(t) <= limit else t[: limit - 3] + "..."


class IdMap:
    """Stable, unique (case-insensitive) identifiers per key."""

    def __init__(self) -> None:
        self._by_key: dict[str, str] = {}
        self._used: set[str] = set()

    def get(self, key: str, name: str | None = None, prefix: str = "n") -> str:
        if key in self._by_key:
            return self._by_key[key]
        base = ident(name or key, prefix)
        candidate, i = base, 2
        while candidate.lower() in self._used:
            candidate = f"{base}_{i}"
            i += 1
        self._used.add(candidate.lower())
        self._by_key[key] = candidate
        return candidate