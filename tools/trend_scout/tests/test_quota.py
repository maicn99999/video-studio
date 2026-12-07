from datetime import datetime, timedelta, timezone

import pytest

from trend_scout.config import ChannelConfig
from trend_scout.quota import KeyPool, QuotaExhausted, QuotaLedger, estimate_channel_cost, fingerprint, pacific_day


def test_pacific_day_boundary():
    # 07:59 UTC on Dec 7 is still Dec 6 in Los Angeles (UTC-8)
    assert pacific_day(datetime(2026, 12, 7, 7, 59, tzinfo=timezone.utc)) == "2026-12-06"
    assert pacific_day(datetime(2026, 12, 7, 8, 0, tzinfo=timezone.utc)) == "2026-12-07"


def test_ledger_persists_and_resets_each_pacific_day(tmp_path):
    path = tmp_path / "state" / "quota.json"
    t = [datetime(2026, 12, 7, 12, tzinfo=timezone.utc)]
    ledger = QuotaLedger(path, clock=lambda: t[0])
    ledger.add("fp", 300)
    assert QuotaLedger(path, clock=lambda: t[0]).used("fp") == 300
    assert "secret" not in path.read_text()
    t[0] += timedelta(days=1)
    assert QuotaLedger(path, clock=lambda: t[0]).used("fp") == 0
    assert ledger.used("fp") == 0  # rolls over in-process too


def test_key_pool_rotation_and_exhaustion():
    ledger = QuotaLedger(None)
    pool = KeyPool(["k1", "k2", "k1"], ledger, daily_limit=1000, safety_margin=100)
    assert pool.keys == ["k1", "k2"]
    assert pool.total_remaining() == 1800
    ledger.add(fingerprint("k1"), 850)  # k1 has 50 left
    assert pool.acquire(1) == "k1"
    assert pool.acquire(100) == "k2"
    pool.mark_exhausted("k2")
    with pytest.raises(QuotaExhausted):
        pool.acquire(100)
    assert pool.remaining("k2") == 0


def test_estimate_channel_cost_upper_bound():
    ch = ChannelConfig(slug="a", name="A", niche="N", keywords=["x", "y"], max_results=25, outlier_sample=15,
                       max_baseline_channels=40)
    est = estimate_channel_cost(ch)
    # 2 keywords x 2 windows x 2 orders = 8 searches; <= 200 candidates
    assert est.search_calls == 8
    assert est.videos_calls == 4 + 12  # candidates (200/50) + baselines (40*15/50)
    assert est.channels_calls == 4
    assert est.playlist_calls == 40
    assert est.total_units == 800 + 16 + 4 + 40

    cached = estimate_channel_cost(ch, lambda kw, w, o: kw == "x")
    assert cached.search_calls == 4 and cached.cached_search_calls == 4
    assert cached.total_units == est.total_units - 400
