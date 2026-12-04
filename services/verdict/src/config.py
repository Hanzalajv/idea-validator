"""Environment configuration for Module M11 (Verdict Engine)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv(override=False)


def _float_env(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return float(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number") from exc


def _int_env(name: str, default: int) -> int:
    raw_value = os.getenv(name)
    if raw_value is None:
        return default
    try:
        return int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    agentops_url: str
    t_go: float = 70.0
    t_no: float = 50.0
    score_floor: float = 1.5
    min_confidence: float = 0.5
    min_evidence_sources: int = 3
    min_platforms: int = 2
    risk_floor: float = 2.0
    feasibility_floor: float = 2.0
    demand_floor: float = 2.0
    threshold_overrides: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> Settings:
        """Load verdict thresholds and the AgentOps URL from the environment."""
        values = {
            "T_go": _float_env("VERDICT_T_GO", 70.0),
            "T_no": _float_env("VERDICT_T_NO", 50.0),
            "floor": _float_env("VERDICT_SCORE_FLOOR", 1.5),
            "min_confidence": _float_env("VERDICT_MIN_CONFIDENCE", 0.5),
            "min_evidence_sources": float(_int_env("VERDICT_MIN_EVIDENCE_SOURCES", 3)),
            "min_platforms": float(_int_env("VERDICT_MIN_PLATFORMS", 2)),
            "risk_floor": _float_env("VERDICT_RISK_FLOOR", 2.0),
            "feasibility_floor": _float_env("VERDICT_FEASIBILITY_FLOOR", 2.0),
            "demand_floor": _float_env("VERDICT_DEMAND_FLOOR", 2.0),
        }
        env_names = {
            "T_go": "VERDICT_T_GO",
            "T_no": "VERDICT_T_NO",
            "floor": "VERDICT_SCORE_FLOOR",
            "min_confidence": "VERDICT_MIN_CONFIDENCE",
            "min_evidence_sources": "VERDICT_MIN_EVIDENCE_SOURCES",
            "min_platforms": "VERDICT_MIN_PLATFORMS",
            "risk_floor": "VERDICT_RISK_FLOOR",
            "feasibility_floor": "VERDICT_FEASIBILITY_FLOOR",
            "demand_floor": "VERDICT_DEMAND_FLOOR",
        }
        settings = cls(
            agentops_url=os.getenv("AGENTOPS_URL", "").strip(),
            t_go=values["T_go"],
            t_no=values["T_no"],
            score_floor=values["floor"],
            min_confidence=values["min_confidence"],
            min_evidence_sources=int(values["min_evidence_sources"]),
            min_platforms=int(values["min_platforms"]),
            risk_floor=values["risk_floor"],
            feasibility_floor=values["feasibility_floor"],
            demand_floor=values["demand_floor"],
            threshold_overrides={
                key: value for key, value in values.items() if os.getenv(env_names[key]) is not None
            },
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        """Reject invalid policy thresholds rather than silently accepting them."""
        if not 0.0 <= self.t_no < self.t_go <= 100.0:
            raise ValueError("Verdict thresholds must satisfy 0 <= T_no < T_go <= 100")
        if not 0.0 <= self.score_floor <= 5.0:
            raise ValueError("VERDICT_SCORE_FLOOR must be between 0 and 5")
        if not 0.0 <= self.min_confidence <= 1.0:
            raise ValueError("VERDICT_MIN_CONFIDENCE must be between 0 and 1")
        if self.min_evidence_sources < 1 or self.min_platforms < 1:
            raise ValueError("Evidence and platform minimums must be positive")
        for name, value in (
            ("VERDICT_RISK_FLOOR", self.risk_floor),
            ("VERDICT_FEASIBILITY_FLOOR", self.feasibility_floor),
            ("VERDICT_DEMAND_FLOOR", self.demand_floor),
        ):
            if not 0.0 <= value <= 5.0:
                raise ValueError(f"{name} must be between 0 and 5")
