import { useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { KineticButton } from "./KineticButton";
import type { AgentOpsMetrics, TraceRecord } from "../types/api";
import {
  animateHairlineDraw,
  animateMaskedReveal,
  animateStaggerDossier,
} from "../utils/motion";

interface OpsDashboardProps {
  initialMetrics?: AgentOpsMetrics | null;
  loadMetrics?: () => Promise<AgentOpsMetrics>;
  loadTrace?: (runId: string) => Promise<TraceRecord[]>;
}

export function OpsDashboard({
  initialMetrics = null,
  loadMetrics = () => apiClient.getMetrics(),
  loadTrace = (runId: string) => apiClient.getRunTrace(runId),
}: OpsDashboardProps) {
  const [metrics, setMetrics] = useState<AgentOpsMetrics | null>(initialMetrics);
  const [loading, setLoading] = useState<boolean>(initialMetrics === null);
  const [error, setError] = useState<string | null>(null);
  const [traceRunId, setTraceRunId] = useState("");
  const [traceRows, setTraceRows] = useState<TraceRecord[]>([]);
  const [traceError, setTraceError] = useState<string | null>(null);
  const scopeRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const cleanups = [
      animateMaskedReveal(scopeRef.current),
      animateHairlineDraw(scopeRef.current),
      animateStaggerDossier(scopeRef.current),
    ];
    return () => {
      for (const cleanup of cleanups) {
        cleanup();
      }
    };
  }, [metrics]);

  useEffect(() => {
    if (initialMetrics !== null) {
      setMetrics(initialMetrics);
      setLoading(false);
      return;
    }
    let cancelled = false;
    setLoading(true);
    loadMetrics()
      .then((data) => {
        if (!cancelled) {
          setMetrics(data);
          setError(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(
            err instanceof Error ? err.message : "Failed to load AgenticOps metrics.",
          );
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [initialMetrics]);

  async function handleFetchTrace(event: React.FormEvent) {
    event.preventDefault();
    if (!traceRunId.trim()) {
      return;
    }
    setTraceError(null);
    try {
      const records = await loadTrace(traceRunId.trim());
      setTraceRows(records);
    } catch (err) {
      setTraceRows([]);
      setTraceError(err instanceof Error ? err.message : "Trace lookup failed.");
    }
  }

  const maxLatency = metrics
    ? Math.max(1, ...Object.values(metrics.latency_ms_by_agent))
    : 1;

  return (
    <div ref={scopeRef} className="stack-md">
      <div className="hero-header">
        <p className="eyebrow">04 / AGENTICOPS TELEMETRY</p>
        <div className="section-header">
          <h1 className="hero-title">
            <span className="reveal-mask">
              <span className="reveal-line">Operational Telemetry</span>
            </span>
          </h1>
          <KineticButton
            label="Refresh Metrics"
            className="btn btn-secondary"
            onClick={() => {
              setLoading(true);
              loadMetrics()
                .then((data) => {
                  setMetrics(data);
                  setError(null);
                })
                .catch((err) => {
                  setError(err instanceof Error ? err.message : "Refresh failed.");
                })
                .finally(() => setLoading(false));
            }}
          />
        </div>
        <p className="hero-subtitle">
          Live observability across agent execution cost, latency per service, cache
          efficiency, fallback triggers, and guardrail blocks.
        </p>
      </div>

      {loading ? <p className="mono muted-note">Loading AgenticOps metrics...</p> : null}
      {error ? <p className="banner-error">{error}</p> : null}

      {metrics ? (
        <>
          <div className="kpi-strip">
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Total Runs</span>
              <strong className="kpi-value">{metrics.total_runs}</strong>
            </div>
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Avg Cost / Verdict</span>
              <strong className="kpi-value">
                ${metrics.cost_per_verdict_avg.toFixed(4)}
              </strong>
            </div>
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Cache Hit Rate</span>
              <strong className="kpi-value">
                {(metrics.cache_hit_rate * 100).toFixed(1)}%
              </strong>
            </div>
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Fallback Count</span>
              <strong className="kpi-value">{metrics.fallback_count}</strong>
            </div>
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Approvals</span>
              <strong className="kpi-value">{metrics.approval_count}</strong>
            </div>
            <div className="kpi-cell dossier-stagger">
              <span className="kpi-label">Blocked Injections</span>
              <strong className="kpi-value">
                {metrics.blocked_injection_count}
              </strong>
            </div>
          </div>

          <section className="panel dossier-stagger">
            <h3>Average Latency by Agent (ms)</h3>
            <table className="data-table">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Avg Latency</th>
                  <th>Distribution</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(metrics.latency_ms_by_agent).map(
                  ([agent, latency]) => {
                    const pct = Math.min(100, (latency / maxLatency) * 100);
                    return (
                      <tr key={agent}>
                        <td className="mono">{agent}</td>
                        <td className="mono">{latency.toFixed(1)} ms</td>
                        <td>
                          <div className="latency-bar-track">
                            <div
                              className="latency-bar-fill"
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        </td>
                      </tr>
                    );
                  },
                )}
              </tbody>
            </table>
          </section>
        </>
      ) : null}

      <hr className="hairline-rule hairline-draw" />

      <section className="panel dossier-stagger">
        <h3>Run Trace Timeline</h3>
        <form onSubmit={handleFetchTrace} className="inline-form">
          <input
            type="text"
            value={traceRunId}
            onChange={(e) => setTraceRunId(e.target.value)}
            placeholder="Enter run_id (e.g. run_20261204_001)"
          />
          <KineticButton type="submit" label="Load Trace" className="btn btn-primary" />
        </form>
        {traceError ? <p className="banner-error">{traceError}</p> : null}
        {traceRows.length > 0 ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Step</th>
                <th>Agent</th>
                <th>Kind</th>
                <th>Model / Tool</th>
                <th>Latency</th>
                <th>Cost</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {traceRows.map((row) => (
                <tr key={row.step_id}>
                  <td className="mono">{row.step_id}</td>
                  <td className="mono">{row.agent}</td>
                  <td className="mono">{row.kind}</td>
                  <td className="mono">{row.model ?? row.tool ?? "-"}</td>
                  <td className="mono">{row.latency_ms} ms</td>
                  <td className="mono">${row.cost_usd.toFixed(5)}</td>
                  <td className="mono">
                    {row.error ?? (row.cache_hit ? "cache_hit" : "ok")}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>
    </div>
  );
}
