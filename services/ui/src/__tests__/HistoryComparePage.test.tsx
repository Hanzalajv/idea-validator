import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as clientModule from "../api/client";
import { HistoryComparePage } from "../pages/HistoryComparePage";
import type { CompareResponse, IdeaListItem } from "../types/api";

const sampleIdeas: IdeaListItem[] = [
  {
    id: "11111111-aaaa-bbbb-cccc-000000000001",
    title: "Flaky CI Triage",
    source: "own",
    created_at: "2026-12-05T10:00:00Z",
    latest_version: {
      id: "ver-1",
      version: 2,
      text: "Focus on GitHub Actions Python tests.",
      created_at: "2026-12-05T10:05:00Z",
    },
    latest_verdict: {
      id: "vd-1",
      run_id: "run-1",
      verdict: "GO",
      stability: "STABLE",
      score: 79.5,
      confidence: 0.85,
      created_at: "2026-12-05T10:05:00Z",
    },
  },
  {
    id: "22222222-aaaa-bbbb-cccc-000000000002",
    title: "Flaky CI Triage",
    source: "generated",
    created_at: "2026-12-05T10:10:00Z",
    latest_version: {
      id: "ver-2",
      version: 1,
      text: "Slack notifications for build breaks.",
      created_at: "2026-12-05T10:10:00Z",
    },
    latest_verdict: {
      id: "vd-2",
      run_id: "run-2",
      verdict: "PIVOT",
      stability: "BORDERLINE",
      score: 64.0,
      confidence: 0.78,
      created_at: "2026-12-05T10:10:00Z",
    },
  },
];

const sampleComparison: CompareResponse = {
  a: {
    idea_id: sampleIdeas[0].id,
    title: "Flaky CI Triage",
    source: "own",
    latest_version: 2,
    latest_verdict: sampleIdeas[0].latest_verdict,
    dimension_scores: [],
  },
  b: {
    idea_id: sampleIdeas[1].id,
    title: "Flaky CI Triage",
    source: "generated",
    latest_version: 1,
    latest_verdict: sampleIdeas[1].latest_verdict,
    dimension_scores: [],
  },
};

describe("HistoryComparePage Compare dropdowns", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("populates readable dropdowns, auto-selects two distinct ideas, and guards duplicate selection", async () => {
    vi.spyOn(clientModule, "getStoredToken").mockReturnValue("mock-jwt");
    vi.spyOn(clientModule.apiClient, "listIdeas").mockResolvedValue(sampleIdeas);
    const compareSpy = vi
      .spyOn(clientModule.apiClient, "compareIdeas")
      .mockResolvedValue(sampleComparison);

    render(<HistoryComparePage />);

    const selectA = (await screen.findByLabelText("Idea A")) as HTMLSelectElement;
    const selectB = (await screen.findByLabelText("Idea B")) as HTMLSelectElement;

    await waitFor(() => {
      expect(selectA.value).toBe(sampleIdeas[0].id);
      expect(selectB.value).toBe(sampleIdeas[1].id);
    });

    expect(selectA.options[0].textContent).toContain("Flaky CI Triage");
    expect(selectA.options[0].textContent).toContain("v2");
    expect(selectA.options[0].textContent).toContain("GO (79.5)");
    expect(selectA.options[0].textContent).toContain("#111111");
    expect(selectA.options[1].textContent).toContain("#222222");

    const compareButton = screen.getByRole("button", { name: "Compare" });
    expect(compareButton).not.toBeDisabled();

    fireEvent.click(compareButton);
    await waitFor(() => {
      expect(compareSpy).toHaveBeenCalledWith(sampleIdeas[0].id, sampleIdeas[1].id);
    });

    fireEvent.change(selectB, { target: { value: sampleIdeas[0].id } });
    expect(compareButton).toBeDisabled();
    expect(
      screen.getByText(/Select two distinct ideas in Idea A and Idea B to compare/i),
    ).toBeInTheDocument();
  });

  it("disables Compare when fewer than two saved ideas exist", async () => {
    vi.spyOn(clientModule, "getStoredToken").mockReturnValue("mock-jwt");
    vi.spyOn(clientModule.apiClient, "listIdeas").mockResolvedValue([sampleIdeas[0]]);

    render(<HistoryComparePage />);

    await screen.findByText("Flaky CI Triage");
    expect(screen.getByRole("button", { name: "Compare" })).toBeDisabled();
  });
});
