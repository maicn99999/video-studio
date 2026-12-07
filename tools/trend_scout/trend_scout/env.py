"""Minimal ``.env`` loader and API-key discovery (keys are never logged)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping


def load_dotenv(path: str | Path, environ: dict[str, str] | None = None) -> int:
    """Load ``KEY=VALUE`` lines into ``environ`` without overriding existing values.

    Returns the number of variables that were set.
    """
    environ = os.environ if environ is None else environ
    path = Path(path)
    if not path.is_file():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):]
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key and key not in environ:
            environ[key] = value
            count += 1
    return count


def youtube_api_keys(environ: Mapping[str, str] | None = None) -> list[str]:
    """Return configured YouTube API keys, de-duplicated, in order.

    ``YOUTUBE_API_KEYS`` (comma separated) enables key rotation;
    ``YOUTUBE_API_KEY`` is accepted for a single key.
    """
    environ = os.environ if environ is None else environ
    raw = [environ.get("YOUTUBE_API_KEYS", ""), environ.get("YOUTUBE_API_KEY", "")]
    keys: list[str] = []
    for chunk in raw:
        for key in chunk.split(","):
            key = key.strip()
            if key and key not in keys:
                keys.append(key)
    return keys
