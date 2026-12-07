import sys
import types
from types import SimpleNamespace

from trend_scout.cache import JsonCache
from trend_scout.llm import LLMSummarizer
from trend_scout.transcripts import Segment, TranscriptService, analyze_transcript, youtube_transcript_fetcher

SEGMENTS = [
    Segment("Bạn có biết vì sao nấu ăn nhanh lại khó không?", 0.0, 5.0),
    Segment("Trong video này mình chỉ bạn 3 bước nấu ăn nhanh.", 5.0, 6.0),
    Segment("Thứ nhất, sơ chế nguyên liệu nấu ăn nhanh.", 12.0, 8.0),
    Segment("Thứ hai, chuẩn bị gia vị trước.", 31.0, 8.0),
    Segment("Thứ ba, nấu ăn nhanh với lửa lớn.", 50.0, 8.0),
    Segment("Nhớ đăng ký kênh để xem thêm nhé.", 70.0, 6.0),
    Segment("Cuối cùng, dọn dẹp bếp gọn gàng.", 80.0, 10.0),
]


def test_analyze_transcript_hook_structure_keywords():
    ins = analyze_transcript(list(reversed(SEGMENTS)))  # order is normalised
    assert ins.hook_text.startswith("Bạn có biết")
    assert "chuẩn bị gia vị" not in ins.hook_text  # starts at 31s, outside the hook
    assert ins.hook_has_question and ins.hook_has_number and ins.hook_has_promise
    assert ins.duration_s == 90.0
    assert ins.list_markers >= 4
    assert ins.first_cta_s == 70.0
    assert len(ins.sections) == 4 and ins.sections[0]["start_s"] == 0
    assert ("nấu ăn", 4) in ins.repeated_keywords
    assert ("nấu", 4) not in ins.repeated_keywords  # subsumed by the bigram
    assert "mở bằng câu hỏi" in ins.structure_label and "CTA ở cuối" in ins.structure_label


def test_analyze_empty_transcript():
    ins = analyze_transcript([])
    assert ins.total_words == 0 and ins.words_per_minute == 0 and ins.sections == []


def test_transcript_service_caches_hits_and_misses():
    calls = []

    def fetcher(video_id, languages):
        calls.append(video_id)
        return SEGMENTS if video_id == "ok" else None

    svc = TranscriptService(fetcher, JsonCache(None))
    assert svc.get("ok", ["vi"])[0].text == SEGMENTS[0].text
    assert svc.get("ok", ["vi"])[0].start == 0.0
    assert svc.get("none", ["vi"]) is None
    assert svc.get("none", ["vi"]) is None
    assert calls == ["ok", "none"]


def _install_fake_lib(monkeypatch, api_cls):
    mod = types.ModuleType("youtube_transcript_api")
    mod.YouTubeTranscriptApi = api_cls
    monkeypatch.setitem(sys.modules, "youtube_transcript_api", mod)


def test_fetcher_supports_v1_api(monkeypatch):
    class Api:
        def fetch(self, video_id, languages):
            assert languages == ["vi", "en"]
            return [SimpleNamespace(text="xin chào", start=0.0, duration=2.0)]

    _install_fake_lib(monkeypatch, Api)
    assert youtube_transcript_fetcher("v", ("vi", "en")) == [Segment("xin chào", 0.0, 2.0)]


def test_fetcher_supports_legacy_api_and_errors(monkeypatch):
    class Legacy:
        @staticmethod
        def get_transcript(video_id, languages):
            if video_id == "bad":
                raise RuntimeError("TranscriptsDisabled")
            return [{"text": "hi", "start": 1, "duration": 2}]

    _install_fake_lib(monkeypatch, Legacy)
    assert youtube_transcript_fetcher("v", ["en"]) == [Segment("hi", 1.0, 2.0)]
    assert youtube_transcript_fetcher("bad", ["en"]) is None


class _FakeMessages:
    def __init__(self, reply="- ý 1\n- ý 2", stop_reason="end_turn", error=None):
        self.reply, self.stop_reason, self.error = reply, stop_reason, error
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop_reason, content=[SimpleNamespace(type="text", text=self.reply)])


def _fake_client(**kw):
    messages = _FakeMessages(**kw)
    return SimpleNamespace(beta=SimpleNamespace(messages=messages)), messages


def test_llm_disabled_by_default():
    assert LLMSummarizer.from_env({}) is None


def test_llm_summary_and_topics():
    client, messages = _fake_client(reply="1. Chủ đề A — góc 1\n2. Chủ đề B — góc 2\n\n- Chủ đề C — góc 3")
    llm = LLMSummarizer(client)
    assert llm.suggest_topics("Nấu ăn", ["t1"], ["p1"]) == ["Chủ đề A — góc 1", "Chủ đề B — góc 2", "Chủ đề C — góc 3"]
    req = messages.requests[0]
    assert req["model"] == "claude-opus-5-5"
    assert req["fallbacks"] == "default" and req["output_config"] == {"effort": "low"}


def test_llm_failures_degrade_to_none():
    client, _ = _fake_client(stop_reason="refusal")
    assert LLMSummarizer(client).summarize_video("t", "text") is None
    client, _ = _fake_client(error=RuntimeError("network"))
    assert LLMSummarizer(client).summarize_video("t", "text") is None
    assert LLMSummarizer(client).suggest_topics("n", [], []) == []
