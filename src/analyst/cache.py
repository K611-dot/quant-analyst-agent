"""A dumb, honest disk cache.

Public filing and price endpoints are rate-limited and slow. Iterating on a
prompt shouldn't mean re-fetching a 10-K index thirty times, and SEC's fair-use
policy shouldn't be spent on repeat requests.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class DiskCache:
    """Key/value JSON cache with per-entry TTL. Corrupt entries are treated as misses."""

    def __init__(self, root: Path, ttl_seconds: float = 60 * 60 * 12) -> None:
        self._root = root
        self._ttl = ttl_seconds

    def _path_for(self, key: str) -> Path:
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
        return self._root / f"{digest}.json"

    def get(self, key: str) -> Any | None:
        path = self._path_for(key)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        if time.time() - raw.get("stored_at", 0) > self._ttl:
            return None
        return raw.get("value")

    def set(self, key: str, value: Any) -> None:
        path = self._path_for(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps({"stored_at": time.time(), "key": key, "value": value})
            # Write-then-rename so a crash mid-write can't leave a torn entry.
            tmp = path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(path)
        except OSError:
            # A cache that can't write is a slow cache, not a broken program.
            return


class NullCache(DiskCache):
    """Used by tests and `--no-cache` so behaviour is deterministic."""

    def __init__(self) -> None:
        super().__init__(Path("."), ttl_seconds=0)

    def get(self, key: str) -> Any | None:
        return None

    def set(self, key: str, value: Any) -> None:
        return None
