"""Read-only YouTube Data API v3 client with caching and key rotation.

Only public, key-authenticated read endpoints are used (search, videos,
channels, playlistItems). No OAuth, no account login, no write calls.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Protocol

from .cache import JsonCache
from .config import CacheConfig
from .quota import MAX_IDS_PER_CALL, UNIT_COSTS, KeyPool

log = logging.getLogger(__name__)

API_BASE = "https://www.googleapis.com/youtube/v3"
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}
BAD_KEY_REASONS = {"keyInvalid", "keyExpired", "accessNotConfigured", "ipRefererBlocked"}


class ApiError(RuntimeError):
    def __init__(self, status: int, reason: str, message: str = ""):
        super().__init__(f"YouTube API error {status} ({reason}): {message}")
        self.status = status
        self.reason = reason


class QuotaExceededError(ApiError):
    """The key used for the request is out of quota for today."""


class InvalidKeyError(ApiError):
    """The key used for the request is rejected by the API."""


class Transport(Protocol):
    def __call__(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]: ...


def classify_error(status: int, payload: dict[str, Any] | None) -> ApiError:
    """Map an API error response body to the matching exception class."""
    error = (payload or {}).get("error") or {}
    errors = error.get("errors") or [{}]
    reason = errors[0].get("reason", "") or ""
    message = error.get("message", "")
    if reason in QUOTA_REASONS:
        return QuotaExceededError(status, reason, message)
    if reason in BAD_KEY_REASONS or (status == 400 and "API key" in message):
        return InvalidKeyError(status, reason or "badKey", message)
    return ApiError(status, reason, message)


class HttpTransport:
    """Real HTTP transport (uses ``requests``); retries 5xx/network errors."""

    def __init__(self, base_url: str = API_BASE, timeout: float = 30, retries: int = 3,
                 sleep: Callable[[float], None] = time.sleep, session=None):
        import requests  # imported lazily so tests do not need network libs

        self._requests = requests
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.retries = retries
        self.sleep = sleep
        self.session = session or requests.Session()

    def __call__(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{endpoint}"
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            try:
                resp = self.session.get(url, params=params, timeout=self.timeout)
            except self._requests.RequestException as exc:  # network problem
                last_exc = exc
                self.sleep(2 ** attempt)
                continue
            if resp.status_code == 200:
                return resp.json()
            try:
                payload = resp.json()
            except ValueError:
                payload = None
            err = classify_error(resp.status_code, payload)
            if resp.status_code >= 500 and attempt + 1 < self.retries:
                last_exc = err
                self.sleep(2 ** attempt)
                continue
            raise err
        raise ApiError(0, "network", str(last_exc))


@dataclass
class ClientStats:
    api_calls: int = 0
    cache_hits: int = 0
    units_spent: int = 0


def day_start_utc(now: datetime, days_back: int) -> str:
    """``publishedAfter`` rounded to 00:00 UTC so cache keys are stable for a day."""
    start = (now.astimezone(timezone.utc) - timedelta(days=days_back)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return start.strftime("%Y-%m-%dT%H:%M:%SZ")


def _chunks(items: list[str], size: int = MAX_IDS_PER_CALL) -> Iterable[list[str]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


class YouTubeClient:
    def __init__(self, transport: Transport, key_pool: KeyPool, cache: JsonCache,
                 ttl: CacheConfig | None = None):
        self.transport = transport
        self.pool = key_pool
        self.cache = cache
        self.ttl = ttl or CacheConfig()
        self.stats = ClientStats()

    # ------------------------------------------------------------------ core
    def _request(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        cost = UNIT_COSTS[endpoint]
        while True:
            key = self.pool.acquire(cost)  # raises QuotaExhausted when none left
            try:
                data = self.transport(endpoint, {**params, "key": key})
            except (QuotaExceededError, InvalidKeyError) as exc:
                log.warning("API key %s… unusable (%s); rotating", key[:4], exc.reason)
                self.pool.mark_exhausted(key)
                continue
            except ApiError:
                self.pool.charge(key, cost)  # failed requests still consume quota
                self.stats.units_spent += cost
                raise
            self.pool.charge(key, cost)
            self.stats.api_calls += 1
            self.stats.units_spent += cost
            return data

    # ---------------------------------------------------------------- search
    @staticmethod
    def search_params(query: str, published_after: str, order: str, region: str,
                      language: str, max_results: int) -> dict[str, Any]:
        return {
            "part": "snippet",
            "type": "video",
            "q": query,
            "order": order,
            "publishedAfter": published_after,
            "regionCode": region,
            "relevanceLanguage": language,
            "maxResults": max_results,
        }

    def search_is_cached(self, params: dict[str, Any]) -> bool:
        return self.cache.has("search", params, self.ttl.search_hours * 3600)

    def search(self, params: dict[str, Any]) -> list[str]:
        """Run one ``search.list`` call (100 units) and return video ids."""
        cached = self.cache.get("search", params, self.ttl.search_hours * 3600)
        if cached is not None:
            self.stats.cache_hits += 1
            return list(cached)
        data = self._request("search", params)
        ids = [
            item["id"]["videoId"]
            for item in data.get("items", [])
            if isinstance(item.get("id"), dict) and item["id"].get("videoId")
        ]
        self.cache.set("search", params, ids)
        return ids

    # ------------------------------------------------- id-batched resources
    def _batched(self, endpoint: str, namespace: str, part: str, ids: Iterable[str],
                 ttl_hours: float) -> dict[str, dict[str, Any]]:
        unique = list(dict.fromkeys(i for i in ids if i))
        found: dict[str, dict[str, Any]] = {}
        missing: list[str] = []
        for item_id in unique:
            cached = self.cache.get(namespace, item_id, ttl_hours * 3600)
            if cached is not None:
                found[item_id] = cached
                self.stats.cache_hits += 1
            else:
                missing.append(item_id)
        for chunk in _chunks(missing):
            data = self._request(endpoint, {"part": part, "id": ",".join(chunk), "maxResults": MAX_IDS_PER_CALL})
            for item in data.get("items", []):
                found[item["id"]] = item
                self.cache.set(namespace, item["id"], item)
        return found

    def videos(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """``videos.list`` (1 unit per 50 ids): snippet, statistics, contentDetails."""
        return self._batched("videos", "video", "snippet,statistics,contentDetails", ids, self.ttl.videos_hours)

    def channels(self, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        """``channels.list`` (1 unit per 50 ids): snippet, statistics, contentDetails."""
        return self._batched("channels", "channel", "snippet,statistics,contentDetails", ids, self.ttl.channels_hours)

    def recent_uploads(self, uploads_playlist_id: str, count: int) -> list[str]:
        """Latest ``count`` video ids from a channel's uploads playlist (1 unit)."""
        params = {"part": "contentDetails", "playlistId": uploads_playlist_id, "maxResults": min(count, 50)}
        cached = self.cache.get("playlist", params, self.ttl.playlist_hours * 3600)
        if cached is not None:
            self.stats.cache_hits += 1
            return list(cached)
        try:
            data = self._request("playlistItems", params)
        except ApiError as exc:
            if exc.status == 404:  # playlist hidden / removed
                self.cache.set("playlist", params, [])
                return []
            raise
        ids = [it["contentDetails"]["videoId"] for it in data.get("items", []) if it.get("contentDetails")]
        self.cache.set("playlist", params, ids)
        return ids
