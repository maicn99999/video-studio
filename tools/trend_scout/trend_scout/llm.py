"""Optional LLM summaries via the Anthropic SDK.

Disabled unless ``TREND_SCOUT_LLM=anthropic`` is set (credentials come from the
usual ``ANTHROPIC_API_KEY`` environment variable). Every failure degrades to
``None`` so the daily report never depends on the LLM.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Mapping, Sequence

log = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"
MAX_TRANSCRIPT_CHARS = 20_000


class LLMSummarizer:
    def __init__(self, client: Any, model: str = DEFAULT_MODEL, effort: str = "low"):
        self.client = client
        self.model = model
        self.effort = effort

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "LLMSummarizer | None":
        environ = os.environ if environ is None else environ
        if environ.get("TREND_SCOUT_LLM", "").strip().lower() != "anthropic":
            return None
        try:
            import anthropic
        except ImportError:
            log.warning("TREND_SCOUT_LLM=anthropic but the 'anthropic' package is not installed")
            return None
        return cls(
            anthropic.Anthropic(),
            model=environ.get("TREND_SCOUT_LLM_MODEL", DEFAULT_MODEL),
            effort=environ.get("TREND_SCOUT_LLM_EFFORT", "low"),
        )

    def _ask(self, prompt: str) -> str | None:
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": self.effort},
                messages=[{"role": "user", "content": prompt}],
            )
        except Exception as exc:  # network, auth, rate limit… never break the report
            log.warning("LLM request failed: %s", exc.__class__.__name__)
            return None
        if getattr(response, "stop_reason", None) == "refusal":
            log.warning("LLM declined the request")
            return None
        text = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        return text or None

    def summarize_video(self, title: str, transcript_text: str, language: str = "vi") -> str | None:
        prompt = (
            "You analyse YouTube videos for a content team. Using the transcript below, write a short "
            f"summary in language '{language}' with: (1) the hook technique used in the first 30 seconds, "
            "(2) the content structure as 3-5 bullet points, (3) why it likely performed well. "
            "Max 120 words, plain Markdown bullets, no preamble.\n\n"
            f"Title: {title}\n\nTranscript:\n{transcript_text[:MAX_TRANSCRIPT_CHARS]}"
        )
        return self._ask(prompt)

    def suggest_topics(self, niche: str, titles: Sequence[str], phrases: Sequence[str], language: str = "vi") -> list[str]:
        prompt = (
            f"Niche: {niche}. Trending video titles this week:\n- " + "\n- ".join(titles[:20])
            + "\n\nStrong keywords: " + ", ".join(phrases[:15])
            + f"\n\nPropose exactly 5 new video topics (language '{language}') for a channel in this niche. "
            "Each line: a working title, then ' — ' and a one-sentence angle. Do not copy titles. "
            "Output only the 5 lines."
        )
        text = self._ask(prompt)
        if not text:
            return []
        lines = [ln.strip().lstrip("-*0123456789. ").strip() for ln in text.splitlines()]
        return [ln for ln in lines if ln][:5]
