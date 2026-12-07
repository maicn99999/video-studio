import pytest
from helpers import NOW, make_client

from trend_scout.config import ChannelConfig
from trend_scout.fake_api import FakeTranscriptFetcher, FakeYouTubeTransport
from trend_scout.transcripts import TranscriptService


@pytest.fixture
def now():
    return NOW


@pytest.fixture
def channel():
    return ChannelConfig(
        slug="bep-test",
        name="Bếp Test",
        niche="Nấu ăn",
        keywords=["nấu ăn nhanh", "meal prep"],
        max_results=20,
        top_n=10,
        transcript_top_n=3,
        outlier_sample=12,
    )


@pytest.fixture
def transport():
    return FakeYouTubeTransport(now=NOW)


@pytest.fixture
def client(transport):
    return make_client(transport)


@pytest.fixture
def transcripts(client):
    return TranscriptService(FakeTranscriptFetcher("nấu ăn nhanh"), client.cache)
