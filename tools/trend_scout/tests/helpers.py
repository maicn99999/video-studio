"""Shared test helpers (simulated API only, no network)."""

from datetime import datetime, timezone
from pathlib import Path

from trend_scout.cache import JsonCache
from trend_scout.config import CacheConfig
from trend_scout.quota import KeyPool, QuotaLedger
from trend_scout.youtube import YouTubeClient

NOW = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)
TOOL_DIR = Path(__file__).resolve().parent.parent


def make_client(transport, keys=("k1",), cache=None, ledger=None, limit=10_000, margin=500):
    pool = KeyPool(keys, ledger or QuotaLedger(None, clock=lambda: NOW), limit, margin)
    return YouTubeClient(transport, pool, cache if cache is not None else JsonCache(None), CacheConfig())
