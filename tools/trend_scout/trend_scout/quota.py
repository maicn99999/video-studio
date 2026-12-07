"""YouTube Data API quota accounting, key rotation and cost estimation.

YouTube quota resets at midnight Pacific time, so usage is tracked per
Pacific day. Keys are stored only as short fingerprints in the ledger file.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable
from zoneinfo import ZoneInfo

# Official unit costs (https://developers.google.com/youtube/v3/determine_quota_cost).
UNIT_COSTS: dict[str, int] = {
    "search": 100,
    "videos": 1,
    "channels": 1,
    "playlistItems": 1,
}
MAX_IDS_PER_CALL = 50
PACIFIC = ZoneInfo("America/Los_Angeles")


class QuotaExhausted(RuntimeError):
    """No configured API key has enough quota left for the next call."""


def fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def pacific_day(now: datetime) -> str:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(PACIFIC).date().isoformat()


class QuotaLedger:
    """Units spent per key fingerprint for the current Pacific day.

    Persists to ``path`` (JSON) when given, otherwise stays in memory.
    """

    def __init__(self, path: str | Path | None, clock: Callable[[], datetime] | None = None):
        self.path = Path(path) if path is not None else None
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._day = pacific_day(self._clock())
        self._used: dict[str, int] = {}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data.get("day") == self._day:
                    self._used = {k: int(v) for k, v in data.get("used", {}).items()}
            except (OSError, ValueError, TypeError):
                self._used = {}

    def _roll(self) -> None:
        today = pacific_day(self._clock())
        if today != self._day:
            self._day, self._used = today, {}

    def used(self, fp: str) -> int:
        self._roll()
        return self._used.get(fp, 0)

    def add(self, fp: str, units: int) -> None:
        self._roll()
        self._used[fp] = self._used.get(fp, 0) + units
        self._save()

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"day": self._day, "used": self._used}, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)


class KeyPool:
    """Rotates across API keys, keeping each one under its daily budget."""

    def __init__(self, keys: Iterable[str], ledger: QuotaLedger, daily_limit: int = 10_000, safety_margin: int = 500):
        self.keys = list(dict.fromkeys(k for k in keys if k))
        self.ledger = ledger
        self.daily_limit = daily_limit
        self.safety_margin = safety_margin
        self._exhausted: set[str] = set()

    def remaining(self, key: str) -> int:
        if key in self._exhausted:
            return 0
        return max(0, self.daily_limit - self.safety_margin - self.ledger.used(fingerprint(key)))

    def total_remaining(self) -> int:
        return sum(self.remaining(k) for k in self.keys)

    def acquire(self, cost: int) -> str:
        """Return the first key that can afford ``cost`` units."""
        for key in self.keys:
            if self.remaining(key) >= cost:
                return key
        raise QuotaExhausted(f"no API key has {cost} quota units left today (keys configured: {len(self.keys)})")

    def charge(self, key: str, units: int) -> None:
        self.ledger.add(fingerprint(key), units)

    def mark_exhausted(self, key: str) -> None:
        """Called when the API itself reports the key as out of quota / invalid."""
        self._exhausted.add(key)


@dataclass
class CostEstimate:
    """Upper-bound quota estimate for one channel run (cache hits cost 0)."""

    channel: str
    search_calls: int = 0
    cached_search_calls: int = 0
    videos_calls: int = 0
    channels_calls: int = 0
    playlist_calls: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def total_units(self) -> int:
        return (
            self.search_calls * UNIT_COSTS["search"]
            + self.videos_calls * UNIT_COSTS["videos"]
            + self.channels_calls * UNIT_COSTS["channels"]
            + self.playlist_calls * UNIT_COSTS["playlistItems"]
        )


def batches_needed(n: int, size: int = MAX_IDS_PER_CALL) -> int:
    return math.ceil(n / size) if n > 0 else 0


def estimate_channel_cost(
    channel,
    is_search_cached: Callable[[str, int, str], bool] | None = None,
) -> CostEstimate:
    """Estimate the worst-case quota cost of :func:`pipeline.scout_channel`.

    ``is_search_cached(keyword, window_days, order)`` lets the caller discount
    searches already in the cache. Per-video/channel caches are not discounted,
    so the estimate is an upper bound.
    """
    est = CostEstimate(channel=channel.slug)
    total_searches = len(channel.keywords) * len(channel.windows_days) * len(channel.orders)
    for kw in channel.keywords:
        for window in channel.windows_days:
            for order in channel.orders:
                if is_search_cached and is_search_cached(kw, window, order):
                    est.cached_search_calls += 1
                else:
                    est.search_calls += 1
    max_candidates = total_searches * channel.max_results
    est.videos_calls = batches_needed(max_candidates)
    est.channels_calls = batches_needed(max_candidates)
    baseline_channels = min(max_candidates, channel.max_baseline_channels)
    est.playlist_calls = baseline_channels
    est.videos_calls += batches_needed(baseline_channels * channel.outlier_sample)
    est.notes.append(
        f"{total_searches} search.list ({est.cached_search_calls} cached), "
        f"<= {max_candidates} candidate videos, <= {baseline_channels} channel baselines"
    )
    return est
