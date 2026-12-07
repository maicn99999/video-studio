"""Command line entry point: ``python -m trend_scout {estimate,run}``."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from .cache import JsonCache
from .config import AppConfig, ConfigError, load_config
from .env import load_dotenv, youtube_api_keys
from .fake_api import FakeTranscriptFetcher, FakeYouTubeTransport
from .llm import LLMSummarizer
from .pipeline import estimate, scout_channel
from .quota import KeyPool, QuotaExhausted, QuotaLedger
from .report import write_report
from .transcripts import TranscriptService, youtube_transcript_fetcher
from .youtube import ApiError, HttpTransport, YouTubeClient

log = logging.getLogger("trend_scout")
TOOL_DIR = Path(__file__).resolve().parent.parent
SIM_KEY = "SIMULATED-KEY"

EXIT_OK, EXIT_ERROR, EXIT_BUDGET, EXIT_CONFIG = 0, 1, 2, 3


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trend_scout", description="Daily YouTube trend scout (YouTube Data API v3).")
    p.add_argument("--base-dir", type=Path, default=TOOL_DIR, help="folder holding config/, reports/, cache/, state/, .env")
    p.add_argument("--config", type=Path, help="niches YAML (default: <base-dir>/config/niches.yaml)")
    p.add_argument("--channel", action="append", help="only this channel slug (repeatable)")
    p.add_argument("--simulate", action="store_true", help="use the SIMULATED API (no key needed, fake data)")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("estimate", help="print the quota cost estimate and exit")
    run = sub.add_parser("run", help="estimate, then scout and write reports")
    run.add_argument("--out", type=Path, help="reports folder (default: <base-dir>/reports)")
    run.add_argument("--date", help="report date YYYY-MM-DD (default: today in report_timezone)")
    run.add_argument("--force", action="store_true", help="run even if the estimate exceeds the remaining quota")
    run.add_argument("--no-transcripts", action="store_true", help="skip caption download/analysis")
    run.add_argument("--no-cache", action="store_true", help="ignore the on-disk cache")
    return p


def _make_client(args, cfg: AppConfig, now: datetime) -> tuple[YouTubeClient, KeyPool]:
    if args.simulate:
        transport = FakeYouTubeTransport(now=now)
        ledger = QuotaLedger(None)  # simulated calls never touch the real ledger
        keys = [SIM_KEY]
        cache = JsonCache(None)
    else:
        transport = HttpTransport()
        ledger = QuotaLedger(args.base_dir / "state" / "quota.json")
        keys = youtube_api_keys()
        cache = JsonCache(None if getattr(args, "no_cache", False) else args.base_dir / "cache")
    pool = KeyPool(keys, ledger, cfg.quota.daily_limit_per_key, cfg.quota.safety_margin)
    return YouTubeClient(transport, pool, cache, cfg.cache), pool


def main(argv: list[str] | None = None, now: datetime | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    load_dotenv(args.base_dir / ".env")
    now = now or datetime.now(timezone.utc)

    try:
        cfg = load_config(args.config or args.base_dir / "config" / "niches.yaml")
        channels = [cfg.channel(s) for s in args.channel] if args.channel else cfg.channels
    except ConfigError as exc:
        log.error("config error: %s", exc)
        return EXIT_CONFIG

    client, pool = _make_client(args, cfg, now)
    if not args.simulate and not pool.keys:
        log.error("no API key: set YOUTUBE_API_KEY or YOUTUBE_API_KEYS in %s (or use --simulate)", args.base_dir / ".env")
        return EXIT_CONFIG

    estimates = [estimate(ch, client, now) for ch in channels]
    total = sum(e.total_units for e in estimates)
    remaining = pool.total_remaining()
    print(f"{'SIMULATED ' if args.simulate else ''}quota estimate (upper bound):")
    for e in estimates:
        print(f"  - {e.channel}: {e.total_units} units ({'; '.join(e.notes)})")
    print(f"  total: {total} units · remaining today across {len(pool.keys)} key(s): {remaining}")
    if args.command == "estimate":
        return EXIT_OK
    if total > remaining and not args.force:
        log.error("estimated %d units > %d remaining; reduce keywords/max_results or pass --force", total, remaining)
        return EXIT_BUDGET

    report_tz = ZoneInfo(cfg.report_timezone)
    report_date = args.date or now.astimezone(report_tz).date().isoformat()
    out_dir = args.out or args.base_dir / "reports"
    llm = LLMSummarizer.from_env()
    status = EXIT_OK
    for ch in channels:
        transcripts = None
        if not args.no_transcripts:
            fetcher = FakeTranscriptFetcher(ch.keywords[0]) if args.simulate else youtube_transcript_fetcher
            transcripts = TranscriptService(fetcher, client.cache, cfg.cache.transcript_hours)
        try:
            result = scout_channel(ch, client, now, transcripts, llm, simulated=args.simulate)
        except QuotaExhausted as exc:
            log.error("%s: %s", ch.slug, exc)
            status = EXIT_BUDGET
            continue
        except ApiError as exc:
            log.error("%s: %s", ch.slug, exc)
            status = EXIT_ERROR
            continue
        md, csv_path = write_report(result, out_dir, report_date)
        print(f"[{ch.slug}] {len(result.top)} videos, {result.units_spent} units -> {md} , {csv_path}")
    return status


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
