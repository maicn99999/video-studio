"""Aggregate insights: title patterns, tags/keywords, durations, posting times, topic ideas."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from statistics import median
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from .metrics import VideoRecord
from .text import drop_subsumed, normalize, phrase_counts, text_ngrams, tokenize

DURATION_BUCKETS: list[tuple[int, float, str]] = [
    (0, 61, "≤ 1 phút (Shorts)"),
    (61, 240, "1–4 phút"),
    (240, 480, "4–8 phút"),
    (480, 720, "8–12 phút"),
    (720, 1200, "12–20 phút"),
    (1200, float("inf"), "> 20 phút"),
]
WEEKDAYS_VI = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF☀-➿]")

TITLE_FEATURES: dict[str, str] = {
    "has_number": "Có con số (Top 5, 3 cách…)",
    "is_question": "Dạng câu hỏi",
    "has_brackets": "Có ngoặc [ ] / ( )",
    "has_separator": "Có dấu | hoặc :",
    "has_caps_word": "Có từ VIẾT HOA nhấn mạnh",
    "has_emoji": "Có emoji",
    "has_year": "Có năm (2025, 2026…)",
    "how_to": "Dạng hướng dẫn (cách/how to)",
    "versus": "So sánh (vs)",
    "first_person": "Kể trải nghiệm (tôi/mình đã thử…)",
    "exclaim": "Có dấu chấm than",
}


def title_features(title: str) -> dict[str, bool]:
    low = normalize(title)
    return {
        "has_number": bool(re.search(r"\d", title)),
        "is_question": "?" in title or bool(re.search(r"\b(tại sao|vì sao|có nên|là gì|bao nhiêu|why|what|how much)\b", low)),
        "has_brackets": bool(re.search(r"[\[\]()]", title)),
        "has_separator": bool(re.search(r"[|:]", title)),
        "has_caps_word": any(len(w) >= 3 and w.isupper() for w in re.findall(r"\w+", title)),
        "has_emoji": bool(_EMOJI_RE.search(title)),
        "has_year": bool(re.search(r"\b20\d{2}\b", title)),
        "how_to": bool(re.search(r"\b(cách|hướng dẫn|how to|bí quyết|mẹo)\b", low)),
        "versus": bool(re.search(r"\bvs\.?\b|\bso với\b", low)),
        "first_person": bool(re.search(r"\b(tôi|mình|i)\b (đã|thử|tried)", low)),
        "exclaim": "!" in title,
    }


def title_template(title: str, keywords: Sequence[str]) -> str:
    """Generalise a title: seed keywords -> ``{keyword}``, numbers -> ``N``."""
    out = normalize(title)
    for kw in sorted(keywords, key=len, reverse=True):
        out = out.replace(normalize(kw), "{keyword}")
    out = re.sub(r"\b20\d{2}\b", "{năm}", out)
    out = re.sub(r"\d+", "N", out)
    return re.sub(r"\s+", " ", out).strip()


@dataclass
class TitleInsights:
    feature_share: dict[str, float]
    avg_length: float
    avg_words: float
    templates: list[tuple[str, int]]
    openings: list[tuple[str, int]]
    top_phrases: list[tuple[str, int]]


def analyze_titles(videos: Sequence[VideoRecord], keywords: Sequence[str]) -> TitleInsights:
    n = len(videos) or 1
    feats = Counter()
    for v in videos:
        feats.update(k for k, on in title_features(v.title).items() if on)
    templates = Counter(title_template(v.title, keywords) for v in videos)
    openings = Counter(" ".join(title_template(v.title, keywords).split()[:3]) for v in videos)
    phrases = phrase_counts((_split_on_keywords(v.title, keywords)[0] for v in videos), sizes=(2, 3, 4))
    return TitleInsights(
        feature_share={k: feats.get(k, 0) / n for k in TITLE_FEATURES},
        avg_length=sum(len(v.title) for v in videos) / n,
        avg_words=sum(len(v.title.split()) for v in videos) / n,
        templates=[t for t in templates.most_common(8) if t[1] >= 2],
        openings=[o for o in openings.most_common(8) if o[1] >= 2],
        top_phrases=drop_subsumed([p for p in phrases.most_common(20) if p[1] >= 2])[:12],
    )


@dataclass
class TagStat:
    tag: str
    videos: int
    avg_outlier: float | None
    total_views: int


def analyze_tags(videos: Sequence[VideoRecord], top: int = 15) -> list[TagStat]:
    by_tag: dict[str, list[VideoRecord]] = defaultdict(list)
    for v in videos:
        for tag in {normalize(t).strip() for t in v.tags if t.strip()}:
            by_tag[tag].append(v)
    stats = []
    for tag, vids in by_tag.items():
        outliers = [v.outlier for v in vids if v.outlier is not None]
        stats.append(TagStat(
            tag=tag,
            videos=len(vids),
            avg_outlier=(sum(outliers) / len(outliers)) if outliers else None,
            total_views=sum(v.views for v in vids),
        ))
    stats.sort(key=lambda s: (-s.videos, -(s.avg_outlier or 0), -s.total_views, s.tag))
    return stats[:top]


def _split_on_keywords(text: str, keywords: Sequence[str]) -> tuple[str, set[str]]:
    """Replace seed keywords with a phrase break; return the text and keywords found."""
    out = normalize(text)
    found: set[str] = set()
    for kw in sorted((normalize(k) for k in keywords), key=len, reverse=True):
        if kw and kw in out:
            found.add(kw)
            out = out.replace(kw, " | ")
    return out, found


def keyword_phrases(videos: Sequence[VideoRecord], keywords: Sequence[str] = (), top: int = 15) -> list[tuple[str, int, float]]:
    """Phrases from titles + tags weighted by outlier score: (phrase, videos, weight).

    Seed keywords count as whole phrases and break n-grams, so fragments such as
    "prep tiết" or "bí quyết meal" are not reported.
    """
    counts: Counter[str] = Counter()
    weights: Counter[str] = Counter()
    for v in videos:
        seen: set[str] = set()
        for text in [v.title, *v.tags]:
            rest, found = _split_on_keywords(text, keywords)
            seen |= found
            for n in (2, 3, 4):
                seen.update(text_ngrams(rest, n))
        # single words only when a creator used them as a whole one-word tag (e.g. "review")
        seen.update(normalize(t).strip() for t in v.tags if len(t.split()) == 1 and tokenize(t))
        for phrase in seen:
            counts[phrase] += 1
            weights[phrase] += v.outlier if v.outlier is not None else 1.0
    items = [(p, counts[p], round(weights[p], 2)) for p in counts if counts[p] >= 2]
    items.sort(key=lambda x: (-x[2], -x[1], x[0]))
    return drop_subsumed(items)[:top]


@dataclass
class BucketStat:
    label: str
    videos: int
    median_vph: float | None
    median_outlier: float | None


def _bucket_stats(groups: dict[str, list[VideoRecord]], order: list[str]) -> list[BucketStat]:
    out = []
    for label in order:
        vids = groups.get(label, [])
        outl = [v.outlier for v in vids if v.outlier is not None]
        out.append(BucketStat(
            label=label,
            videos=len(vids),
            median_vph=median([v.views_per_hour for v in vids]) if vids else None,
            median_outlier=median(outl) if outl else None,
        ))
    return out


def _best(stats: list[BucketStat], min_videos: int) -> BucketStat | None:
    eligible = [s for s in stats if s.videos >= min_videos and s.median_vph is not None]
    if not eligible:
        eligible = [s for s in stats if s.videos > 0 and s.median_vph is not None]
    return max(eligible, key=lambda s: (s.median_vph, s.videos), default=None)


def duration_bucket(seconds: int) -> str:
    for lo, hi, label in DURATION_BUCKETS:
        if lo <= seconds < hi:
            return label
    return DURATION_BUCKETS[-1][2]


def analyze_durations(videos: Sequence[VideoRecord], min_videos: int = 3) -> tuple[list[BucketStat], BucketStat | None]:
    groups: dict[str, list[VideoRecord]] = defaultdict(list)
    for v in videos:
        groups[duration_bucket(v.duration_s)].append(v)
    stats = _bucket_stats(groups, [b[2] for b in DURATION_BUCKETS])
    return stats, _best(stats, min_videos)


def analyze_publish_times(videos: Sequence[VideoRecord], tz: ZoneInfo, min_videos: int = 3):
    """Group by 3-hour window and weekday in the channel's timezone."""
    hours: dict[str, list[VideoRecord]] = defaultdict(list)
    days: dict[str, list[VideoRecord]] = defaultdict(list)
    for v in videos:
        local = v.published_at.astimezone(tz)
        start = (local.hour // 3) * 3
        hours[f"{start:02d}:00–{start + 3:02d}:00"].append(v)
        days[WEEKDAYS_VI[local.weekday()]].append(v)
    hour_order = [f"{h:02d}:00–{h + 3:02d}:00" for h in range(0, 24, 3)]
    hour_stats = _bucket_stats(hours, hour_order)
    day_stats = _bucket_stats(days, WEEKDAYS_VI)
    return hour_stats, _best(hour_stats, min_videos), day_stats, _best(day_stats, min_videos)


@dataclass
class TopicIdea:
    topic: str
    title_idea: str
    rationale: str
    reference_title: str
    reference_url: str
    angle: str


@dataclass
class Insights:
    titles: TitleInsights
    tags: list[TagStat]
    phrases: list[tuple[str, int, float]]
    duration_stats: list[BucketStat]
    best_duration: BucketStat | None
    hour_stats: list[BucketStat]
    best_hour: BucketStat | None
    day_stats: list[BucketStat]
    best_day: BucketStat | None
    topics: list[TopicIdea] = field(default_factory=list)
    llm_topics: list[str] = field(default_factory=list)


GENERIC_TEMPLATES = [
    "N cách {keyword} ai cũng làm được",
    "{keyword} cho người mới bắt đầu | hướng dẫn chi tiết {năm}",
    "tôi đã thử {keyword} trong N ngày",
    "tại sao {keyword} lại hiệu quả đến vậy?",
    "sai lầm khi {keyword} mà ai cũng mắc",
]


# Title-structure words: strong in titles but not a topic on their own.
GENERIC_PHRASES = {
    "bí quyết", "hướng dẫn", "hướng dẫn chi tiết", "chi tiết", "cách", "mẹo", "mẹo hay", "review", "top",
    "thử thách", "người mới", "cho người mới", "người mới bắt đầu", "bắt đầu", "đánh giá", "kết quả",
    "how to", "tips", "tutorial", "shorts", "vlog", "mới bắt đầu",
}
GENERIC_LEADS = ("cách ", "top ", "vs ", "so với ", "tại sao ", "vì sao ")


def _fill_template(template: str, topic: str, year: int) -> str:
    out = template.replace("{keyword}", topic).replace("{năm}", str(year))
    out = re.sub(r"\bN(?=\w)", "5", out)  # e.g. "Nk" -> "5k" (prices)
    out = re.sub(r"\bN\b", "5", out)
    return out[:1].upper() + out[1:]


def _angle(titles: TitleInsights, best_duration: BucketStat | None) -> str:
    ranked = sorted(titles.feature_share.items(), key=lambda kv: -kv[1])
    top = [TITLE_FEATURES[k].split(" (")[0].lower() for k, share in ranked[:2] if share >= 0.3]
    angle = "tiêu đề: " + (" + ".join(top) if top else "ngắn, nêu lợi ích rõ")
    if best_duration:
        angle += f"; độ dài nên thử: {best_duration.label}"
    return angle


def suggest_topics(videos: Sequence[VideoRecord], phrases: list[tuple[str, int, float]], titles: TitleInsights,
                   keywords: Sequence[str], best_duration: BucketStat | None, year: int, count: int = 5) -> list[TopicIdea]:
    """Rule-based topic ideas.

    Combines a seed keyword with a "modifier" phrase that is strong in outlier
    videos (e.g. ``tại nhà``), and fills a title template that is already
    working in the niche. Falls back to seed keyword + unused templates.
    """
    min_support = max(3, round(0.15 * len(videos)))
    templates = [t for t, _ in titles.templates if "{keyword}" in t]
    templates += [t for t in GENERIC_TEMPLATES if t not in templates]
    angle = _angle(titles, best_duration)
    kw_tokens = {kw: set(tokenize(kw)) for kw in keywords}
    seed_tokens = set().union(*kw_tokens.values()) if kw_tokens else set()
    chosen: list[TopicIdea] = []
    used_tokens: set[str] = set()
    used_titles: set[str] = set()

    used_refs: set[str] = set()
    used_templates: set[str] = set()

    def add(topic: str, rationale: str, refs: list[VideoRecord]) -> None:
        topic_tokens = set(tokenize(topic))
        rotated = templates[len(chosen):] + templates[: len(chosen)]
        # avoid templates that repeat words of the topic ("nhanh gọn nhanh gọn")
        fitting = [t for t in rotated if not (set(tokenize(t.replace("{keyword}", " "))) & topic_tokens)] or rotated
        fitting.sort(key=lambda t: t in used_templates)  # stable: unused templates first
        template = next((t for t in fitting if _fill_template(t, topic, year) not in used_titles), fitting[0])
        title = _fill_template(template, topic, year)
        used_titles.add(title)
        used_templates.add(template)
        ranked_refs = sorted(refs, key=lambda v: (v.video_id in used_refs, -(v.outlier or 0), -v.views_per_hour))
        ref = ranked_refs[0]
        used_refs.add(ref.video_id)
        chosen.append(TopicIdea(topic, title, rationale, ref.title, ref.url, angle))

    for phrase, n_videos, weight in phrases:
        if len(chosen) >= count:
            break
        tokens = set(phrase.split())
        if phrase in GENERIC_PHRASES or phrase.startswith(GENERIC_LEADS) or n_videos < min_support:
            continue
        if tokens <= seed_tokens or len(tokens & used_tokens) * 2 > len(tokens):
            continue  # just the seed keyword, or mostly overlaps an earlier idea
        refs = [v for v in videos if _phrase_in(phrase, v)]
        if not refs:
            continue
        assoc = Counter(kw for v in refs for kw in v.keywords if not (kw_tokens.get(kw, set()) & tokens))
        if not assoc:
            continue
        kw = assoc.most_common(1)[0][0]
        add(f"{kw} {phrase}", f"cụm “{phrase}” có trong {n_videos} video hot (tổng outlier {weight:.1f})", refs)
        used_tokens |= tokens

    ranked = sorted(videos, key=lambda v: (-(v.outlier or 0), -v.views_per_hour))
    i = 0
    while len(chosen) < count and ranked and i < count * 4:
        kw = keywords[i % len(keywords)]
        refs = [v for v in ranked if kw in v.keywords] or ranked
        add(kw, "keyword gốc + khuôn tiêu đề đang hiệu quả trong ngách", refs)
        i += 1
    return chosen[:count]


def _phrase_in(phrase: str, v: VideoRecord) -> bool:
    texts = [v.title, *v.tags]
    return any(f" {phrase} " in f" {' '.join(tokenize(t))} " for t in texts)


def build_insights(top: Sequence[VideoRecord], all_videos: Sequence[VideoRecord], keywords: Sequence[str], tz: ZoneInfo) -> Insights:
    titles = analyze_titles(top, keywords)
    phrases = keyword_phrases(top, keywords)
    duration_stats, best_duration = analyze_durations(all_videos)
    hour_stats, best_hour, day_stats, best_day = analyze_publish_times(all_videos, tz)
    insights = Insights(
        titles=titles,
        tags=analyze_tags(top),
        phrases=phrases,
        duration_stats=duration_stats,
        best_duration=best_duration,
        hour_stats=hour_stats,
        best_hour=best_hour,
        day_stats=day_stats,
        best_day=best_day,
    )
    year = max((v.published_at.year for v in all_videos), default=2026)
    insights.topics = suggest_topics(top, phrases, titles, keywords, best_duration, year)
    return insights

