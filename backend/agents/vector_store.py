"""Pinecone vector store for the policy knowledge base.

Pinecone both embeds the text (its hosted llama-text-embed-v2 model) and stores the
vectors, so one API key covers semantic search and the free plan is enough.

Missing keys and API failures log a warning and return empty results; callers then fall
back to keyword search.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pinecone import Pinecone, ServerlessSpec

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "llama-text-embed-v2"
INDEX_DIMENSION = 768
DEFAULT_INDEX_NAME = "reconloop-rag"
# Vectors from different models are not comparable, so each model gets a namespace.
NAMESPACE = EMBEDDING_MODEL

_CHUNK_SIZE_CHARS = 1000
_CHUNK_OVERLAP_CHARS = 100
_MAX_EMBED_BATCH = 96

# Bad key or used-up allowance: retrying on every search only adds latency.
_REFUSED_STATUS = {401, 402, 403, 429}
_REFUSED_PAUSE_SECONDS = 600.0


def _chunk_text(text: str, max_chars: int = _CHUNK_SIZE_CHARS) -> list[str]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=max_chars,
        chunk_overlap=_CHUNK_OVERLAP_CHARS,
        length_function=len,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    return [chunk.strip() for chunk in splitter.split_text(text) if chunk.strip()]


class VectorStore:
    def __init__(
        self,
        api_key: str | None = None,
        index_name: str = DEFAULT_INDEX_NAME,
        create_if_missing: bool = True,
    ):
        load_dotenv()
        self.index_name = index_name
        self.pc = None
        self.index = None
        self._paused_until = 0.0
        key = (api_key or os.getenv("PINECONE_API_KEY") or "").strip()
        if not key:
            logger.warning("PINECONE_API_KEY not configured - vector store offline")
            return
        try:
            self.pc = Pinecone(api_key=key)
            self.index = self._connect_index(create_if_missing)
        except Exception as exc:
            logger.warning(
                "Pinecone initialization failed (%s) - vector store offline", exc
            )
            self.pc = None
            self.index = None

    def _connect_index(self, create_if_missing: bool):
        existing = self.pc.list_indexes().names()
        if self.index_name not in existing:
            if not create_if_missing:
                return None
            self.pc.create_index(
                name=self.index_name,
                dimension=INDEX_DIMENSION,
                metric="cosine",
                spec=ServerlessSpec(cloud="aws", region="us-east-1"),
            )
        return self.pc.Index(self.index_name)

    @property
    def is_connected(self) -> bool:
        return self.index is not None

    @property
    def is_available(self) -> bool:
        return self.is_connected and time.monotonic() >= self._paused_until

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        """input_type is "passage" for stored text and "query" for searches."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), _MAX_EMBED_BATCH):
            response = self.pc.inference.embed(
                model=EMBEDDING_MODEL,
                inputs=texts[start : start + _MAX_EMBED_BATCH],
                parameters={
                    "input_type": input_type,
                    "dimension": INDEX_DIMENSION,
                    "truncate": "END",
                },
            )
            vectors.extend(list(item.values) for item in response.data)
        return vectors

    def _note_failure(self, action: str, exc: Exception) -> None:
        logger.warning("Pinecone %s failed: %s", action, exc)
        if getattr(exc, "status_code", None) in _REFUSED_STATUS:
            self._paused_until = time.monotonic() + _REFUSED_PAUSE_SECONDS
            logger.warning(
                "Pinecone refused the request; pausing semantic search for %d minutes",
                _REFUSED_PAUSE_SECONDS // 60,
            )

    def upsert_texts(self, docs: list[dict], replace: bool = False) -> int:
        """Upsert [{"id", "text", "metadata"}]; returns count written (0 on failure).

        With `replace`, existing vectors are cleared first, but only once the new
        embeddings are in hand, so a failed reseed never empties the knowledge base.
        """
        if not self.is_available or not docs:
            return 0
        try:
            vectors = self._embed([d["text"] for d in docs], "passage")
            if replace and not self.clear():
                return 0
            items = [
                (doc["id"], vector, {**doc.get("metadata", {}), "text": doc["text"]})
                for doc, vector in zip(docs, vectors, strict=True)
            ]
            self.index.upsert(vectors=items, namespace=NAMESPACE)
            return len(items)
        except Exception as exc:
            self._note_failure("upsert", exc)
            return 0

    def search(self, query: str, top_k: int = 4) -> list[dict]:
        """Semantic search over policy docs; returns [{"text", "source", "score"}]."""
        if not self.is_available or not query.strip():
            return []
        try:
            response = self.index.query(
                vector=self._embed([query], "query")[0],
                top_k=top_k,
                include_metadata=True,
                namespace=NAMESPACE,
            )
            return [
                {
                    "text": (match.metadata or {}).get("text", ""),
                    "source": (match.metadata or {}).get("source", "unknown"),
                    "score": float(match.score or 0.0),
                }
                for match in (response.matches or [])
            ]
        except Exception as exc:
            self._note_failure("search", exc)
            return []

    def clear(self) -> bool:
        """Delete every policy vector (for clean reseeds)."""
        if not self.is_connected:
            return False
        try:
            self.index.delete(delete_all=True, namespace=NAMESPACE)
        except Exception as exc:
            # Pinecone answers 404 for a namespace nothing was written to yet.
            if getattr(exc, "status_code", None) != 404:
                logger.warning("Pinecone clear failed: %s", exc)
                return False
        return True

    def seed_from_directory(self, policies_dir: str, replace: bool = False) -> int:
        """Chunk and upsert every .md file in the directory; returns chunks written."""
        path = Path(policies_dir)
        if not path.exists():
            logger.warning("Policies directory not found: %s", policies_dir)
            return 0
        docs: list[dict] = []
        for md_file in sorted(path.glob("*.md")):
            content = md_file.read_text(encoding="utf-8")
            for chunk_index, chunk in enumerate(_chunk_text(content)):
                docs.append(
                    {
                        "id": f"{md_file.name}::{chunk_index}",
                        "text": chunk,
                        "metadata": {"source": md_file.name, "chunk": chunk_index},
                    }
                )
        return self.upsert_texts(docs, replace=replace)


if __name__ == "__main__":
    import sys

    project_root = Path(__file__).resolve().parents[2]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    policies = (
        sys.argv[1] if len(sys.argv) > 1 else str(project_root / "data" / "policies")
    )
    store = VectorStore()
    if not store.is_connected:
        print("Pinecone not configured - cannot seed knowledge base")
        raise SystemExit(1)
    written = store.seed_from_directory(policies, replace=True)
    if not written:
        print("Seeding failed - the existing knowledge base was left as it was")
        raise SystemExit(1)
    print(f"Seeded {written} chunks from {policies} (namespace={NAMESPACE})")
