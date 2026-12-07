"""End-to-end tests on the SIMULATED API: pipeline, report format and CLI."""

import csv
import os
import re
import statistics

import pytest
from helpers import NOW, TOOL_DIR, make_client

from trend_scout import cli
from trend_scout.cache import JsonCache
from trend_scout.fake_api import FakeTranscriptFetcher, FakeYouTubeTransport
from trend_scout.pipeline import estimate, scout_channel
from trend_scout.report import CSV_FIELDS, SIMULATED_BANNER, write_report
from trend_scout.transcripts import TranscriptService

REQUIRED_SECTIONS = [
    "## Tổng quan", "## Top video hot", "## Mẫu tiêu đề", "## Tag / keyword nổi bật", "## Độ dài tối ưu",
    "## Khung giờ đăng", "## Phân tích phụ đề (top video)", "## 5 gợi ý chủ đề", "## Ghi chú phương pháp",
]


def test_scout_channel_metrics(channel, client, transport, transcripts):
    result = scout_channel(channel, client, NOW, transcripts, simulated=True)
    assert result.searches == 2 * 2 * 2
    assert len(result.top) == channel.top_n
    assert len({v.video_id for v in result.candidates}) == len(result.candidates)

    # ranking: outlier desc, then views/hour
    keys = [((v.outlier or 0), v.views_per_hour) for v in result.top]
    assert keys == sorted(keys, reverse=True)

    # outlier = views / median views of the channel's recent uploads
    v = result.top[0]
    uploads = transport._uploads[transport._channels[v.channel_id]["contentDetails"]["relatedPlaylists"]["uploads"]]
    recent = [int(transport._videos[u]["statistics"]["viewCount"]) for u in uploads[: channel.outlier_sample]]
    assert v.channel_median_views == statistics.median(recent)
    assert v.outlier == pytest.approx(v.views / statistics.median(recent))
    assert v.views_per_hour == pytest.approx(v.views / max((NOW - v.published_at).total_seconds() / 3600, 1))
    assert v.channel_subscribers is not None and v.engagement is not None

    # transcripts only for the top N
    assert sum(1 for v in result.top if v.transcript is not None) == channel.transcript_top_n
    assert len(result.insights.topics) == 5


def test_units_match_calls_and_estimate_is_upper_bound(channel, client, transport):
    est = estimate(channel, client, NOW)
    result = scout_channel(channel, client, NOW)
    cost = {"search": 100, "videos": 1, "channels": 1, "playlistItems": 1}
    assert result.units_spent == sum(cost[e] for e, _ in transport.calls)
    assert result.units_spent <= est.total_units
    assert est.search_calls * 100 == sum(100 for e, _ in transport.calls if e == "search")


def test_second_run_uses_cache(tmp_path, channel, transport):
    c1 = make_client(transport, cache=JsonCache(tmp_path))
    scout_channel(channel, c1, NOW)
    c2 = make_client(transport, cache=JsonCache(tmp_path))
    assert estimate(channel, c2, NOW).search_calls == 0
    result = scout_channel(channel, c2, NOW)
    assert result.units_spent == 0 and result.cache_hits > 0


def test_missing_transcripts_are_skipped(channel, client):
    first = scout_channel(channel, client, NOW).top[0].video_id
    svc = TranscriptService(FakeTranscriptFetcher(missing=[first]), JsonCache(None))
    result = scout_channel(channel, client, NOW, svc)
    assert result.top[0].transcript is None
    assert sum(1 for v in result.top if v.transcript is not None) == channel.transcript_top_n - 1


def test_report_format(tmp_path, channel, client, transcripts):
    result = scout_channel(channel, client, NOW, transcripts, simulated=True)
    md_path, csv_path = write_report(result, tmp_path, "2026-12-07")
    assert md_path == tmp_path / "bep-test" / "2026-12-07.md"
    assert csv_path == tmp_path / "bep-test" / "2026-12-07.csv"

    md = md_path.read_text(encoding="utf-8")
    assert md.startswith("# Báo cáo trend — Bếp Test (Nấu ăn) — 2026-12-07")
    assert SIMULATED_BANNER in md
    positions = [md.index(s) for s in REQUIRED_SECTIONS]
    assert positions == sorted(positions)
    top_rows = re.findall(r"^\| \d+ \| \[", md, flags=re.M)
    assert len(top_rows) == channel.top_n
    suggestions = md.split("## 5 gợi ý chủ đề")[1].split("## Ghi chú")[0]
    assert len(re.findall(r"^\d\. \*\*", suggestions, flags=re.M)) == 5
    assert "Hook 30 giây đầu" in md and "Khuyến nghị:" in md

    with csv_path.open(encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0]) == CSV_FIELDS
    assert len(rows) == channel.top_n
    assert [int(r["rank"]) for r in rows] == list(range(1, channel.top_n + 1))
    assert all(r["simulated_data"] == "true" for r in rows)
    assert rows[0]["video_id"] == result.top[0].video_id


def test_real_mode_report_has_no_simulated_banner(tmp_path, channel, client):
    result = scout_channel(channel, client, NOW, simulated=False)
    md_path, csv_path = write_report(result, tmp_path, "2026-12-07")
    assert "GIẢ LẬP" not in md_path.read_text(encoding="utf-8")
    assert "false" in csv_path.read_text(encoding="utf-8-sig")


def test_llm_output_is_included_when_enabled(tmp_path, channel, client, transcripts):
    class FakeLLM:
        def summarize_video(self, title, text, language):
            return "- hook mạnh"

        def suggest_topics(self, niche, titles, phrases, language):
            return [f"Ý tưởng {i}" for i in range(1, 6)]

    result = scout_channel(channel, client, NOW, transcripts, FakeLLM(), simulated=True)
    md = write_report(result, tmp_path, "2026-12-07")[0].read_text(encoding="utf-8")
    assert "Tóm tắt (LLM)" in md and "5. Ý tưởng 5" in md


def test_empty_results_still_render(tmp_path, channel, now):
    transport = FakeYouTubeTransport(now=now, videos_per_query=0)
    result = scout_channel(channel, make_client(transport), now, simulated=True)
    md = write_report(result, tmp_path, "2026-12-07")[0].read_text(encoding="utf-8")
    assert "Không tìm thấy video" in md and "_Không có video nào._" in md


# ---------------------------------------------------------------- CLI
@pytest.fixture
def clean_env(monkeypatch):
    monkeypatch.setattr(os, "environ", {k: v for k, v in os.environ.items() if not k.startswith(("YOUTUBE_", "TREND_SCOUT_"))})


def test_cli_simulated_run_writes_reports(tmp_path, clean_env, capsys):
    code = cli.main(["--simulate", "--base-dir", str(tmp_path), "--config", str(TOOL_DIR / "config" / "niches.yaml"),
                     "--channel", "bep-nha-nhanh", "run", "--date", "2026-12-07"], now=NOW)
    assert code == cli.EXIT_OK
    out = capsys.readouterr().out
    assert "SIMULATED quota estimate" in out
    assert (tmp_path / "reports" / "bep-nha-nhanh" / "2026-12-07.md").exists()
    assert (tmp_path / "reports" / "bep-nha-nhanh" / "2026-12-07.csv").exists()
    assert not (tmp_path / "state").exists()  # simulation never touches the real quota ledger


def test_cli_budget_guard(tmp_path, clean_env):
    cfg = tmp_path / "niches.yaml"
    cfg.write_text("quota: {daily_limit_per_key: 600, safety_margin: 0}\n"
                   "channels:\n  - {slug: a, name: A, niche: N, keywords: [x, y]}\n", encoding="utf-8")
    args = ["--simulate", "--base-dir", str(tmp_path), "--config", str(cfg), "run"]
    assert cli.main(args, now=NOW) == cli.EXIT_BUDGET
    assert not (tmp_path / "reports").exists()


def test_cli_requires_key_outside_simulation(tmp_path, clean_env):
    args = ["--base-dir", str(tmp_path), "--config", str(TOOL_DIR / "config" / "niches.yaml"), "estimate"]
    assert cli.main(args, now=NOW) == cli.EXIT_CONFIG


def test_cli_estimate_reads_keys_from_dotenv(tmp_path, clean_env, capsys):
    (tmp_path / ".env").write_text("YOUTUBE_API_KEYS=dummy1,dummy2\n", encoding="utf-8")
    args = ["--base-dir", str(tmp_path), "--config", str(TOOL_DIR / "config" / "niches.yaml"), "estimate"]
    assert cli.main(args, now=NOW) == cli.EXIT_OK  # estimate makes no network calls
    out = capsys.readouterr().out
    assert "across 2 key(s): 19000" in out
    assert "dummy1" not in out


def test_cli_config_error(tmp_path, clean_env):
    assert cli.main(["--simulate", "--base-dir", str(tmp_path), "--config", str(tmp_path / "nope.yaml"), "run"], now=NOW) == cli.EXIT_CONFIG
