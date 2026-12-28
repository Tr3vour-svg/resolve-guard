"""Text embeddings through OpenRouter's OpenAI-compatible API (default: openai/text-embedding-3-small).

Used to embed the policy sections when building the Pinecone index, and each search query at run
time. Both must use the same model and dimensions, so they come from one place:
    EMBEDDING_MODEL       default openai/text-embedding-3-small
    EMBEDDING_DIMENSIONS  default 1536 (the model's native size)
Needs OPENROUTER_API_KEY.
"""

from __future__ import annotations

import os
from functools import lru_cache

import httpx

OPENROUTER_EMBEDDINGS_URL = "https://openrouter.ai/api/v1/embeddings"


def embedding_model() -> str:
    return os.getenv("EMBEDDING_MODEL", "openai/text-embedding-3-small")


def embedding_dimensions() -> int:
    return int(os.getenv("EMBEDDING_DIMENSIONS", "1536"))


def embed_texts(texts: list[str], batch_size: int = 64, timeout: float = 60) -> list[list[float]]:
    """Embed several texts; returns one vector per text, in order."""
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is needed for embeddings (set it in .env)")
    vectors: list[list[float]] = []
    with httpx.Client(timeout=timeout) as client:
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            resp = client.post(OPENROUTER_EMBEDDINGS_URL,
                               headers={"Authorization": f"Bearer {key}", "X-Title": "Resolve Guard"},
                               json={"model": embedding_model(), "input": batch, "dimensions": embedding_dimensions()})
            if resp.status_code != 200:
                raise RuntimeError(f"OpenRouter embeddings failed ({resp.status_code}): {resp.text[:300]}")
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            vectors.extend(d["embedding"] for d in data)
    if len(vectors) != len(texts) or any(len(v) != embedding_dimensions() for v in vectors):
        raise RuntimeError("OpenRouter returned the wrong number or size of embeddings")
    return vectors


@lru_cache(maxsize=512)
def embed_query(text: str) -> tuple[float, ...]:
    """Embed one search query. Cached, because agents often repeat a search."""
    return tuple(embed_texts([text])[0])
