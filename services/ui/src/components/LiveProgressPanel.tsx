import type { RunEvent } from "../types/api";

interface LiveProgressPanelProps {
  runId: string | null;
  status: string;
  events: RunEvent[];
  spentUsd: number;
}

export function LiveProgressPanel({
  runId,
  status,
  events,
  spentUsd,
}: LiveProgressPanelProps) {
  if (!runId && events.length === 0) {
    return null;
  }

  const latestEvent = events[events.length - 1];

  return (
    <section className="panel" aria-label="Live Agent Progress">
      <div className="section-header">
        <div>
          <h3>Live Agent Progress</h3>
          <p className="muted-note">
            Run: <code>{runId}</code> · Status: <strong>{status}</strong>
            {latestEvent ? ` · Active: ${latestEvent.agent}` : ""}
          </p>
        </div>
        <div className="spend-pill">Spend: ${spentUsd.toFixed(4)}</div>
      </div>

      <ul className="event-feed">
        {events.map((ev, index) => (
          <li key={`${ev.ts}-${index}`} className={`event-item event-${ev.event_type}`}>
            <span className="event-badge">{ev.event_type}</span>
            <strong>{ev.agent}</strong>
            <span>{ev.step}</span>
            <span className="muted-note">${ev.spent_usd.toFixed(4)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
