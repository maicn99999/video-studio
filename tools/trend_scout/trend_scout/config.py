"""Load and validate ``config/niches.yaml``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

VALID_ORDERS = {"date", "rating", "relevance", "title", "viewCount"}
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class ConfigError(ValueError):
    """Raised when the niche configuration is invalid."""


@dataclass
class ChannelConfig:
    """Settings for one of our channels (one niche, one report per day)."""

    slug: str
    name: str
    niche: str
    keywords: list[str]
    region: str = "VN"
    language: str = "vi"
    timezone: str = "Asia/Ho_Chi_Minh"
    windows_days: list[int] = field(default_factory=lambda: [7, 30])
    orders: list[str] = field(default_factory=lambda: ["viewCount", "date"])
    max_results: int = 25
    top_n: int = 20
    transcript_top_n: int = 5
    transcript_languages: list[str] = field(default_factory=lambda: ["vi", "en"])
    outlier_sample: int = 15
    max_baseline_channels: int = 40
    min_views: int = 0

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


@dataclass
class QuotaConfig:
    daily_limit_per_key: int = 10_000
    safety_margin: int = 500


@dataclass
class CacheConfig:
    search_hours: float = 12
    videos_hours: float = 6
    channels_hours: float = 24
    playlist_hours: float = 12
    transcript_hours: float = 24 * 7


@dataclass
class AppConfig:
    channels: list[ChannelConfig]
    quota: QuotaConfig = field(default_factory=QuotaConfig)
    cache: CacheConfig = field(default_factory=CacheConfig)
    report_timezone: str = "Asia/Ho_Chi_Minh"

    def channel(self, slug: str) -> ChannelConfig:
        for ch in self.channels:
            if ch.slug == slug:
                return ch
        raise ConfigError(f"unknown channel slug: {slug!r}")


_CHANNEL_FIELDS = set(ChannelConfig.__dataclass_fields__)


def _validate_channel(ch: ChannelConfig) -> None:
    where = f"channel {ch.slug!r}"
    if not _SLUG_RE.match(ch.slug):
        raise ConfigError(f"{where}: slug must match {_SLUG_RE.pattern}")
    if not ch.keywords or not all(isinstance(k, str) and k.strip() for k in ch.keywords):
        raise ConfigError(f"{where}: needs at least one non-empty keyword")
    if not ch.windows_days or any(int(d) <= 0 for d in ch.windows_days):
        raise ConfigError(f"{where}: windows_days must be positive integers")
    bad = [o for o in ch.orders if o not in VALID_ORDERS]
    if not ch.orders or bad:
        raise ConfigError(f"{where}: invalid orders {bad}; allowed {sorted(VALID_ORDERS)}")
    if not 1 <= ch.max_results <= 50:
        raise ConfigError(f"{where}: max_results must be 1..50 (search.list limit)")
    if not 10 <= ch.outlier_sample <= 20:
        raise ConfigError(f"{where}: outlier_sample must be 10..20")
    if ch.top_n < 1 or ch.transcript_top_n < 0 or ch.max_baseline_channels < 0:
        raise ConfigError(f"{where}: top_n >= 1, transcript_top_n >= 0, max_baseline_channels >= 0")
    try:
        ZoneInfo(ch.timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"{where}: unknown timezone {ch.timezone!r}") from exc


def parse_config(data: dict[str, Any]) -> AppConfig:
    """Build an :class:`AppConfig` from already-parsed YAML data."""
    if not isinstance(data, dict):
        raise ConfigError("config root must be a mapping")
    defaults = data.get("defaults") or {}
    unknown = set(defaults) - _CHANNEL_FIELDS
    if unknown:
        raise ConfigError(f"unknown keys in defaults: {sorted(unknown)}")

    raw_channels = data.get("channels") or []
    if not raw_channels:
        raise ConfigError("config must define at least one channel")

    channels: list[ChannelConfig] = []
    seen: set[str] = set()
    for raw in raw_channels:
        if not isinstance(raw, dict):
            raise ConfigError("each channel must be a mapping")
        unknown = set(raw) - _CHANNEL_FIELDS
        if unknown:
            raise ConfigError(f"channel {raw.get('slug')!r}: unknown keys {sorted(unknown)}")
        merged = {**defaults, **raw}
        for required in ("slug", "name", "niche", "keywords"):
            if required not in merged:
                raise ConfigError(f"channel {raw.get('slug')!r}: missing {required!r}")
        ch = ChannelConfig(**merged)
        ch.keywords = [k.strip() for k in ch.keywords]
        ch.windows_days = [int(d) for d in ch.windows_days]
        _validate_channel(ch)
        if ch.slug in seen:
            raise ConfigError(f"duplicate channel slug {ch.slug!r}")
        seen.add(ch.slug)
        channels.append(ch)

    quota = QuotaConfig(**(data.get("quota") or {}))
    if quota.daily_limit_per_key <= 0 or quota.safety_margin < 0:
        raise ConfigError("quota.daily_limit_per_key must be > 0 and safety_margin >= 0")
    cache = CacheConfig(**(data.get("cache") or {}))
    report_tz = data.get("report_timezone", "Asia/Ho_Chi_Minh")
    try:
        ZoneInfo(report_tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"unknown report_timezone {report_tz!r}") from exc
    return AppConfig(channels=channels, quota=quota, cache=cache, report_timezone=report_tz)


def load_config(path: str | Path) -> AppConfig:
    path = Path(path)
    if not path.exists():
        raise ConfigError(f"config file not found: {path}")
    with path.open(encoding="utf-8") as fh:
        return parse_config(yaml.safe_load(fh) or {})
