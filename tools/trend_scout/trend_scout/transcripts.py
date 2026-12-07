"""Public caption fetching (``youtube-transcript-api``) and transcript analysis."""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Sequence

from .cache import JsonCache
from .text import normalize, repeated_terms

log = logging.getLogger(__name__)

HOOK_SECONDS = 30.0

CTA_PATTERNS = [
    r"đăng ký", r"đăng kí", r"bấm like", r"nhấn like", r"bấm chuông", r"chia sẻ video",
    r"subscribe", r"hit the bell", r"like (and|&) share", r"link (ở|dưới) mô tả", r"link in (the )?description",
]
LIST_PATTERNS = [
    r"\bthứ (nhất|hai|ba|tư|năm|sáu|bảy|tám|chín|mười)\b", r"\bbước (\d+|một|hai|ba|bốn|năm)\b",
    r"\bsố (\d+|một|hai|ba)\b", r"\bđầu tiên\b", r"\bcuối cùng\b", r"\btiếp theo\b",
    r"\b(first|second|third|next|finally|step \d+|number \d+)\b",
]
PROMISE_PATTERNS = [r"trong video này", r"hôm nay (mình|tôi|chúng ta)", r"in this video", r"today (i|we)"]


@dataclass
class Segment:
    text: str
    start: float
    duration: float = 0.0


TranscriptFetcher = Callable[[str, Sequence[str]], "list[Segment] | None"]


def _count(patterns: list[str], text: str) -> int:
    return sum(len(re.findall(p, text)) for p in patterns)


def _first_match_time(patterns: list[str], segments: list[Segment]) -> float | None:
    for seg in segments:
        low = normalize(seg.text)
        if any(re.search(p, low) for p in patterns):
            return seg.start
    return None


@dataclass
class TranscriptInsights:
    hook_text: str
    hook_word_count: int
    hook_has_question: bool
    hook_has_number: bool
    hook_has_promise: bool
    total_words: int
    duration_s: float
    words_per_minute: float
    list_markers: int
    questions: int
    first_cta_s: float | None
    sections: list[dict[str, Any]] = field(default_factory=list)
    repeated_keywords: list[tuple[str, int]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def structure_label(self) -> str:
        parts = []
        if self.hook_has_question:
            parts.append("mở bằng câu hỏi")
        if self.hook_has_promise:
            parts.append("hứa hẹn nội dung ngay đầu")
        if self.list_markers >= 3:
            parts.append(f"dạng liệt kê/bước ({self.list_markers} mốc)")
        if self.first_cta_s is not None and self.duration_s:
            pos = self.first_cta_s / self.duration_s
            where = "đầu" if pos < 0.25 else ("giữa" if pos < 0.75 else "cuối")
            parts.append(f"CTA ở {where} video")
        return ", ".join(parts) or "tự sự/không rõ cấu trúc"


def analyze_transcript(segments: list[Segment], hook_seconds: float = HOOK_SECONDS, n_sections: int = 4) -> TranscriptInsights:
    """Extract the 30-second hook, a rough structure and repeated keywords."""
    segments = sorted(segments, key=lambda s: s.start)
    full_text = " ".join(s.text for s in segments)
    hook_text = " ".join(s.text for s in segments if s.start < hook_seconds).strip()
    duration = max((s.start + s.duration for s in segments), default=0.0)
    words = full_text.split()
    low_full = normalize(full_text)
    low_hook = normalize(hook_text)

    sections: list[dict[str, Any]] = []
    if duration > 0 and segments:
        size = duration / n_sections
        for i in range(n_sections):
            lo, hi = i * size, (i + 1) * size
            texts = [s.text for s in segments if lo <= s.start < hi or (i == n_sections - 1 and s.start >= hi)]
            chunk = " ".join(texts)
            terms = repeated_terms(texts, top=3, min_count=1)
            sections.append({
                "start_s": round(lo),
                "end_s": round(hi),
                "words": len(chunk.split()),
                "top_terms": [t for t, _ in terms],
            })

    return TranscriptInsights(
        hook_text=hook_text,
        hook_word_count=len(hook_text.split()),
        hook_has_question="?" in hook_text or bool(re.search(r"\b(có biết|tại sao|vì sao|làm sao|bao nhiêu|why|how|what)\b", low_hook)),
        hook_has_number=bool(re.search(r"\d", hook_text)),
        hook_has_promise=_count(PROMISE_PATTERNS, low_hook) > 0,
        total_words=len(words),
        duration_s=duration,
        words_per_minute=(len(words) / (duration / 60)) if duration > 0 else 0.0,
        list_markers=_count(LIST_PATTERNS, low_full),
        questions=full_text.count("?"),
        first_cta_s=_first_match_time(CTA_PATTERNS, segments),
        sections=sections,
        repeated_keywords=repeated_terms([s.text for s in segments], top=10, min_count=2),
    )


def youtube_transcript_fetcher(video_id: str, languages: Sequence[str]) -> list[Segment] | None:
    """Fetch public captions with ``youtube-transcript-api`` (v1.x and legacy APIs).

    Returns ``None`` when captions are unavailable or the library is missing.
    """
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        log.warning("youtube-transcript-api not installed; skipping transcripts")
        return None
    try:
        if hasattr(YouTubeTranscriptApi, "get_transcript"):  # < 1.0
            raw = YouTubeTranscriptApi.get_transcript(video_id, languages=list(languages))
            return [Segment(r["text"], float(r["start"]), float(r.get("duration", 0))) for r in raw]
        fetched = YouTubeTranscriptApi().fetch(video_id, languages=list(languages))
        return [Segment(s.text, float(s.start), float(s.duration)) for s in fetched]
    except Exception as exc:  # captions disabled, not found, network…
        log.info("no transcript for %s: %s", video_id, exc.__class__.__name__)
        return None


class TranscriptService:
    """Caches transcripts so repeated daily runs do not refetch them."""

    def __init__(self, fetcher: TranscriptFetcher, cache: JsonCache, ttl_hours: float = 24 * 7):
        self.fetcher = fetcher
        self.cache = cache
        self.ttl_seconds = ttl_hours * 3600

    def get(self, video_id: str, languages: Sequence[str]) -> list[Segment] | None:
        key = {"video_id": video_id, "languages": list(languages)}
        cached = self.cache.get("transcript", key, self.ttl_seconds)
        if cached is not None:
            return [Segment(**s) for s in cached] if cached else None
        segments = self.fetcher(video_id, languages)
        self.cache.set("transcript", key, [asdict(s) for s in segments] if segments else [])
        return segments
