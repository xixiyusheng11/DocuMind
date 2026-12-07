from __future__ import annotations

import re

import jieba

_WORD_RE = re.compile(r"\w+", re.UNICODE)

# Minimal Chinese/English function-word list; keeps FTS terms meaningful.
_STOPWORDS = frozenset(
    {
        "的", "了", "是", "在", "和", "与", "及", "或", "也", "都", "就", "而",
        "被", "把", "对", "从", "这", "那", "有", "我", "你", "他", "她", "它",
        "我们", "你们", "他们", "什么", "怎么", "如何", "为什么", "请", "吗",
        "呢", "啊", "吧", "一下", "一个", "the", "a", "an", "is", "are", "of",
        "to", "and", "or", "in", "on", "for", "with", "what", "how", "why",
    }
)


def tokenize(text: str) -> list[str]:
    """Chinese-aware tokenizer used for both indexing and query construction."""
    tokens: list[str] = []
    for raw in jieba.cut_for_search(text):
        token = raw.strip().lower()
        if not token or token in _STOPWORDS:
            continue
        tokens.extend(match.lower() for match in _WORD_RE.findall(token))
    return tokens


def to_search_text(text: str) -> str:
    """Space-joined tokens stored in chunks.content_tokens for FTS indexing."""
    return " ".join(tokenize(text))


def build_tsquery(text: str) -> str:
    """Build an OR tsquery from jieba tokens; empty string means no keyword search."""
    # Preserve first-occurrence order while deduplicating.
    unique = list(dict.fromkeys(tokenize(text)))
    return " | ".join(unique)
