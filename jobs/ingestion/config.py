"""Environment configuration for the M6i ingestion job."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Postgres, Qdrant, embedding, and target-count configuration."""

    database_url: str = ""
    qdrant_url: str = ""
    qdrant_collection: str = "idea_cards"
    embedding_model: str = "hash-384"
    target_card_count: int = 1500

    @classmethod
    def from_env(cls) -> Settings:
        """Read ingestion configuration from the process environment."""
        settings = cls(
            database_url=os.getenv("DATABASE_URL", "").strip(),
            qdrant_url=os.getenv("QDRANT_URL", "").strip(),
            qdrant_collection=os.getenv("QDRANT_COLLECTION", "idea_cards").strip(),
            embedding_model=os.getenv("EMBEDDING_MODEL", "hash-384").strip()
            or "hash-384",
            target_card_count=int(os.getenv("TARGET_CARD_COUNT", "1500")),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Reject invalid job configuration."""
        if not self.qdrant_collection:
            raise ValueError("QDRANT_COLLECTION must not be empty")
        if self.target_card_count <= 0:
            raise ValueError("TARGET_CARD_COUNT must be greater than zero")
