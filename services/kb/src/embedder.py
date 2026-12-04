"""Deterministic local dense embeddings for ingestion and search."""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from typing import Protocol


class Embedder(Protocol):
    """Interface shared by ingestion and query embedding implementations."""

    @property
    def dimension(self) -> int: ...

    def embed(self, text: str) -> list[float]: ...


class HashEmbedder:
    """384-dimensional signed feature hashing over word unigrams and n-grams."""

    def __init__(self, dimension: int = 384) -> None:
        if dimension <= 0:
            raise ValueError("Embedding dimension must be greater than zero")
        self._dimension = dimension

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed(self, text: str) -> list[float]:
        tokens = re.findall(r"\w+", text.casefold(), flags=re.UNICODE)
        vector = [0.0] * self._dimension
        features: list[str] = list(tokens)
        features.extend(f"{tokens[index]} {tokens[index + 1]}" for index in range(len(tokens) - 1))
        features.extend(
            f"{tokens[index]} {tokens[index + 1]} {tokens[index + 2]}"
            for index in range(len(tokens) - 2)
        )
        for feature in features:
            digest = hashlib.sha256(feature.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % self._dimension
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[bucket] += sign

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]

    def embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed a sequence while preserving the provided order."""
        return [self.embed(text) for text in texts]


def create_embedder(model_name: str = "hash-384") -> Embedder:
    """Create the local hash fallback or reject unsupported model names clearly."""
    normalized = model_name.casefold()
    if normalized in {"hash", "hash-384", "local-hash"}:
        return HashEmbedder()
    if normalized.startswith("hash-"):
        try:
            dimension = int(normalized.removeprefix("hash-"))
        except ValueError as exc:
            raise ValueError(f"Invalid hash embedding model name: {model_name}") from exc
        return HashEmbedder(dimension)
    raise ValueError(
        f"Unsupported EMBEDDING_MODEL {model_name!r}; use the deterministic hash fallback"
    )
