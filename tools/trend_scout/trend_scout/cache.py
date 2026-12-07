"""Small JSON cache keyed by request parameters, used to save API quota."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable


def cache_key(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class JsonCache:
    """File-backed cache (or in-memory when ``directory`` is ``None``).

    Entries are stored as ``<dir>/<namespace>/<sha256>.json`` with the time they
    were saved; ``get`` ignores entries older than ``ttl_seconds``.
    """

    def __init__(self, directory: str | Path | None, clock: Callable[[], float] = time.time):
        self.directory = Path(directory) if directory is not None else None
        self._memory: dict[tuple[str, str], tuple[float, Any]] = {}
        self._clock = clock

    def _path(self, namespace: str, digest: str) -> Path:
        assert self.directory is not None
        return self.directory / namespace / f"{digest}.json"

    def _load(self, namespace: str, key: Any) -> tuple[float, Any] | None:
        digest = cache_key(key)
        if self.directory is None:
            return self._memory.get((namespace, digest))
        path = self._path(namespace, digest)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return float(data["saved_at"]), data["value"]
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def get(self, namespace: str, key: Any, ttl_seconds: float) -> Any | None:
        entry = self._load(namespace, key)
        if entry is None:
            return None
        saved_at, value = entry
        if self._clock() - saved_at > ttl_seconds:
            return None
        return value

    def has(self, namespace: str, key: Any, ttl_seconds: float) -> bool:
        return self.get(namespace, key, ttl_seconds) is not None

    def set(self, namespace: str, key: Any, value: Any) -> None:
        digest = cache_key(key)
        now = self._clock()
        if self.directory is None:
            self._memory[(namespace, digest)] = (now, value)
            return
        path = self._path(namespace, digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved_at": now, "value": value}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
