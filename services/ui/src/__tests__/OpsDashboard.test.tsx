import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OpsDashboard } from "../components/OpsDashboard";
import type { AgentOpsMetrics } from "../types/api";

const sampleMetrics: AgentOpsMetrics = {
  total_runs: 14,
  cost_per_verdict_avg: 0.0185,
  latency_ms_by_agent: {
    kb: 85.4,
    scorer: 412.0,
    critic: 34.2,
  },
  cache_hit_rate: 0.425,
  fallback_count: 2,
  approval_count: 3,
  blocked_injection_count: 1,
};

describe("OpsDashboard (M13)", () => {
  it("renders cost per verdict, latency per agent, cache hit rate, fallbacks, and blocked injections", () => {
    render(<OpsDashboard initialMetrics={sampleMetrics} />);

    expect(screen.getByText("14")).toBeInTheDocument();
    expect(screen.getByText("$0.0185")).toBeInTheDocument();
    expect(screen.getByText("42.5%")).toBeInTheDocument();
    expect(screen.getByText("2")).toBeInTheDocument();
    expect(screen.getByText("3")).toBeInTheDocument();
    expect(screen.getByText("1")).toBeInTheDocument();

    expect(screen.getByText("kb")).toBeInTheDocument();
    expect(screen.getByText("85.4 ms")).toBeInTheDocument();
    expect(screen.getByText("scorer")).toBeInTheDocument();
    expect(screen.getByText("412.0 ms")).toBeInTheDocument();
  });
});
