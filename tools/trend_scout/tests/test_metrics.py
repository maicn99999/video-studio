from datetime import datetime, timedelta, timezone

import pytest

from trend_scout.metrics import (
    VideoRecord,
    engagement_rate,
    hot_sort_key,
    median_or_none,
    outlier_score,
    parse_duration,
    parse_time,
    views_per_hour,
)


@pytest.mark.parametrize(
    "value,expected",
    [("PT1H2M3S", 3723), ("PT45S", 45), ("PT10M", 600), ("P1DT1H", 90000), ("P0D", 0), ("", 0), (None, 0), ("garbage", 0)],
)
def test_parse_duration(value, expected):
    assert parse_duration(value) == expected


def test_parse_time_is_utc():
    dt = parse_time("2026-12-01T10:00:00Z")
    assert dt.tzinfo is not None and dt.utcoffset() == timedelta(0)


def test_views_per_hour_uses_minimum_one_hour():
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert views_per_hour(1000, now - timedelta(hours=10), now) == 100
    assert views_per_hour(1000, now - timedelta(minutes=5), now) == 1000  # floored at 1 hour


def test_engagement_and_outlier():
    assert engagement_rate(1000, 40, 10) == pytest.approx(0.05)
    assert engagement_rate(1000, None, 10) == pytest.approx(0.01)  # hidden likes count as 0
    assert engagement_rate(0, 5, 5) is None
    assert outlier_score(5000, 1000) == 5
    assert outlier_score(5000, None) is None
    assert outlier_score(5000, 0) is None
    assert median_or_none([3, 1, 2]) == 2
    assert median_or_none([]) is None


def _item(views="1000", likes="50", comments="5", hidden=False):
    stats = {"viewCount": views, "commentCount": comments}
    if likes is not None:
        stats["likeCount"] = likes
    return {
        "id": "vid1",
        "snippet": {"publishedAt": "2026-12-06T02:00:00Z", "channelId": "UC1", "channelTitle": "C", "title": "T", "tags": ["a"]},
        "statistics": stats,
        "contentDetails": {"duration": "PT8M"},
    }


def test_video_record_from_api_and_channel():
    now = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)
    rec = VideoRecord.from_api(_item(likes=None), now)
    assert rec.views == 1000 and rec.likes is None and rec.duration_s == 480
    assert rec.views_per_hour == pytest.approx(1000 / 24)
    assert rec.engagement == pytest.approx(0.005)
    assert rec.url.endswith("v=vid1")

    rec.apply_channel({"statistics": {"subscriberCount": "100", "viewCount": "9999", "hiddenSubscriberCount": True}}, 250.0)
    assert rec.channel_subscribers is None  # hidden
    assert rec.channel_total_views == 9999
    assert rec.outlier == 4


def test_hot_sort_key_prefers_outlier_then_vph():
    now = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)
    a, b, c = (VideoRecord.from_api(_item(), now) for _ in range(3))
    a.outlier, a.views_per_hour = 3.0, 10
    b.outlier, b.views_per_hour = 3.0, 50
    c.outlier, c.views_per_hour = None, 999
    assert sorted([a, b, c], key=hot_sort_key, reverse=True) == [b, a, c]
