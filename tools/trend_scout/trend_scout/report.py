"""Render ``reports/<channel>/<YYYY-MM-DD>.md`` and the matching ``.csv``."""

from __future__ import annotations

import csv
from pathlib import Path

from .analysis import TITLE_FEATURES, BucketStat
from .metrics import VideoRecord
from .pipeline import ChannelResult

CSV_FIELDS = [
    "rank", "video_id", "url", "title", "channel_title", "channel_id", "published_at",
    "duration_s", "views", "likes", "comments", "views_per_hour", "outlier_score",
    "engagement_rate", "channel_subscribers", "channel_total_views", "channel_median_views",
    "matched_keywords", "tags", "simulated_data",
]
SIMULATED_BANNER = (
    "> ⚠️ **DỮ LIỆU GIẢ LẬP** — báo cáo này được tạo từ API YouTube giả lập (chế độ `--simulate`) "
    "để kiểm tra định dạng. Mọi tiêu đề, kênh và số liệu đều là giả, **không phải số liệu thật**."
)


def _num(n: float | int | None, digits: int = 0) -> str:
    if n is None:
        return "—"
    if digits == 0:
        return f"{int(round(n)):,}".replace(",", ".")
    return f"{n:,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _pct(x: float | None) -> str:
    return "—" if x is None else f"{x * 100:.1f}%".replace(".", ",")


def _dur(seconds: int) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _md(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _bucket_table(stats: list[BucketStat], head: str) -> list[str]:
    lines = [f"| {head} | Số video | Views/giờ (median) | Outlier (median) |", "|---|---:|---:|---:|"]
    for s in stats:
        if s.videos:
            lines.append(f"| {s.label} | {s.videos} | {_num(s.median_vph)} | {_num(s.median_outlier, 2)} |")
    return lines


def render_markdown(result: ChannelResult, report_date: str) -> str:
    ch = result.channel
    ins = result.insights
    out: list[str] = [f"# Báo cáo trend — {ch.name} ({ch.niche}) — {report_date}", ""]
    if result.simulated:
        out += [SIMULATED_BANNER, ""]
    out += [
        "## Tổng quan",
        "",
        f"- Kênh: `{ch.slug}` · Ngách: **{ch.niche}** · Khu vực/ngôn ngữ: {ch.region}/{ch.language}",
        f"- Keyword: {', '.join(f'`{k}`' for k in ch.keywords)}",
        f"- Khung thời gian: {', '.join(f'{d} ngày' for d in ch.windows_days)} · Sắp xếp: {', '.join(ch.orders)}",
        f"- Đã quét {len(result.candidates)} video ứng viên từ {result.searches} lượt `search.list`; top {len(result.top)} được đưa vào báo cáo.",
        f"- Quota đã dùng: {result.units_spent} đơn vị · Lấy từ cache: {result.cache_hits} lượt",
        f"- Tạo lúc: {result.generated_at.astimezone(ch.tz).strftime('%Y-%m-%d %H:%M')} ({ch.timezone})",
        "",
    ]
    for w in result.warnings:
        out.append(f"> ℹ️ {w}")
    if result.warnings:
        out.append("")

    out += ["## Top video hot", ""]
    if result.top:
        out += [
            "| # | Tiêu đề | Kênh | Views | Views/giờ | Outlier | Tương tác | Thời lượng | Đăng (giờ kênh) | Keyword |",
            "|---:|---|---|---:|---:|---:|---:|---:|---|---|",
        ]
        for i, v in enumerate(result.top, 1):
            out.append(
                f"| {i} | [{_md(v.title)}]({v.url}) | {_md(v.channel_title)} | {_num(v.views)} | {_num(v.views_per_hour)} | "
                f"{_num(v.outlier, 2) + 'x' if v.outlier is not None else '—'} | {_pct(v.engagement)} | {_dur(v.duration_s)} | "
                f"{v.published_at.astimezone(ch.tz).strftime('%d/%m %H:%M')} | {_md(', '.join(sorted(v.keywords)))} |"
            )
    else:
        out.append("_Không có video nào._")
    out.append("")

    t = ins.titles
    out += [
        "## Mẫu tiêu đề",
        "",
        f"- Độ dài trung bình: {t.avg_length:.0f} ký tự / {_num(t.avg_words, 1)} từ",
        "",
        "| Đặc điểm | Tỉ lệ trong top |",
        "|---|---:|",
    ]
    for key, share in sorted(t.feature_share.items(), key=lambda kv: -kv[1]):
        out.append(f"| {_md(TITLE_FEATURES[key])} | {_pct(share)} |")
    out.append("")
    if t.templates:
        out += ["**Khuôn tiêu đề lặp lại** (keyword → `{keyword}`, số → `N`):", ""]
        out += [f"- `{_md(tpl)}` × {n}" for tpl, n in t.templates] + [""]
    if t.openings:
        out += ["**Cách mở đầu tiêu đề phổ biến:** " + "; ".join(f"`{_md(o)}…` ({n})" for o, n in t.openings), ""]
    if t.top_phrases:
        out += ["**Cụm từ hay gặp trong tiêu đề:** " + ", ".join(f"{p} ({n})" for p, n in t.top_phrases), ""]

    out += ["## Tag / keyword nổi bật", ""]
    if ins.tags:
        out += ["| Tag | Số video top | Outlier TB | Tổng views |", "|---|---:|---:|---:|"]
        out += [f"| {_md(s.tag)} | {s.videos} | {_num(s.avg_outlier, 2)} | {_num(s.total_views)} |" for s in ins.tags]
        out.append("")
    else:
        out += ["_Các video top không công khai tag._", ""]
    if ins.phrases:
        out += ["**Keyword nổi bật (tiêu đề + tag, trọng số theo outlier):** "
                + ", ".join(f"`{p}` ({n} video, {_num(w, 1)})" for p, n, w in ins.phrases), ""]

    out += ["## Độ dài tối ưu", ""]
    out += _bucket_table(ins.duration_stats, "Độ dài") + [""]
    if ins.best_duration:
        out += [f"**Khuyến nghị:** nhóm **{ins.best_duration.label}** có views/giờ trung vị cao nhất "
                f"({_num(ins.best_duration.median_vph)}, {ins.best_duration.videos} video).", ""]

    out += [f"## Khung giờ đăng ({ch.timezone})", ""]
    out += _bucket_table(ins.hour_stats, "Khung giờ") + [""]
    out += _bucket_table(ins.day_stats, "Thứ") + [""]
    rec = []
    if ins.best_hour:
        rec.append(f"khung **{ins.best_hour.label}**")
    if ins.best_day:
        rec.append(f"ngày **{ins.best_day.label}**")
    if rec:
        out += [f"**Khuyến nghị:** ưu tiên đăng {' và '.join(rec)} (views/giờ trung vị cao nhất trong mẫu).", ""]

    analysed = [v for v in result.top if v.transcript is not None]
    out += ["## Phân tích phụ đề (top video)", ""]
    if not analysed:
        out += ["_Không lấy được phụ đề công khai cho các video top._", ""]
    for v in analysed:
        tr = v.transcript
        out += [
            f"### {_md(v.title)}",
            "",
            f"- Hook 30 giây đầu ({tr.hook_word_count} từ): “{_md(tr.hook_text[:400])}”",
            f"- Cấu trúc: {tr.structure_label}; {tr.total_words} từ, ~{tr.words_per_minute:.0f} từ/phút, {tr.questions} câu hỏi",
            "- Các phần: " + " → ".join(
                f"{_dur(s['start_s'])}–{_dur(s['end_s'])}: {', '.join(s['top_terms']) or '—'}" for s in tr.sections
            ),
            "- Keyword lặp lại: " + (", ".join(f"{k} ({n})" for k, n in tr.repeated_keywords) or "—"),
        ]
        if v.llm_summary:
            out += ["- Tóm tắt (LLM):", "", *[f"  {ln}" for ln in v.llm_summary.splitlines()]]
        out.append("")

    out += ["## 5 gợi ý chủ đề", ""]
    if ins.llm_topics:
        out += [f"{i}. {_md(t)}" for i, t in enumerate(ins.llm_topics, 1)]
        out += ["", "_Gợi ý trên do LLM tạo; dưới đây là gợi ý theo quy tắc từ dữ liệu:_", ""]
    for i, idea in enumerate(ins.topics, 1):
        out += [
            f"{i}. **{_md(idea.topic)}** — tiêu đề thử: “{_md(idea.title_idea)}”",
            f"   - Lý do: {idea.rationale}; {idea.angle}.",
            f"   - Tham khảo: [{_md(idea.reference_title)}]({idea.reference_url})",
        ]
    if not ins.topics and not ins.llm_topics:
        out.append("_Chưa đủ dữ liệu để gợi ý._")
    out += [
        "",
        "## Ghi chú phương pháp",
        "",
        "- **Views/giờ** = views ÷ số giờ kể từ khi đăng (tối thiểu 1 giờ).",
        f"- **Outlier** = views video ÷ median views của {ch.outlier_sample} video gần nhất của kênh đó (cần ≥ 3 video).",
        "- **Tương tác** = (likes + bình luận) ÷ views; số bị ẩn tính là 0.",
        "- Xếp hạng: outlier giảm dần, sau đó views/giờ. Độ dài và khung giờ tính trên toàn bộ video ứng viên.",
        "- Nguồn: YouTube Data API v3 (search/videos/channels/playlistItems) và phụ đề công khai. Không đăng nhập, không mở trình duyệt, không tạo lượt xem.",
        "",
    ]
    return "\n".join(out)


def _row(rank: int, v: VideoRecord, simulated: bool) -> dict:
    return {
        "rank": rank,
        "video_id": v.video_id,
        "url": v.url,
        "title": v.title,
        "channel_title": v.channel_title,
        "channel_id": v.channel_id,
        "published_at": v.published_at.isoformat(),
        "duration_s": v.duration_s,
        "views": v.views,
        "likes": "" if v.likes is None else v.likes,
        "comments": "" if v.comments is None else v.comments,
        "views_per_hour": f"{v.views_per_hour:.2f}",
        "outlier_score": "" if v.outlier is None else f"{v.outlier:.3f}",
        "engagement_rate": "" if v.engagement is None else f"{v.engagement:.5f}",
        "channel_subscribers": "" if v.channel_subscribers is None else v.channel_subscribers,
        "channel_total_views": "" if v.channel_total_views is None else v.channel_total_views,
        "channel_median_views": "" if v.channel_median_views is None else f"{v.channel_median_views:.1f}",
        "matched_keywords": "; ".join(sorted(v.keywords)),
        "tags": "; ".join(v.tags),
        "simulated_data": "true" if simulated else "false",
    }


def write_csv(path: Path, result: ChannelResult) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as fh:  # BOM so Excel shows Vietnamese correctly
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for i, v in enumerate(result.top, 1):
            writer.writerow(_row(i, v, result.simulated))


def write_report(result: ChannelResult, reports_dir: str | Path, report_date: str) -> tuple[Path, Path]:
    folder = Path(reports_dir) / result.channel.slug
    folder.mkdir(parents=True, exist_ok=True)
    md_path = folder / f"{report_date}.md"
    csv_path = folder / f"{report_date}.csv"
    md_path.write_text(render_markdown(result, report_date), encoding="utf-8")
    write_csv(csv_path, result)
    return md_path, csv_path
