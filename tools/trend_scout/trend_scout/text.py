"""Tokenisation and n-gram helpers shared by transcript and title analysis."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Iterable, Sequence

_WORD_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)

STOPWORDS_VI = set(
    """
    và của là có cho những các một được trong với này đã khi thì không để cũng như từ mà ra vào lại
    đến về nên rất nhiều bạn tôi mình chúng ta nó đó đây sẽ đang còn hay hoặc nếu vì bị phải theo
    trên dưới sau trước ai gì nào thế vậy nhé nha ạ ơi à rồi luôn cái chỉ thể lúc nhưng làm thì
    các bạn mọi người hôm nay video kênh ở đi sao bao giờ hơn nhất cùng ạ ừ ờ đúng thôi hãy thứ
    """.split()
)
STOPWORDS_EN = set(
    """
    the a an and or but of to in on for with is are was were be been this that these those you your
    i me my we our it its at as by from how what why when who which so do does did not no yes if
    can will just get got have has had all any more most than then there here they them their he
    she his her about into out up down over very really also video channel
    """.split()
)
STOPWORDS = STOPWORDS_VI | STOPWORDS_EN


def normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).lower()


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    tokens = [t for t in _WORD_RE.findall(normalize(text)) if not t.isdigit()]
    if drop_stopwords:
        tokens = [t for t in tokens if t not in STOPWORDS and len(t) > 1]
    return tokens


_BREAK_RE = re.compile(r"[.,!?;:|()\[\]{}\"“”«»…/\\–—-]+")


def runs(text: str) -> list[list[str]]:
    """Split text into runs of content words; punctuation and stopwords break runs.

    N-grams are built inside runs only, so "biết vì sao nấu" never yields the
    misleading bigram "biết nấu".
    """
    out: list[list[str]] = []
    for part in _BREAK_RE.split(normalize(text)):
        current: list[str] = []
        for tok in _WORD_RE.findall(part):
            if tok.isdigit() or tok in STOPWORDS or len(tok) < 2:
                if current:
                    out.append(current)
                current = []
            else:
                current.append(tok)
        if current:
            out.append(current)
    return out


def ngrams(tokens: list[str], n: int) -> list[str]:
    return [" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def text_ngrams(text: str, n: int) -> list[str]:
    return [g for run in runs(text) for g in ngrams(run, n)]


def phrase_counts(texts: Iterable[str], sizes: tuple[int, ...] = (1, 2, 3)) -> Counter[str]:
    """Count n-grams (stopwords removed first); each text counts a phrase once."""
    counter: Counter[str] = Counter()
    for text in texts:
        seen: set[str] = set()
        for n in sizes:
            seen.update(text_ngrams(text, n))
        counter.update(seen)
    return counter


def _contains(longer: str, shorter: str) -> bool:
    return f" {shorter} " in f" {longer} "


def drop_subsumed(items: list[tuple], count_index: int = 1) -> list[tuple]:
    """Drop phrases contained in a longer kept phrase with at least the same count.

    ``nấu (7), ăn (7), nấu ăn (7)`` becomes just ``nấu ăn (7)``.
    """
    ordered = sorted(items, key=lambda it: -it[0].count(" "))
    kept: list[tuple] = []
    for item in ordered:
        if any(_contains(k[0], item[0]) and k[count_index] >= item[count_index] for k in kept):
            continue
        kept.append(item)
    order = {id(it): i for i, it in enumerate(items)}
    return sorted(kept, key=lambda it: order[id(it)])


def repeated_terms(texts: str | Sequence[str], top: int = 10, min_count: int = 2) -> list[tuple[str, int]]:
    """Most repeated unigrams/bigrams in a text (bigrams never cross text boundaries)."""
    if isinstance(texts, str):
        texts = [texts]
    counter: Counter[str] = Counter()
    for text in texts:
        counter.update(text_ngrams(text, 1))
        counter.update(text_ngrams(text, 2))
    items = [(term, c) for term, c in counter.items() if c >= min_count]
    # prefer bigrams on ties: they are more informative for Vietnamese
    items.sort(key=lambda tc: (-tc[1], -tc[0].count(" "), tc[0]))
    return drop_subsumed(items)[:top]
