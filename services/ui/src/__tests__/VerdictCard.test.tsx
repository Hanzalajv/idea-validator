import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { VerdictCard } from "../components/VerdictCard";
import type { EvidenceItem, Verdict } from "../types/api";

const sampleEvidence: EvidenceItem[] = [
  {
    evidence_id: "ev_hn_001",
    card_id: "card_hn_101",
    quote: "Teams lose 4+ hours weekly manually triaging flaky CI builds.",
    source: "hackernews",
    url: "https://news.ycombinator.com/item?id=401001",
    retrieved_at: "2026-12-04T00:00:00Z",
  },
  {
    evidence_id: "ev_gh_001",
    card_id: "card_gh_201",
    quote: "Unmaintained CI log classifier with 1.2k stars.",
    source: "github",
    url: "https://github.com/example/ci-log-classifier",
    retrieved_at: "2026-12-04T00:00:01Z",
  },
];

const borderlineVerdict: Verdict = {
  idea_id: "idea_ci_001",
  version: 1,
  run_id: "run_001",
  verdict: "GO",
  stability: "BORDERLINE",
  score: 70.5,
  confidence: 0.8,
  gates: {
    evidence: "pass",
    feasibility: "pass",
    risk: "pass",
    duplicate: "pass",
    details: {
      evidence: "4 sources across 2 platforms",
      feasibility: "Fits 8-week schedule",
      risk: "Manageable redaction controls",
      duplicate: "No exact duplicate found",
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
  scores: [
    {
      dimension: "demand_pain",
      score: 4.0,
      confidence: 0.84,
      evidence_ids: ["ev_hn_001"],
      features: { n_sources: 4 },
      reason: "Recurring CI flake triage pain.",
      rubric_version: "demand_pain@v1",
      model: "mock-scorer",
    },
    {
      dimension: "competition",
      score: 2.5,
      confidence: 0.76,
      evidence_ids: ["ev_gh_001"],
      features: { competitor_count: 6 },
      reason: "Existing PR summary bots compete.",
      rubric_version: "competition@v1",
      model: "mock-scorer",
    },
    {
      dimension: "differentiation",
      score: 3.5,
      confidence: 0.72,
      evidence_ids: ["ev_gh_001"],
      features: { gap_match_score: 0.71 },
      reason: "Cross-run flake clustering wedge.",
      rubric_version: "differentiation@v1",
      model: "mock-scorer",
    },
    {
      dimension: "feasibility",
      score: 4.0,
      confidence: 0.88,
      evidence_ids: ["ev_gh_001"],
      features: { estimated_weeks: 5 },
      reason: "Fits Python/FastAPI skills.",
      rubric_version: "feasibility@v1",
      model: "mock-scorer",
    },
    {
      dimension: "risk",
      score: 3.5,
      confidence: 0.74,
      evidence_ids: ["ev_hn_001"],
      features: { pii_sensitivity: 0.2 },
      reason: "Requires secret redaction.",
      rubric_version: "risk@v1",
      model: "mock-scorer",
    },
    {
      dimension: "learning",
      score: 4.0,
      confidence: 0.85,
      evidence_ids: ["ev_gh_001"],
      features: { new_skill_count: 2 },
      reason: "Strong MLOps and webhook practice.",
      rubric_version: "learning@v1",
      model: "mock-scorer",
    },
  ],
  weakest_dimension: "competition",
  what_would_make_go: [
    {
      change: "Narrow focus to Python monorepo flake clustering",
      new_score: 74.5,
      new_verdict: "GO",
    },
  ],
  sensitivity: {
    runs: 10,
    flipped: 3,
    flipped_by: ["competition", "differentiation"],
  },
  versions: { rubric: "v1", config: "v1" },
};

describe("VerdictCard", () => {
  it("renders GO verdict, BORDERLINE badge, 4 gates, 6 dimensions with clickable evidence, and What-If GO", async () => {
    const user = userEvent.setup();
    const onWhatIf = vi.fn();

    render(
      <VerdictCard
        verdict={borderlineVerdict}
        evidence={sampleEvidence}
        onApplyWhatIf={onWhatIf}
      />,
    );

    expect(screen.getByText("GO")).toBeInTheDocument();
    expect(screen.getByText("BORDERLINE")).toBeInTheDocument();
    expect(screen.getByText(/70\.5 \/ 100/)).toBeInTheDocument();

    // All 4 hard gates
    expect(screen.getByText("Evidence Gate")).toBeInTheDocument();
    expect(screen.getByText("Feasibility Gate")).toBeInTheDocument();
    expect(screen.getByText("Risk Gate")).toBeInTheDocument();
    expect(screen.getByText("Duplicate Gate")).toBeInTheDocument();

    // All 6 dimensions
    expect(screen.getByText("Demand & Pain")).toBeInTheDocument();
    expect(screen.getByText("Competition")).toBeInTheDocument();
    expect(screen.getByText("Differentiation")).toBeInTheDocument();
    expect(screen.getByText("Feasibility")).toBeInTheDocument();
    expect(screen.getByText("Risk")).toBeInTheDocument();
    expect(screen.getByText("Learning")).toBeInTheDocument();

    // Clickable evidence link opens quote/URL drawer
    const evButtons = screen.getAllByRole("button", { name: "ev_hn_001" });
    await user.click(evButtons[0]);
    expect(
      screen.getByText(/Teams lose 4\+ hours weekly manually triaging flaky CI builds\./),
    ).toBeInTheDocument();

    // What-If GO recommendation
    expect(
      screen.getByText("What-If Improvement (U7)"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Narrow focus to Python monorepo flake clustering"),
    ).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Apply What-If (Recompute v2)" }),
    );
    expect(onWhatIf).toHaveBeenCalledTimes(1);
  });

  it("renders What-If Improvement (U7) fallback using weakest_dimension for PIVOT/NO-GO verdicts", async () => {
    const user = userEvent.setup();
    const onWhatIf = vi.fn();
    const pivotVerdict: Verdict = {
      ...borderlineVerdict,
      verdict: "PIVOT",
      stability: "STABLE",
      score: 61.5,
      weakest_dimension: "demand_pain",
      what_would_make_go: [],
    };

    render(
      <VerdictCard
        verdict={pivotVerdict}
        evidence={sampleEvidence}
        whatIfOutcome={{
          run_id: "run_whatif_2",
          idea_id: "idea_ci_001",
          version: 2,
          rerun_dimensions: ["demand_pain"],
          verdict: {
            ...pivotVerdict,
            version: 2,
            verdict: "GO",
            score: 76.0,
          },
          score_diff: 14.5,
          verdict_changed: true,
        }}
        onApplyWhatIf={onWhatIf}
      />,
    );

    expect(screen.getByText("What-If Improvement (U7)")).toBeInTheDocument();
    expect(screen.getByText(/WEAKEST: DEMAND_PAIN/)).toBeInTheDocument();
    expect(
      screen.getByText(/WHAT-IF VERSION 2 · RE-RAN DEMAND_PAIN/),
    ).toBeInTheDocument();
    expect(screen.getByText(/Delta vs v1: \+14\.5/)).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Apply What-If (Recompute v2)" }),
    );
    expect(onWhatIf).toHaveBeenCalledTimes(1);
  });
});
