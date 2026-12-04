"""Environment configuration for Module M7 (Niche Analyst)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv(override=False)


@dataclass(frozen=True)
class Settings:
    """Database, Qdrant, and niche-analysis settings."""

    database_url: str = ""
    qdrant_url: str = ""
    qdrant_collection: str = "idea_cards"
    kb_url: str = ""
    min_niche_cards: int = 3

    @classmethod
    def from_env(cls) -> Settings:
        """Read M7 configuration from the process environment."""
        settings = cls(
            database_url=os.getenv("DATABASE_URL", "").strip(),
            qdrant_url=os.getenv("QDRANT_URL", "").strip(),
            qdrant_collection=os.getenv("QDRANT_COLLECTION", "idea_cards").strip(),
            kb_url=os.getenv("KB_URL", "").strip(),
            min_niche_cards=int(os.getenv("MIN_NICHE_CARDS", "3")),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Reject invalid local configuration values."""
        if not self.qdrant_collection:
            raise ValueError("QDRANT_COLLECTION must not be empty")
        if self.min_niche_cards <= 0:
            raise ValueError("MIN_NICHE_CARDS must be greater than zero")
