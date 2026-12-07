from datetime import datetime, timezone

import pytest
from helpers import NOW, make_client

from trend_scout.cache import JsonCache
from trend_scout.quota import QuotaExhausted, QuotaLedger, fingerprint
from trend_scout.youtube import (
    ApiError,
    HttpTransport,
    InvalidKeyError,
    QuotaExceededError,
    YouTubeClient,
    classify_error,
    day_start_utc,
)


def search_params(q="nấu ăn nhanh", order="viewCount"):
    return YouTubeClient.search_params(q, day_start_utc(NOW, 30), order, "VN", "vi", 20)


def test_day_start_utc_rounds_to_midnight():
    assert day_start_utc(datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc), 7) == "2026-11-30T00:00:00Z"


def test_search_is_cached_and_costs_100_units_once(client, transport):
    ids = client.search(search_params())
    assert len(ids) == 20
    again = client.search(search_params())
    assert again == ids
    assert [c[0] for c in transport.calls] == ["search"]
    assert client.stats.units_spent == 100 and client.stats.cache_hits == 1
    assert client.search_is_cached(search_params())
    assert "key" not in str(client.cache._memory)  # API keys never end up in cache keys


def test_search_order_date_is_newest_first(client, transport):
    ids = client.search(search_params(order="date"))
    published = [client.videos(ids)[i]["snippet"]["publishedAt"] for i in ids]
    assert published == sorted(published, reverse=True)


def test_videos_are_batched_by_50_and_cached_per_id(client, transport):
    ids = []
    for q in ("a", "b", "c"):
        ids += client.search(YouTubeClient.search_params(q, day_start_utc(NOW, 30), "viewCount", "VN", "vi", 50))
    assert len(set(ids)) > 100
    items = client.videos(ids)
    assert set(items) == set(ids)
    video_calls = [c for c in transport.calls if c[0] == "videos"]
    assert len(video_calls) == -(-len(set(ids)) // 50)
    assert all(len(c[1]["id"].split(",")) <= 50 for c in video_calls)
    client.videos(ids[:10])
    assert len([c for c in transport.calls if c[0] == "videos"]) == len(video_calls)  # served from cache


def test_rotates_to_next_key_when_quota_exceeded(transport):
    transport.exhausted_keys.add("k1")
    ledger = QuotaLedger(None, clock=lambda: NOW)
    client = make_client(transport, keys=("k1", "k2"), ledger=ledger)
    client.search(search_params())
    assert [c[1]["key"] for c in transport.calls] == ["k1", "k2"]
    assert ledger.used(fingerprint("k2")) == 100
    assert ledger.used(fingerprint("k1")) == 0
    assert client.pool.remaining("k1") == 0


def test_rotates_on_invalid_key_and_fails_when_all_exhausted(transport):
    transport.bad_keys.add("bad")
    transport.exhausted_keys.add("k2")
    client = make_client(transport, keys=("bad", "k2"))
    with pytest.raises(QuotaExhausted):
        client.search(search_params())


def test_local_budget_moves_to_next_key_before_calling(transport):
    ledger = QuotaLedger(None, clock=lambda: NOW)
    ledger.add(fingerprint("k1"), 9_450)  # 50 units left under limit 10000 - margin 500
    client = make_client(transport, keys=("k1", "k2"), ledger=ledger)
    client.search(search_params())  # needs 100 -> k2
    client.channels(["UCx"])  # needs 1 -> k1 still fine
    assert [c[1]["key"] for c in transport.calls] == ["k2", "k1"]


def test_other_api_errors_are_charged_and_raised():
    def boom(endpoint, params):
        raise ApiError(400, "badRequest", "nope")

    ledger = QuotaLedger(None, clock=lambda: NOW)
    client = make_client(boom, ledger=ledger)
    with pytest.raises(ApiError):
        client.channels(["UC1"])
    assert ledger.used(fingerprint("k1")) == 1


def test_recent_uploads_and_missing_playlist(client, transport):
    channel_id = next(iter(transport._channels))
    uploads = transport._channels[channel_id]["contentDetails"]["relatedPlaylists"]["uploads"]
    assert len(client.recent_uploads(uploads, 12)) == 12
    assert client.recent_uploads("UUmissing", 12) == []


@pytest.mark.parametrize(
    "status,reason,cls",
    [(403, "quotaExceeded", QuotaExceededError), (403, "dailyLimitExceeded", QuotaExceededError),
     (400, "keyInvalid", InvalidKeyError), (404, "videoNotFound", ApiError)],
)
def test_classify_error(status, reason, cls):
    err = classify_error(status, {"error": {"message": "m", "errors": [{"reason": reason}]}})
    assert type(err) is cls and err.reason == reason


class _Resp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class _Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def get(self, url, params=None, timeout=None):
        self.requests.append((url, params))
        return self.responses.pop(0)


def test_http_transport_retries_5xx_then_succeeds():
    session = _Session([_Resp(503, {"error": {"errors": [{"reason": "backendError"}]}}), _Resp(200, {"items": []})])
    t = HttpTransport(session=session, sleep=lambda s: None)
    assert t("videos", {"id": "x", "key": "k"}) == {"items": []}
    assert session.requests[0][0].endswith("/youtube/v3/videos")


def test_http_transport_raises_quota_error_without_retry():
    session = _Session([_Resp(403, {"error": {"message": "q", "errors": [{"reason": "quotaExceeded"}]}})])
    t = HttpTransport(session=session, sleep=lambda s: None)
    with pytest.raises(QuotaExceededError):
        t("search", {"key": "k"})
    assert len(session.requests) == 1


def test_disk_cache_survives_new_client(tmp_path, transport):
    c1 = make_client(transport, cache=JsonCache(tmp_path))
    c1.search(search_params())
    c2 = make_client(transport, cache=JsonCache(tmp_path))
    c2.search(search_params())
    assert c2.stats.units_spent == 0 and c2.stats.cache_hits == 1
