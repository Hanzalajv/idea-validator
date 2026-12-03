import { useEffect, useRef } from "react";
import { KineticButton } from "./KineticButton";
import { animateModalIn } from "../utils/motion";

interface BudgetApprovalModalProps {
  open: boolean;
  runId: string;
  estimatedCostUsd: number;
  remainingBudgetUsd: number;
  reason: string;
  submitting?: boolean;
  onDecision: (approved: boolean) => void;
}

export function BudgetApprovalModal({
  open,
  runId,
  estimatedCostUsd,
  remainingBudgetUsd,
  reason,
  submitting = false,
  onDecision,
}: BudgetApprovalModalProps) {
  const backdropRef = useRef<HTMLDivElement | null>(null);
  const cardRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) {
      return;
    }
    return animateModalIn(backdropRef.current, cardRef.current);
  }, [open]);

  if (!open) {
    return null;
  }

  return (
    <div ref={backdropRef} className="modal-backdrop" role="presentation">
      <div
        ref={cardRef}
        className="modal-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="budget-approval-title"
      >
        <p className="eyebrow">HUMAN-IN-THE-LOOP GATE</p>
        <h2 id="budget-approval-title">Budget Approval Required (U4)</h2>
        <p className="muted-note">
          Run <code>{runId}</code> paused before executing an over-budget step.
        </p>

        <dl className="kv-list">
          <div>
            <dt>Estimated Step Cost</dt>
            <dd>${estimatedCostUsd.toFixed(4)}</dd>
          </div>
          <div>
            <dt>Remaining Budget</dt>
            <dd>${remainingBudgetUsd.toFixed(4)}</dd>
          </div>
        </dl>

        <p>{reason}</p>

        <div className="modal-actions">
          <KineticButton
            label="Decline"
            className="btn btn-danger"
            disabled={submitting}
            onClick={() => onDecision(false)}
          />
          <KineticButton
            label="Approve"
            className="btn btn-primary"
            disabled={submitting}
            onClick={() => onDecision(true)}
          />
        </div>
      </div>
    </div>
  );
}
