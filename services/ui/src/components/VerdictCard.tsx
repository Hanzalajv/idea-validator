import { useEffect, useRef, useState } from "react";
import { KineticButton } from "./KineticButton";
import type {
  DimensionName,
  DimensionScore,
  EvidenceItem,
  Verdict,
  WhatIfOutcome,
  WhatIfSuggestion,
} from "../types/api";
import {
  animateDrawerIn,
  animateHairlineDraw,
  animateMaskedReveal,
  animateStaggerDossier,
} from "../utils/motion";

interface VerdictCardProps {
  verdict: Verdict;
  evidence?: EvidenceItem[];
  whatIfOutcome?: WhatIfOutcome | null;
  whatIfBusy?: boolean;
  challengingDimension?: DimensionName | null;
  onApplyWhatIf?: (suggestion: WhatIfSuggestion) => void;
  onChallengeDimension?: (score: DimensionScore) => void;
}

const DIMENSION_LABELS: Record<DimensionName, string> = {
  demand_pain: "Demand & Pain",
  competition: "Competition",
  differentiation: "Differentiation",
  feasibility: "Feasibility",
  risk: "Risk",
  learning: "Learning",
};

const GATE_LABELS: Array<{ key: keyof Verdict["gates"]; label: string }> = [
  { key: "evidence", label: "Evidence Gate" },
  { key: "feasibility", label: "Feasibility Gate" },
  { key: "risk", label: "Risk Gate" },
  { key: "duplicate", label: "Duplicate Gate" },
];

export function VerdictCard({
  verdict,
  evidence = [],
  whatIfOutcome = null,
  whatIfBusy = false,
  challengingDimension = null,
  onApplyWhatIf,
  onChallengeDimension,
}: VerdictCardProps) {
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  const dossierRef = useRef<HTMLElement | null>(null);
  const drawerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const cleanups = [
      animateMaskedReveal(dossierRef.current),
      animateHairlineDraw(dossierRef.current),
      animateStaggerDossier(dossierRef.current),
    ];
    return () => {
      for (const cleanup of cleanups) {
        cleanup();
      }
    };
  }, [verdict.run_id, verdict.version, verdict.verdict]);

  useEffect(() => {
    if (!selectedEvidenceId) {
      return;
    }
    return animateDrawerIn(drawerRef.current);
  }, [selectedEvidenceId]);

  const evidenceById = new Map<string, EvidenceItem>();
  for (const item of evidence) {
    evidenceById.set(item.evidence_id, item);
  }

  const selectedEvidence = selectedEvidenceId
    ? evidenceById.get(selectedEvidenceId) ?? null
    : null;

  // U10: Dedicated INSUFFICIENT_EVIDENCE state — never guess GO / NO-GO score
  if (verdict.verdict === "INSUFFICIENT_EVIDENCE") {
    const missingDetails = Object.entries(verdict.gates.details);
    return (
      <section
        ref={dossierRef}
        className="insufficient-panel"
        data-testid="insufficient-evidence-panel"
      >
        <div className="section-header">
          <div>
            <span className="badge badge-insufficient">INSUFFICIENT_EVIDENCE</span>
            <h2 className="verdict-headline">
              <span className="reveal-mask">
                <span className="reveal-line">Insufficient Evidence to Score</span>
              </span>
            </h2>
          </div>
          <span className="mono muted-note tabular">
            CONFIDENCE: {Math.round(verdict.confidence * 100)}%
          </span>
        </div>

        <hr className="hairline-rule hairline-draw" />

        <p>
          The validation pipeline abstained instead of guessing a GO or NO-GO
          verdict because required evidence thresholds were not met (minimum 3
          sources across 2 platforms and confidence &ge;{" "}
          {verdict.thresholds.min_confidence ?? 0.5}).
        </p>

        <div className="missing-thresholds dossier-stagger">
          <h3>Missing Evidence Thresholds</h3>
          <ul>
            {missingDetails.length > 0 ? (
              missingDetails.map(([gate, detail]) => (
                <li key={gate}>
                  <strong>{gate}:</strong> {detail}
                </li>
              ))
            ) : (
              <li>
                Fewer than 3 supporting evidence items or fewer than 2 distinct
                platforms were retrieved for this idea.
              </li>
            )}
          </ul>
        </div>
      </section>
    );
  }

  const verdictBadgeClass =
    verdict.verdict === "GO"
      ? "badge-go"
      : verdict.verdict === "PIVOT"
        ? "badge-pivot"
        : "badge-nogo";

  const stabilityBadgeClass =
    verdict.stability === "STABLE" ? "badge-stable" : "badge-borderline";

  return (
    <section
      ref={dossierRef}
      className="verdict-dossier"
      aria-label="Verdict Card"
    >
      <div className="verdict-header">
        <div>
          <div className="badge-group">
            <span className={`badge ${verdictBadgeClass}`}>{verdict.verdict}</span>
            <span className={`badge ${stabilityBadgeClass}`}>
              {verdict.stability}
            </span>
            {verdict.stability === "BORDERLINE" &&
            verdict.sensitivity.flipped_by.length > 0 ? (
              <span className="mono muted-note">
                Flipped by: {verdict.sensitivity.flipped_by.join(", ")}
              </span>
            ) : null}
          </div>
          <h2 className="verdict-headline">
            <span className="reveal-mask">
              <span className="reveal-line">Evaluation Dossier</span>
            </span>
          </h2>
        </div>

        <div className="score-summary">
          <div className="big-score tabular">{verdict.score.toFixed(1)} / 100</div>
          <div className="mono muted-note tabular">
            CONFIDENCE {Math.round(verdict.confidence * 100)}% · V{verdict.version}
          </div>
        </div>
      </div>

      {/* 4 Hard Gates */}
      <div className="gates-grid" aria-label="Hard Gates">
        {GATE_LABELS.map(({ key, label }) => {
          const state = verdict.gates[key] as "pass" | "fail";
          const detail = verdict.gates.details[key];
          return (
            <div key={key} className={`gate-box dossier-stagger gate-${state}`}>
              <div className="gate-top">
                <strong>{label}</strong>
                <span className={`gate-status-${state}`}>
                  {state.toUpperCase()}
                </span>
              </div>
              {detail ? <p className="muted-note">{detail}</p> : null}
            </div>
          );
        })}
      </div>

      {/* 6 Dimension Scores */}
      <div>
        <div className="section-header">
          <h3>Dimension Breakdown</h3>
          <span className="mono muted-note">0–5 RUBRIC SCALE</span>
        </div>
        <div className="dimension-list">
          {verdict.scores.map((dimScore) => {
            const weight = verdict.weights[dimScore.dimension] ?? 0;
            const fillPct = Math.max(0, Math.min(100, (dimScore.score / 5) * 100));
            return (
              <div key={dimScore.dimension} className="dimension-row dossier-stagger">
                <div className="dimension-main">
                  <div className="dimension-title">
                    <strong>{DIMENSION_LABELS[dimScore.dimension]}</strong>
                    <span className="weight-tag">Weight: {weight}%</span>
                    <span className="dim-score-pill">
                      {dimScore.score.toFixed(1)} / 5
                    </span>
                    <span className="mono muted-note tabular">
                      Conf: {Math.round(dimScore.confidence * 100)}%
                    </span>
                  </div>
                  <div className="progress-hairline">
                    <div
                      className="progress-hairline-fill"
                      style={{ width: `${fillPct}%` }}
                    />
                  </div>
                  <p className="dim-reason">{dimScore.reason}</p>
                  <div className="evidence-chips">
                    {dimScore.evidence_ids.length > 0 ? (
                      dimScore.evidence_ids.map((evId) => (
                        <button
                          key={evId}
                          type="button"
                          className={`evidence-link ${selectedEvidenceId === evId ? "active" : ""}`}
                          onClick={() =>
                            setSelectedEvidenceId(
                              selectedEvidenceId === evId ? null : evId,
                            )
                          }
                        >
                          {evId}
                        </button>
                      ))
                    ) : (
                      <span className="mono muted-note">No cited evidence</span>
                    )}
                  </div>
                </div>
                {onChallengeDimension ? (
                  <KineticButton
                    label={
                      challengingDimension === dimScore.dimension
                        ? "Checking..."
                        : "Challenge"
                    }
                    className="btn btn-secondary btn-sm"
                    disabled={challengingDimension === dimScore.dimension}
                    onClick={() => onChallengeDimension(dimScore)}
                  />
                ) : null}
              </div>
            );
          })}
        </div>
      </div>

      {/* Slide-over Right-Hand Evidence Drawer */}
      {selectedEvidenceId ? (
        <div
          className="evidence-drawer-backdrop"
          onClick={() => setSelectedEvidenceId(null)}
        >
          <div
            ref={drawerRef}
            className="evidence-drawer"
            role="region"
            aria-label="Evidence Drawer"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="section-header">
              <span className="mono">Evidence: {selectedEvidenceId}</span>
              <button
                type="button"
                className="chip-btn"
                onClick={() => setSelectedEvidenceId(null)}
              >
                Close
              </button>
            </div>
            <hr className="hairline-rule" />
            {selectedEvidence ? (
              <>
                <blockquote className="evidence-quote">
                  &ldquo;{selectedEvidence.quote}&rdquo;
                </blockquote>
                <p className="mono muted-note">
                  SOURCE: {selectedEvidence.source.toUpperCase()}
                </p>
                <a
                  href={selectedEvidence.url}
                  target="_blank"
                  rel="noreferrer"
                  className="mono"
                >
                  {selectedEvidence.url}
                </a>
              </>
            ) : (
              <p className="muted-note">
                Evidence ID <code>{selectedEvidenceId}</code> cited by scorer.
              </p>
            )}
          </div>
        </div>
      ) : null}

      {/* U7: What-If Improvement & Recompute v2 */}
      {(() => {
        const needsWhatIf =
          verdict.verdict === "PIVOT" ||
          verdict.verdict === "NO-GO" ||
          verdict.stability === "BORDERLINE" ||
          verdict.what_would_make_go.length > 0;
        if (!needsWhatIf) {
          return null;
        }
        const weakestDim: DimensionName =
          verdict.weakest_dimension ??
          verdict.scores.reduce(
            (lowest, cur) => (cur.score < lowest.score ? cur : lowest),
            verdict.scores[0],
          )?.dimension ??
          "demand_pain";
        const weakestLabel = DIMENSION_LABELS[weakestDim];
        const suggestions: WhatIfSuggestion[] =
          verdict.what_would_make_go.length > 0
            ? verdict.what_would_make_go
            : [
                {
                  change: `Improve ${weakestLabel} (${weakestDim}) with stronger evidence citations and scoped execution.`,
                  new_score: Math.min(100, Number((verdict.score + 8.0).toFixed(1))),
                  new_verdict: "GO",
                },
              ];

        return (
          <div className="whatif-section">
            <div className="section-header">
              <h3>What-If Improvement (U7)</h3>
              <span className="mono muted-note">
                WEAKEST: {weakestDim.toUpperCase()}
              </span>
            </div>
            <ul className="whatif-list">
              {suggestions.map((suggestion, idx) => (
                <li key={idx} className="whatif-item dossier-stagger">
                  <div>
                    <p>{suggestion.change}</p>
                    <span className="mono muted-note tabular">
                      PROJECTED: {suggestion.new_score.toFixed(1)}/100 (
                      {suggestion.new_verdict})
                    </span>
                  </div>
                  {onApplyWhatIf ? (
                    <KineticButton
                      label={
                        whatIfBusy
                          ? "Recomputing v2..."
                          : "Apply What-If (Recompute v2)"
                      }
                      className="btn btn-primary btn-sm"
                      disabled={whatIfBusy}
                      onClick={() => onApplyWhatIf(suggestion)}
                    />
                  ) : null}
                </li>
              ))}
            </ul>
          </div>
        );
      })()}

      {whatIfOutcome ? (
        <div className="whatif-diff-panel dossier-stagger">
          <p className="eyebrow">
            WHAT-IF VERSION {whatIfOutcome.version} · RE-RAN{" "}
            {whatIfOutcome.rerun_dimensions.join(", ").toUpperCase()}
          </p>
          <p>
            Updated Verdict: <strong>{whatIfOutcome.verdict.verdict}</strong> (
            {whatIfOutcome.verdict.score.toFixed(1)} / 100)
            {whatIfOutcome.score_diff !== null
              ? ` · Delta vs v${Math.max(1, whatIfOutcome.version - 1)}: ${
                  whatIfOutcome.score_diff >= 0 ? "+" : ""
                }${whatIfOutcome.score_diff.toFixed(1)}`
              : ""}
          </p>
        </div>
      ) : null}
    </section>
  );
}
