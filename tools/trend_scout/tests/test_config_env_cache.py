import pytest

from trend_scout.cache import JsonCache
from trend_scout.config import ConfigError, load_config, parse_config
from trend_scout.env import load_dotenv, youtube_api_keys

from helpers import TOOL_DIR


def base(**channel):
    ch = {"slug": "a", "name": "A", "niche": "N", "keywords": ["k"], **channel}
    return {"defaults": {"region": "US", "max_results": 10}, "channels": [ch]}


def test_sample_config_loads():
    cfg = load_config(TOOL_DIR / "config" / "niches.yaml")
    assert cfg.channels and all(ch.keywords for ch in cfg.channels)
    assert cfg.quota.daily_limit_per_key == 10_000


def test_defaults_merge_and_override():
    cfg = parse_config(base(max_results=30))
    ch = cfg.channels[0]
    assert ch.region == "US" and ch.max_results == 30
    assert ch.windows_days == [7, 30] and ch.orders == ["viewCount", "date"]


@pytest.mark.parametrize(
    "override,msg",
    [
        ({"orders": ["popular"]}, "invalid orders"),
        ({"max_results": 60}, "max_results"),
        ({"outlier_sample": 25}, "outlier_sample"),
        ({"timezone": "Mars/Base"}, "timezone"),
        ({"keywords": []}, "keyword"),
        ({"slug": "Bad Slug"}, "slug"),
        ({"windows_days": [0]}, "windows_days"),
        ({"colour": "red"}, "unknown keys"),
    ],
)
def test_invalid_channel(override, msg):
    with pytest.raises(ConfigError, match=msg):
        parse_config(base(**override))


def test_duplicate_slug_and_missing_channels():
    data = base()
    data["channels"].append(dict(data["channels"][0]))
    with pytest.raises(ConfigError, match="duplicate"):
        parse_config(data)
    with pytest.raises(ConfigError, match="at least one channel"):
        parse_config({"channels": []})


def test_load_dotenv_does_not_override(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nYOUTUBE_API_KEY='abc'\nexport OTHER=1\nEXISTING=new\nbad line\n", encoding="utf-8")
    env = {"EXISTING": "old"}
    assert load_dotenv(env_file, env) == 2
    assert env == {"EXISTING": "old", "YOUTUBE_API_KEY": "abc", "OTHER": "1"}
    assert load_dotenv(tmp_path / "missing.env", env) == 0


def test_youtube_api_keys_rotation_list():
    env = {"YOUTUBE_API_KEYS": "k1, k2,,k1", "YOUTUBE_API_KEY": "k3"}
    assert youtube_api_keys(env) == ["k1", "k2", "k3"]
    assert youtube_api_keys({}) == []


def test_json_cache_ttl_and_persistence(tmp_path):
    clock = [1000.0]
    cache = JsonCache(tmp_path, clock=lambda: clock[0])
    cache.set("search", {"q": "x"}, ["a", "b"])
    assert cache.get("search", {"q": "x"}, ttl_seconds=60) == ["a", "b"]
    assert JsonCache(tmp_path, clock=lambda: clock[0]).get("search", {"q": "x"}, 60) == ["a", "b"]  # on disk
    clock[0] += 61
    assert cache.get("search", {"q": "x"}, ttl_seconds=60) is None
    assert not cache.has("search", {"q": "y"}, 60)


def test_memory_cache():
    cache = JsonCache(None)
    cache.set("v", "id1", {"x": 1})
    assert cache.get("v", "id1", 10) == {"x": 1}
