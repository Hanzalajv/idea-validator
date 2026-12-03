import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { BudgetApprovalModal } from "../components/BudgetApprovalModal";

describe("BudgetApprovalModal (U4)", () => {
  it("renders estimated cost and reason and fires Approve / Decline decisions", async () => {
    const user = userEvent.setup();
    const onDecision = vi.fn();

    render(
      <BudgetApprovalModal
        open={true}
        runId="run_budget_99"
        estimatedCostUsd={0.03}
        remainingBudgetUsd={0.01}
        reason="Projected spend ($0.0400) exceeds budget cap ($0.0200)."
        onDecision={onDecision}
      />,
    );

    expect(screen.getByText("Budget Approval Required (U4)")).toBeInTheDocument();
    expect(screen.getByText("$0.0300")).toBeInTheDocument();
    expect(
      screen.getByText(/Projected spend \(\$0\.0400\) exceeds budget cap/),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve" }));
    expect(onDecision).toHaveBeenNthCalledWith(1, true);

    await user.click(screen.getByRole("button", { name: "Decline" }));
    expect(onDecision).toHaveBeenNthCalledWith(2, false);
  });
});
