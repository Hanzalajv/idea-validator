import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { VerdictCard } from "../components/VerdictCard";
import type { Verdict } from "../types/api";

const insufficientVerdict: Verdict = {
  idea_id: "idea_sparse_1",
  version: 1,
  run_id: "run_sparse_1",
  verdict: "INSUFFICIENT_EVIDENCE",
  stability: "BORDERLINE",
  score: 0.0,
  confidence: 0.2,
  gates: {
    evidence: "fail",
    feasibility: "pass",
    risk: "pass",
    duplicate: "pass",
    details: {
      evidence: "Only 1 source across 1 platform retrieved (requires >= 3 across >= 2).",
    },
  },
  weights: {
    demand_pain: 25,
    competition: 20,
    differentiation: 20,
    feasibility: 15,
    risk: 15,
    learning: 5,
  },
  thresholds: { T_go: 70, T_no: 50, floor: 1.5, min_confidence: 0.5 },
  scores: [],
  weakest_dimension: null,
  what_would_make_go: [],
  sensitivity: { runs: 0, flipped: 0, flipped_by: [] },
  versions: { rubric: "v1" },
};

describe("InsufficientEvidence state (U10)", () => {
  it("renders missing evidence explanation and omits GO/NO-GO score recommendation", () => {
    render(<VerdictCard verdict={insufficientVerdict} />);

    const panel = screen.getByTestId("insufficient-evidence-panel");
    expect(panel).toBeInTheDocument();
    expect(screen.getByText("INSUFFICIENT_EVIDENCE")).toBeInTheDocument();
    expect(
      screen.getByText(/Only 1 source across 1 platform retrieved/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/\/ 100/)).not.toBeInTheDocument();
    expect(screen.queryByText("What Would Make This GO?")).not.toBeInTheDocument();
  });
});
