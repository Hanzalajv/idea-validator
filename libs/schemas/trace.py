"""Pydantic v2 schema for structured AgentOps execution trace records."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class TraceRecord(BaseModel):
    """Single execution step trace emitted by an agent or service."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    step_id: int
    parent_step: int | None = None
    agent: str
    kind: Literal["tool_call", "llm_call", "decision"]
    tool: str | None = None
    input: str
    output: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    retries: int = 0
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: str
