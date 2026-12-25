"""Keyword search over the policy files that ship with the repository.

Stands in for semantic search when Pinecone or the embedding API is unavailable, so
answers stay grounded in policy instead of silently losing their source.
"""

from __future__ import annotations

import math
import re
from functools import lru_cache
from pathlib import Path

from backend.agents.vector_store import _chunk_text

POLICIES_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"
_WORD = re.compile(r"[a-z]{3,}")
_SUFFIX = re.compile(r"(?<=[a-z]{3})(ing|ed|es|e|s)$")
_TITLE_WEIGHT = 2


def _terms(text: str) -> set[str]:
    return {_SUFFIX.sub("", word) for word in _WORD.findall(text.lower())}


@lru_cache(maxsize=1)
def _chunks() -> list[tuple[str, str, set[str], set[str]]]:
    """(file name, chunk, words in the chunk, words in the file name)"""
    return [
        (path.name, chunk, _terms(chunk), _terms(path.stem.replace("_", " ")))
        for path in sorted(POLICIES_DIR.glob("*.md"))
        for chunk in _chunk_text(path.read_text(encoding="utf-8"))
    ]


def search_policy_files(query: str, top_k: int = 4) -> list[dict]:
    """Chunks sharing the most distinctive words with `query`: [{"text", "source"}]."""
    chunks = _chunks()

    def rarity(term: str) -> float:
        containing = sum(term in body | title for _, _, body, title in chunks)
        return math.log(1 + len(chunks) / containing) if containing else 0.0

    weights = {term: rarity(term) for term in _terms(query)}
    scored = [
        (
            sum(weights[term] for term in weights.keys() & body)
            + _TITLE_WEIGHT * sum(weights[term] for term in weights.keys() & title),
            source,
            text,
        )
        for source, text, body, title in chunks
    ]
    best = sorted(scored, key=lambda item: -item[0])[:top_k]
    return [{"text": text, "source": source} for score, source, text in best if score]
