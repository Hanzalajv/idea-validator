"""In-memory run state store, SSE event bus, and U4 budget approval gate."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

EventType = Literal[
    "step_started",
    "tool_call",
    "approval_required",
    "approval_resolved",
    "completed",
    "error",
]
RunMode = Literal["validate", "discover", "whatif"]
RunStatus = Literal[
    "running",
    "awaiting_approval",
    "completed",
    "declined",
    "failed",
    "needs_clarification",
    "rejected",
]


class RunEvent(BaseModel):
    """Structured SSE event emitted during an orchestrator run."""

    event_type: EventType
    run_id: str
    agent: str
    step: str
    spent_usd: float
    payload: dict[str, Any]
    ts: str


@dataclass
class RunState:
    """Mutable state for an active or completed orchestrator run."""

    run_id: str
    mode: RunMode
    budget_cap_usd: float
    status: RunStatus = "running"
    spent_usd: float = 0.0
    step_counter: int = 0
    events: list[RunEvent] = field(default_factory=list)
    pending_approval: dict[str, Any] | None = None
    approval_decision: bool | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    _approval_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    _subscribers: list[asyncio.Queue[RunEvent | None]] = field(
        default_factory=list, repr=False
    )

    def to_summary(self) -> dict[str, Any]:
        """Serialize run state for GET /runs/{run_id}."""
        return {
            "run_id": self.run_id,
            "mode": self.mode,
            "status": self.status,
            "spent_usd": round(self.spent_usd, 6),
            "budget_cap_usd": self.budget_cap_usd,
            "pending_approval": self.pending_approval,
            "events_count": len(self.events),
            "events": [ev.model_dump(mode="json") for ev in self.events],
            "result": self.result,
            "error": self.error,
        }


class RunNotFoundError(KeyError):
    """Raised when querying or approving an unknown run_id."""


class RunManager:
    """Manages active runs, SSE event broadcasting, and U4 human approvals."""

    def __init__(self) -> None:
        self._runs: dict[str, RunState] = {}

    def create_run(
        self,
        *,
        run_id: str,
        mode: RunMode,
        budget_cap_usd: float,
    ) -> RunState:
        """Register and return a new RunState."""
        state = RunState(run_id=run_id, mode=mode, budget_cap_usd=budget_cap_usd)
        self._runs[run_id] = state
        return state

    def get_run(self, run_id: str) -> RunState:
        """Retrieve a RunState or raise RunNotFoundError."""
        state = self._runs.get(run_id)
        if state is None:
            raise RunNotFoundError(f"Run '{run_id}' not found.")
        return state

    def next_step_id(self, run_id: str) -> int:
        """Return monotonically increasing step_id for tracing."""
        state = self.get_run(run_id)
        state.step_counter += 1
        return state.step_counter

    def add_spend(self, run_id: str, amount_usd: float) -> float:
        """Accumulate USD spend on the run and return updated total."""
        state = self.get_run(run_id)
        state.spent_usd = round(state.spent_usd + amount_usd, 8)
        return state.spent_usd

    def emit_event(
        self,
        run_id: str,
        event_type: EventType,
        *,
        agent: str,
        step: str,
        payload: dict[str, Any] | None = None,
    ) -> RunEvent:
        """Record an event on the run and notify all active SSE subscribers."""
        state = self.get_run(run_id)
        event = RunEvent(
            event_type=event_type,
            run_id=run_id,
            agent=agent,
            step=step,
            spent_usd=round(state.spent_usd, 6),
            payload=payload or {},
            ts=datetime.now(UTC).isoformat(),
        )
        state.events.append(event)
        for queue in state._subscribers:
            queue.put_nowait(event)
        return event

    async def require_approval(
        self,
        run_id: str,
        *,
        agent: str,
        step: str,
        estimated_cost_usd: float,
        reason: str,
        timeout_seconds: float = 300.0,
    ) -> bool:
        """Pause run on an asyncio.Event until /approve resolves or times out."""
        state = self.get_run(run_id)
        state.status = "awaiting_approval"
        state.approval_decision = None
        state._approval_event.clear()
        state.pending_approval = {
            "step": step,
            "estimated_cost_usd": estimated_cost_usd,
            "reason": reason,
        }
        self.emit_event(
            run_id,
            "approval_required",
            agent=agent,
            step=step,
            payload={
                "estimated_cost_usd": estimated_cost_usd,
                "reason": reason,
            },
        )

        try:
            await asyncio.wait_for(
                state._approval_event.wait(), timeout=timeout_seconds
            )
            approved = bool(state.approval_decision)
        except TimeoutError:
            approved = False

        state.pending_approval = None
        state.status = "running" if approved else "declined"
        self.emit_event(
            run_id,
            "approval_resolved",
            agent=agent,
            step=step,
            payload={"approved": approved},
        )
        return approved

    def resolve_approval(self, run_id: str, *, approved: bool) -> RunState:
        """Resolve a pending approval gate and wake the waiting workflow."""
        state = self.get_run(run_id)
        state.approval_decision = approved
        state._approval_event.set()
        return state

    def finish_run(
        self,
        run_id: str,
        *,
        status: RunStatus,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> RunState:
        """Finalize run state, emit terminal SSE event, and close stream queues."""
        state = self.get_run(run_id)
        state.status = status
        state.result = result
        state.error = error
        terminal_type: EventType = "error" if status in {"failed", "rejected"} else "completed"
        self.emit_event(
            run_id,
            terminal_type,
            agent="orchestrator",
            step="finish",
            payload={"status": status, "error": error},
        )
        for queue in state._subscribers:
            queue.put_nowait(None)
        return state

    async def stream_events(self, run_id: str) -> AsyncIterator[str]:
        """Yield Server-Sent Event formatted lines for a run."""
        state = self.get_run(run_id)
        queue: asyncio.Queue[RunEvent | None] = asyncio.Queue()
        state._subscribers.append(queue)
        try:
            for existing in list(state.events):
                yield f"event: {existing.event_type}\ndata: {existing.model_dump_json()}\n\n"

            if state.status in {
                "completed",
                "declined",
                "failed",
                "needs_clarification",
                "rejected",
            }:
                return

            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"event: {item.event_type}\ndata: {item.model_dump_json()}\n\n"
        finally:
            if queue in state._subscribers:
                state._subscribers.remove(queue)
