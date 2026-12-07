"""Deterministic SIMULATED YouTube Data API + caption source.

Used by tests and by ``--simulate`` to exercise the full pipeline without an
API key. Every title, channel and number produced here is fake.
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from .metrics import parse_time
from .transcripts import Segment
from .youtube import ApiError, InvalidKeyError, QuotaExceededError

TITLE_TEMPLATES = [
    "{n} cách {kw} ai cũng làm được",
    "{kw} cho người mới bắt đầu | Hướng dẫn chi tiết {year}",
    "Sự thật về {kw} mà ít ai nói 😱",
    "Tôi đã thử {kw} trong 30 ngày và đây là kết quả",
    "Đừng {kw} nếu chưa xem video này!",
    "Top {n} {kw} đáng thử nhất {year}",
    "Bí quyết {kw} nhanh gọn tại nhà",
    "{kw} tiết kiệm chỉ với {n}0k? (THỬ THÁCH)",
    "Tại sao {kw} lại hot đến vậy?",
    "{kw} vs cách truyền thống: cái nào hơn?",
]
EXTRA_TAGS = ["mẹo hay", "hướng dẫn", "cho người mới", "tại nhà", "tiết kiệm", "nhanh gọn", "review", "bí quyết", "2026", "dễ làm"]
CHANNEL_NAMES = ["Góc Nhỏ", "Nhà Mình", "Sống Khỏe", "Học Nhanh", "Mẹo Vặt", "Vui Mỗi Ngày", "Khám Phá", "Chuyện Bếp",
                 "Tiết Kiệm", "Đời Sống", "Tự Làm", "Bí Kíp"]
DURATION_CHOICES = [45, 58, 150, 210, 330, 420, 540, 660, 780, 960, 1500]


def _seed(*parts: Any) -> int:
    return int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:12], 16)


def _iso_duration(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return "PT" + (f"{h}H" if h else "") + (f"{m}M" if m else "") + f"{s}S"


def _ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeYouTubeTransport:
    """Implements ``search``, ``videos``, ``channels`` and ``playlistItems``.

    Behaviour is a pure function of ``seed``, ``now`` and the request, so the
    same request always returns the same data. ``exhausted_keys`` / ``bad_keys``
    let tests exercise key rotation.
    """

    def __init__(self, now: datetime, seed: int = 7, n_channels: int = 12, videos_per_query: int = 60,
                 exhausted_keys: Sequence[str] = (), bad_keys: Sequence[str] = ()):
        self.now = now
        self.seed = seed
        self.n_channels = n_channels
        self.videos_per_query = videos_per_query
        self.exhausted_keys = set(exhausted_keys)
        self.bad_keys = set(bad_keys)
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._videos: dict[str, dict[str, Any]] = {}
        self._channels: dict[str, dict[str, Any]] = {}
        self._uploads: dict[str, list[str]] = {}
        for i in range(n_channels):
            self._make_channel(i)

    # ----------------------------------------------------------- world data
    def _make_channel(self, i: int) -> None:
        rng = random.Random(_seed(self.seed, "channel", i))
        cid = f"UCsim{i:03d}" + hashlib.md5(f"{self.seed}{i}".encode()).hexdigest()[:13]
        typical = int(rng.lognormvariate(9.0, 1.0)) + 500  # median views of a normal upload
        self._channels[cid] = {
            "kind": "youtube#channel",
            "id": cid,
            "snippet": {"title": f"[SIM] {CHANNEL_NAMES[i % len(CHANNEL_NAMES)]} {i}"},
            "statistics": {
                "subscriberCount": str(typical * rng.randint(8, 40)),
                "viewCount": str(typical * rng.randint(150, 900)),
                "videoCount": str(rng.randint(40, 600)),
                "hiddenSubscriberCount": False,
            },
            "contentDetails": {"relatedPlaylists": {"uploads": "UU" + cid[2:]}},
            "_typical": typical,
        }
        uploads = []
        for j in range(20):
            vid = f"simU{i:03d}{j:03d}"
            published = self.now - timedelta(days=2 + j * 3, hours=rng.randint(0, 23))
            views = int(typical * rng.uniform(0.5, 1.6))
            self._videos[vid] = self._video_item(vid, cid, f"[SIM] Video thường #{j} của kênh {i}", published,
                                                 views, rng, ["vlog"], rng.choice(DURATION_CHOICES))
            uploads.append(vid)
        self._uploads["UU" + cid[2:]] = uploads

    def _video_item(self, vid, cid, title, published, views, rng, tags, duration) -> dict[str, Any]:
        return {
            "kind": "youtube#video",
            "id": vid,
            "snippet": {
                "publishedAt": _ts(published),
                "channelId": cid,
                "title": title,
                "channelTitle": self._channels[cid]["snippet"]["title"],
                "tags": tags,
            },
            "statistics": {
                "viewCount": str(views),
                "likeCount": str(int(views * rng.uniform(0.01, 0.06))),
                "commentCount": str(int(views * rng.uniform(0.001, 0.008))),
            },
            "contentDetails": {"duration": _iso_duration(duration)},
        }

    def _query_videos(self, query: str) -> list[str]:
        ids = []
        channel_ids = list(self._channels)
        for k in range(self.videos_per_query):
            vid = "simQ" + hashlib.sha256(f"{self.seed}|{query}|{k}".encode()).hexdigest()[:7]
            if vid not in self._videos:
                rng = random.Random(_seed(self.seed, query, k))
                cid = rng.choice(channel_ids)
                typical = self._channels[cid]["_typical"]
                mult = rng.choice([0.6, 0.8, 1.0, 1.2, 1.5, 2.0, 3.0]) * (rng.choice([6, 9, 14]) if rng.random() < 0.15 else 1)
                published = self.now - timedelta(days=rng.uniform(0.2, 29.5))
                title = rng.choice(TITLE_TEMPLATES).format(n=rng.randint(3, 10), kw=query, year=self.now.year)
                tags = [query, *rng.sample(EXTRA_TAGS, 3)]
                self._videos[vid] = self._video_item(
                    vid, cid, title, published, int(typical * mult), rng, tags, rng.choice(DURATION_CHOICES)
                )
            ids.append(vid)
        return ids

    # ---------------------------------------------------------------- transport
    def __call__(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((endpoint, dict(params)))
        key = params.get("key")
        if not key:
            raise ApiError(403, "forbidden", "missing key")
        if key in self.bad_keys:
            raise InvalidKeyError(400, "keyInvalid", "API key not valid")
        if key in self.exhausted_keys:
            raise QuotaExceededError(403, "quotaExceeded", "quota exceeded")
        handler = {
            "search": self._search,
            "videos": self._list_videos,
            "channels": self._list_channels,
            "playlistItems": self._playlist,
        }.get(endpoint)
        if handler is None:
            raise ApiError(404, "notFound", endpoint)
        return handler(params)

    def _search(self, p: dict[str, Any]) -> dict[str, Any]:
        after = parse_time(p["publishedAfter"])
        ids = [v for v in self._query_videos(p["q"]) if parse_time(self._videos[v]["snippet"]["publishedAt"]) >= after]
        if p.get("order") == "date":
            ids.sort(key=lambda v: self._videos[v]["snippet"]["publishedAt"], reverse=True)
        else:
            ids.sort(key=lambda v: int(self._videos[v]["statistics"]["viewCount"]), reverse=True)
        ids = ids[: int(p.get("maxResults", 5))]
        return {"kind": "youtube#searchListResponse",
                "items": [{"id": {"kind": "youtube#video", "videoId": v}, "snippet": {"title": self._videos[v]["snippet"]["title"]}} for v in ids]}

    def _list_videos(self, p: dict[str, Any]) -> dict[str, Any]:
        ids = p["id"].split(",")
        assert len(ids) <= 50, "videos.list accepts at most 50 ids"
        return {"items": [self._videos[v] for v in ids if v in self._videos]}

    def _list_channels(self, p: dict[str, Any]) -> dict[str, Any]:
        ids = p["id"].split(",")
        assert len(ids) <= 50, "channels.list accepts at most 50 ids"
        items = []
        for c in ids:
            if c in self._channels:
                items.append({k: v for k, v in self._channels[c].items() if not k.startswith("_")})
        return {"items": items}

    def _playlist(self, p: dict[str, Any]) -> dict[str, Any]:
        playlist = self._uploads.get(p["playlistId"])
        if playlist is None:
            raise ApiError(404, "playlistNotFound", p["playlistId"])
        n = int(p.get("maxResults", 5))
        return {"items": [{"contentDetails": {"videoId": v}} for v in playlist[:n]]}


HOOK_LINES = [
    "Bạn có biết vì sao {kw} lại khiến nhiều người thất bại không?",
    "Trong video này mình sẽ chỉ cho bạn 3 bước {kw} đơn giản nhất.",
]
BODY_LINES = [
    "Thứ nhất, chuẩn bị đầy đủ trước khi {kw}.",
    "Thứ hai, đừng bỏ qua bước kiểm tra, đây là lỗi phổ biến khi {kw}.",
    "Thứ ba, giữ nhịp đều và kiên nhẫn, {kw} cần thời gian.",
    "Mẹo nhỏ: ghi chép lại kết quả mỗi lần {kw} để so sánh.",
    "Nhiều bạn hỏi mình {kw} có tốn kém không? Câu trả lời là không.",
    "Cuối cùng, hãy thử ngay hôm nay và chia sẻ kết quả nhé.",
]
CTA_LINE = "Nếu thấy hữu ích thì đăng ký kênh và bấm like để ủng hộ mình nhé."


class FakeTranscriptFetcher:
    """Returns a short SIMULATED transcript; ``missing`` ids return ``None``."""

    def __init__(self, keyword_hint: str = "làm theo", missing: Sequence[str] = ()):
        self.keyword_hint = keyword_hint
        self.missing = set(missing)
        self.calls: list[str] = []

    def __call__(self, video_id: str, languages: Sequence[str]) -> list[Segment] | None:
        self.calls.append(video_id)
        if video_id in self.missing:
            return None
        rng = random.Random(_seed("tr", video_id))
        kw = self.keyword_hint
        lines = [h.format(kw=kw) for h in HOOK_LINES] + [b.format(kw=kw) for b in BODY_LINES]
        lines.insert(rng.randint(3, len(lines)), CTA_LINE)
        segments, t = [], 0.0
        for line in lines:
            dur = 6.0 + rng.random() * 8
            segments.append(Segment(line, round(t, 2), round(dur, 2)))
            t += dur
        return segments
