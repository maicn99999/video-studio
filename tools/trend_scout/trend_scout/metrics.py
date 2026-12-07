"""Per-video metrics: views/hour, outlier score, engagement rate."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?$"
)
MIN_HOURS = 1.0  # avoid huge views/hour for videos published minutes ago


def parse_duration(value: str | None) -> int:
    """Parse an ISO-8601 duration such as ``PT1H2M3S`` into seconds (0 if unknown)."""
    if not value:
        return 0
    m = _DURATION_RE.match(value)
    if not m:
        return 0
    parts = {k: float(v) if v else 0.0 for k, v in m.groupdict().items()}
    return int(parts["days"] * 86400 + parts["hours"] * 3600 + parts["minutes"] * 60 + parts["seconds"])


def parse_time(value: str) -> datetime:
    """Parse an RFC 3339 timestamp from the API into an aware UTC datetime."""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def hours_since(published: datetime, now: datetime) -> float:
    return max((now - published).total_seconds() / 3600, MIN_HOURS)


def views_per_hour(views: int, published: datetime, now: datetime) -> float:
    return views / hours_since(published, now)


def engagement_rate(views: int, likes: int | None, comments: int | None) -> float | None:
    """(likes + comments) / views; hidden counts are treated as 0."""
    if views <= 0:
        return None
    return ((likes or 0) + (comments or 0)) / views


def median_or_none(values: Iterable[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return float(statistics.median(vals)) if vals else None


def outlier_score(views: int, baseline_median: float | None) -> float | None:
    """Video views divided by the median views of the channel's recent uploads."""
    if not baseline_median:
        return None
    return views / baseline_median


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass
class VideoRecord:
    video_id: str
    title: str
    channel_id: str
    channel_title: str
    published_at: datetime
    views: int
    likes: int | None
    comments: int | None
    duration_s: int
    tags: list[str] = field(default_factory=list)
    keywords: set[str] = field(default_factory=set)
    channel_subscribers: int | None = None
    channel_total_views: int | None = None
    channel_median_views: float | None = None
    views_per_hour: float = 0.0
    outlier: float | None = None
    engagement: float | None = None
    transcript: Any = None  # transcripts.TranscriptInsights
    llm_summary: str | None = None

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"

    @classmethod
    def from_api(cls, item: dict[str, Any], now: datetime) -> "VideoRecord":
        snippet = item.get("snippet", {})
        stats = item.get("statistics", {})
        details = item.get("contentDetails", {})
        published = parse_time(snippet["publishedAt"])
        views = _int(stats.get("viewCount")) or 0
        likes = _int(stats.get("likeCount"))
        comments = _int(stats.get("commentCount"))
        return cls(
            video_id=item["id"],
            title=snippet.get("title", ""),
            channel_id=snippet.get("channelId", ""),
            channel_title=snippet.get("channelTitle", ""),
            published_at=published,
            views=views,
            likes=likes,
            comments=comments,
            duration_s=parse_duration(details.get("duration")),
            tags=list(snippet.get("tags") or []),
            views_per_hour=views_per_hour(views, published, now),
            engagement=engagement_rate(views, likes, comments),
        )

    def apply_channel(self, channel_item: dict[str, Any] | None, baseline_median: float | None) -> None:
        if channel_item:
            stats = channel_item.get("statistics", {})
            if not stats.get("hiddenSubscriberCount"):
                self.channel_subscribers = _int(stats.get("subscriberCount"))
            self.channel_total_views = _int(stats.get("viewCount"))
        self.channel_median_views = baseline_median
        self.outlier = outlier_score(self.views, baseline_median)


def hot_sort_key(v: VideoRecord) -> tuple[float, float]:
    """Rank by outlier score first (unknown = 0), then by views/hour."""
    return (v.outlier if v.outlier is not None else 0.0, v.views_per_hour)
