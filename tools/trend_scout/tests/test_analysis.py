from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from trend_scout.analysis import (
    analyze_durations,
    analyze_publish_times,
    analyze_tags,
    analyze_titles,
    build_insights,
    duration_bucket,
    keyword_phrases,
    title_features,
    title_template,
)
from trend_scout.metrics import VideoRecord
from trend_scout.text import drop_subsumed, runs

NOW = datetime(2026, 12, 7, 2, 0, tzinfo=timezone.utc)


def rec(vid, title, *, views=1000, vph=10.0, outlier=1.0, duration=300, tags=(), kw=("nấu ăn",), published=None):
    return VideoRecord(
        video_id=vid, title=title, channel_id="UC", channel_title="C",
        published_at=published or NOW - timedelta(days=1), views=views, likes=10, comments=1,
        duration_s=duration, tags=list(tags), keywords=set(kw), views_per_hour=vph, outlier=outlier,
    )


def test_runs_break_on_stopwords_and_punctuation():
    assert runs("Bạn có biết vì sao nấu ăn | tại nhà?") == [["biết"], ["nấu", "ăn"], ["tại", "nhà"]]


def test_drop_subsumed():
    items = [("nấu", 7), ("ăn", 7), ("nấu ăn", 7), ("bếp", 3)]
    assert drop_subsumed(items) == [("nấu ăn", 7), ("bếp", 3)]


def test_title_features_and_template():
    f = title_features("Top 5 cách nấu ăn nhanh 2026 | SIÊU dễ 😱?")
    assert f["has_number"] and f["has_year"] and f["has_separator"] and f["has_caps_word"]
    assert f["has_emoji"] and f["is_question"] and f["how_to"] and not f["versus"]
    assert title_template("7 cách Nấu Ăn nhanh năm 2026", ["nấu ăn"]) == "N cách {keyword} nhanh năm {năm}"


def test_analyze_titles_templates():
    videos = [rec(str(i), f"{i} cách nấu ăn ai cũng làm được") for i in range(3, 6)] + [rec("x", "Vlog một ngày")]
    t = analyze_titles(videos, ["nấu ăn"])
    assert t.templates[0] == ("N cách {keyword} ai cũng làm được", 3)
    assert t.feature_share["has_number"] == 0.75


def test_keyword_phrases_count_seed_keyword_whole_and_skip_fragments():
    videos = [
        rec("a", "Bí quyết meal prep tiết kiệm tại nhà", outlier=5, tags=["tại nhà"]),
        rec("b", "meal prep tiết kiệm tại nhà cho sinh viên", outlier=3),
    ]
    phrases = {p: (n, w) for p, n, w in keyword_phrases(videos, ["meal prep tiết kiệm"])}
    assert phrases["meal prep tiết kiệm"] == (2, 8)
    assert phrases["tại nhà"] == (2, 8)
    assert "prep tiết" not in phrases and "quyết meal" not in phrases


def test_tags_ranked_by_frequency():
    videos = [rec("a", "t", tags=["Mẹo", "bếp"], outlier=4), rec("b", "t", tags=["mẹo"], outlier=2)]
    tags = analyze_tags(videos)
    assert tags[0].tag == "mẹo" and tags[0].videos == 2 and tags[0].avg_outlier == 3


def test_duration_buckets_and_best():
    assert duration_bucket(45) == "≤ 1 phút (Shorts)"
    assert duration_bucket(600) == "8–12 phút"
    videos = [rec(f"s{i}", "t", duration=40, vph=5) for i in range(3)] + [rec(f"l{i}", "t", duration=600, vph=50) for i in range(3)]
    stats, best = analyze_durations(videos)
    assert best.label == "8–12 phút" and best.videos == 3


def test_publish_times_use_channel_timezone():
    # 13:30 UTC = 20:30 in Ho Chi Minh City; Monday 2026-12-07
    published = datetime(2026, 12, 7, 13, 30, tzinfo=timezone.utc)
    videos = [rec(str(i), "t", published=published, vph=100) for i in range(3)]
    hours, best_hour, days, best_day = analyze_publish_times(videos, ZoneInfo("Asia/Ho_Chi_Minh"))
    assert best_hour.label == "18:00–21:00"
    assert best_day.label == "Thứ 2"


def test_build_insights_gives_five_distinct_topics():
    titles = ["5 cách nấu ăn tại nhà ai cũng làm được", "nấu ăn tại nhà cho sinh viên",
              "Bí quyết nấu ăn nhanh gọn", "nấu ăn nhanh gọn mỗi sáng", "Tại sao nấu ăn tại nhà rẻ hơn?"]
    videos = [rec(str(i), t, outlier=5 - i, tags=["nấu ăn", "tại nhà"]) for i, t in enumerate(titles)]
    ins = build_insights(videos, videos, ["nấu ăn"], ZoneInfo("Asia/Ho_Chi_Minh"))
    assert len(ins.topics) == 5
    assert len({t.title_idea for t in ins.topics}) == 5
    assert ins.topics[0].topic == "nấu ăn tại nhà"
    assert all(t.reference_url.startswith("https://www.youtube.com/watch?v=") for t in ins.topics)
