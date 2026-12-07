"""End-to-end scouting for one channel: search -> stats -> baselines -> analysis."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime

from .analysis import Insights, build_insights
from .config import ChannelConfig
from .llm import LLMSummarizer
from .metrics import VideoRecord, hot_sort_key, median_or_none
from .quota import CostEstimate, estimate_channel_cost
from .transcripts import TranscriptService, analyze_transcript
from .youtube import YouTubeClient, day_start_utc

log = logging.getLogger(__name__)


@dataclass
class ChannelResult:
    channel: ChannelConfig
    generated_at: datetime
    candidates: list[VideoRecord]
    top: list[VideoRecord]
    insights: Insights
    searches: int
    units_spent: int
    cache_hits: int
    simulated: bool = False
    warnings: list[str] = field(default_factory=list)


def search_plan(channel: ChannelConfig, now: datetime):
    """Yield ``(keyword, window_days, order, params)`` for every search.list call."""
    for kw in channel.keywords:
        for window in channel.windows_days:
            for order in channel.orders:
                params = YouTubeClient.search_params(
                    kw, day_start_utc(now, window), order, channel.region, channel.language, channel.max_results
                )
                yield kw, window, order, params


def estimate(channel: ChannelConfig, client: YouTubeClient, now: datetime) -> CostEstimate:
    cached = {
        (kw, window, order)
        for kw, window, order, params in search_plan(channel, now)
        if client.search_is_cached(params)
    }
    return estimate_channel_cost(channel, lambda kw, w, o: (kw, w, o) in cached)


def _channel_baselines(client: YouTubeClient, channel: ChannelConfig, channel_items: dict, ranked_channel_ids: list[str]) -> dict[str, float | None]:
    """Median views of the last ``outlier_sample`` uploads for each channel."""
    selected = ranked_channel_ids[: channel.max_baseline_channels]
    uploads: dict[str, list[str]] = {}
    for cid in selected:
        item = channel_items.get(cid) or {}
        playlist = ((item.get("contentDetails") or {}).get("relatedPlaylists") or {}).get("uploads")
        if playlist:
            uploads[cid] = client.recent_uploads(playlist, channel.outlier_sample)
    all_ids = [vid for ids in uploads.values() for vid in ids]
    stats = client.videos(all_ids)
    baselines: dict[str, float | None] = {}
    for cid, ids in uploads.items():
        views = [int(stats[v]["statistics"].get("viewCount", 0)) for v in ids if v in stats and "statistics" in stats[v]]
        baselines[cid] = median_or_none(views) if len(views) >= 3 else None
    return baselines


def scout_channel(channel: ChannelConfig, client: YouTubeClient, now: datetime,
                  transcripts: TranscriptService | None = None, llm: LLMSummarizer | None = None,
                  simulated: bool = False) -> ChannelResult:
    units_before, hits_before = client.stats.units_spent, client.stats.cache_hits
    warnings: list[str] = []

    matched: dict[str, set[str]] = {}
    searches = 0
    for kw, _window, _order, params in search_plan(channel, now):
        searches += 1
        for vid in client.search(params):
            matched.setdefault(vid, set()).add(kw)

    items = client.videos(matched)
    candidates: list[VideoRecord] = []
    for vid, kws in matched.items():
        item = items.get(vid)
        if not item or "statistics" not in item or "publishedAt" not in item.get("snippet", {}):
            continue  # deleted/private between search and videos.list
        rec = VideoRecord.from_api(item, now)
        rec.keywords = kws
        if rec.views >= channel.min_views:
            candidates.append(rec)

    channel_items = client.channels({v.channel_id for v in candidates})
    best_vph: dict[str, float] = {}
    for v in candidates:
        best_vph[v.channel_id] = max(best_vph.get(v.channel_id, 0.0), v.views_per_hour)
    ranked_channels = sorted(best_vph, key=lambda c: -best_vph[c])
    baselines = _channel_baselines(client, channel, channel_items, ranked_channels)
    if len(ranked_channels) > channel.max_baseline_channels:
        warnings.append(
            f"Chỉ tính outlier cho {channel.max_baseline_channels}/{len(ranked_channels)} kênh có views/giờ cao nhất (giới hạn quota)."
        )
    for v in candidates:
        v.apply_channel(channel_items.get(v.channel_id), baselines.get(v.channel_id))

    candidates.sort(key=hot_sort_key, reverse=True)
    top = candidates[: channel.top_n]

    if transcripts and channel.transcript_top_n:
        for v in top[: channel.transcript_top_n]:
            segments = transcripts.get(v.video_id, channel.transcript_languages)
            if not segments:
                continue
            v.transcript = analyze_transcript(segments)
            if llm:
                v.llm_summary = llm.summarize_video(v.title, " ".join(s.text for s in segments), channel.language)

    insights = build_insights(top, candidates, channel.keywords, channel.tz)
    if llm and top:
        insights.llm_topics = llm.suggest_topics(
            channel.niche, [v.title for v in top], [p for p, _, _ in insights.phrases], channel.language
        )
    if not candidates:
        warnings.append("Không tìm thấy video nào cho các keyword đã cấu hình.")

    return ChannelResult(
        channel=channel,
        generated_at=now,
        candidates=candidates,
        top=top,
        insights=insights,
        searches=searches,
        units_spent=client.stats.units_spent - units_before,
        cache_hits=client.stats.cache_hits - hits_before,
        simulated=simulated,
        warnings=warnings,
    )
