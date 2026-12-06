import { useEffect, useRef, useState } from "react";
import { apiClient, getStoredToken, subscribeRunEvents } from "../api/client";
import { BudgetApprovalModal } from "../components/BudgetApprovalModal";
import { KineticButton } from "../components/KineticButton";
import { LiveProgressPanel } from "../components/LiveProgressPanel";
import { VerdictCard } from "../components/VerdictCard";
import type {
  DimensionName,
  DimensionScore,
  EvidenceItem,
  RunEvent,
  StudentProfile,
  ValidateOutcome,
  Verdict,
  WhatIfOutcome,
  WhatIfSuggestion,
} from "../types/api";
import { animateHairlineDraw, animateMaskedReveal } from "../utils/motion";

interface ValidatePageProps {
  profile: StudentProfile;
  budgetCapUsd: number;
}

export function ValidatePage({ profile, budgetCapUsd }: ValidatePageProps) {
  const [ideaId, setIdeaId] = useState("idea_custom_1");
  const [ideaText, setIdeaText] = useState("");
  const [runId, setRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<string>("idle");
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [spentUsd, setSpentUsd] = useState<number>(0);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const [clarifyingQuestions, setClarifyingQuestions] = useState<string[]>([]);
  const [answers, setAnswers] = useState<Record<number, string>>({});
  const [approvalModal, setApprovalModal] = useState<{
    open: boolean;
    estimatedCostUsd: number;
    remainingBudgetUsd: number;
    reason: string;
  }>({
    open: false,
    estimatedCostUsd: 0,
    remainingBudgetUsd: budgetCapUsd,
    reason: "",
  });
  const [approvalBusy, setApprovalBusy] = useState(false);
  const [whatIfOutcome, setWhatIfOutcome] = useState<WhatIfOutcome | null>(null);
  const [whatIfBusy, setWhatIfBusy] = useState(false);
  const [challengingDim, setChallengingDim] = useState<DimensionName | null>(null);
  const [challengeNotice, setChallengeNotice] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [cacheHit, setCacheHit] = useState(false);
  const [savedIdeaUuid, setSavedIdeaUuid] = useState<string | null>(null);
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const [saveStatus, setSaveStatus] = useState<string | null>(null);
  const [saveBusy, setSaveBusy] = useState(false);
  const savedIdeaUuidRef = useRef<string | null>(null);
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const heroRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const cleanups = [
      animateMaskedReveal(heroRef.current),
      animateHairlineDraw(heroRef.current),
    ];
    return () => {
      for (const cleanup of cleanups) {
        cleanup();
      }
      unsubscribeRef.current?.();
    };
  }, []);

  async function persistIdeaVerdict(params: {
    ideaDbId: string | null;
    titleText: string;
    descriptionText: string;
    versionNum: number;
    verdictObj: Verdict;
    evidenceItems: EvidenceItem[];
  }) {
    if (!getStoredToken()) {
      setSaveStatus("Sign in from Builder Dossier and click Save to History.");
      return;
    }
    setSaveBusy(true);
    try {
      const saved = await apiClient.saveIdea({
        idea_id: params.ideaDbId,
        title: params.titleText,
        text: params.descriptionText,
        source: "own",
        version: params.versionNum,
        verdict: params.verdictObj,
        evidence: params.evidenceItems,
        profile,
      });
      savedIdeaUuidRef.current = saved.idea_id;
      setSavedIdeaUuid(saved.idea_id);
      setSavedVersion(saved.version);
      setSaveStatus(`Saved to History (v${saved.version})`);
    } catch (err) {
      setSaveStatus(
        err instanceof Error ? `Save failed: ${err.message}` : "Save to History failed.",
      );
    } finally {
      setSaveBusy(false);
    }
  }

  async function submitIdea(textToSubmit: string) {
    unsubscribeRef.current?.();
    setErrorMessage(null);
    setChallengeNotice(null);
    setWhatIfOutcome(null);
    setVerdict(null);
    setEvidence([]);
    setCacheHit(false);
    savedIdeaUuidRef.current = null;
    setSavedIdeaUuid(null);
    setSavedVersion(null);
    setSaveStatus(null);
    setClarifyingQuestions([]);
    setEvents([]);
    setSpentUsd(0);
    setRunStatus("running");

    const titleForSave = ideaId.trim() || textToSubmit.slice(0, 80) || "Untitled Idea";

    try {
      const started = await apiClient.startValidate({
        idea_id: ideaId.trim() || "idea_custom_1",
        idea_text: textToSubmit,
        profile,
        budget_cap_usd: budgetCapUsd,
        background: true,
      });

      const activeRunId = started.run_id;
      setRunId(activeRunId);

      if ("verdict" in started) {
        const outcome = started as ValidateOutcome;
        setRunStatus(outcome.status);
        setVerdict(outcome.verdict);
        setEvidence(outcome.evidence ?? []);
        setCacheHit(Boolean(outcome.cache_hit));
        setClarifyingQuestions(outcome.clarifying_questions);
        if (outcome.verdict) {
          await persistIdeaVerdict({
            ideaDbId: null,
            titleText: titleForSave,
            descriptionText: textToSubmit,
            versionNum: outcome.verdict.version,
            verdictObj: outcome.verdict,
            evidenceItems: outcome.evidence ?? [],
          });
        }
        return;
      }

      unsubscribeRef.current = subscribeRunEvents(activeRunId, async (ev) => {
        setEvents((prev) => [...prev, ev]);
        setSpentUsd(ev.spent_usd);

        if (ev.event_type === "approval_required") {
          setRunStatus("awaiting_approval");
          setApprovalModal({
            open: true,
            estimatedCostUsd: Number(ev.payload.estimated_cost_usd ?? 0),
            remainingBudgetUsd: Math.max(0, budgetCapUsd - ev.spent_usd),
            reason: String(
              ev.payload.reason ?? "Projected spend exceeds budget cap.",
            ),
          });
        } else if (ev.event_type === "approval_resolved") {
          setApprovalModal((prev) => ({ ...prev, open: false }));
          setRunStatus(ev.payload.approved ? "running" : "declined");
        } else if (ev.event_type === "completed" || ev.event_type === "error") {
          const summary = await apiClient.getRun(activeRunId);
          setRunStatus(summary.status);
          const result = summary.result as ValidateOutcome | null;
          if (result) {
            setVerdict(result.verdict);
            setEvidence(result.evidence ?? []);
            setCacheHit(Boolean(result.cache_hit));
            setClarifyingQuestions(result.clarifying_questions ?? []);
            if (result.error) {
              setErrorMessage(result.error);
            }
            if (result.verdict) {
              await persistIdeaVerdict({
                ideaDbId: null,
                titleText: titleForSave,
                descriptionText: textToSubmit,
                versionNum: result.verdict.version,
                verdictObj: result.verdict,
                evidenceItems: result.evidence ?? [],
              });
            }
          } else if (summary.error) {
            setErrorMessage(summary.error);
          }
        }
      });
    } catch (err) {
      setRunStatus("failed");
      setErrorMessage(err instanceof Error ? err.message : "Validation failed.");
    }
  }

  async function handleFormSubmit(event: React.FormEvent) {
    event.preventDefault();
    await submitIdea(ideaText);
  }

  async function handleClarificationSubmit(event: React.FormEvent) {
    event.preventDefault();
    const additions = clarifyingQuestions
      .map((q, idx) => `${q} ${answers[idx] ?? ""}`.trim())
      .join("\n");
    const combined = `${ideaText}\n${additions}`.trim();
    setIdeaText(combined);
    await submitIdea(combined);
  }

  async function handleApprovalDecision(approved: boolean) {
    if (!runId) {
      return;
    }
    setApprovalBusy(true);
    try {
      await apiClient.approveRun(runId, approved);
      setApprovalModal((prev) => ({ ...prev, open: false }));
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Approval failed.");
    } finally {
      setApprovalBusy(false);
    }
  }

  async function handleApplyWhatIf(suggestion: WhatIfSuggestion) {
    if (!verdict) {
      return;
    }
    setWhatIfBusy(true);
    setErrorMessage(null);
    try {
      const priorVerdict = verdict;
      const baseTitle =
        ideaId.trim() || ideaText.slice(0, 80) || "Untitled Idea";
      if (!savedIdeaUuidRef.current && getStoredToken()) {
        await persistIdeaVerdict({
          ideaDbId: null,
          titleText: baseTitle,
          descriptionText: ideaText,
          versionNum: priorVerdict.version,
          verdictObj: priorVerdict,
          evidenceItems: evidence,
        });
      }

      const outcome = await apiClient.runWhatIf(priorVerdict.idea_id, {
        idea_text: ideaText,
        prior_version: priorVerdict.version,
        prior_scores: priorVerdict.scores,
        prior_verdict: priorVerdict,
        profile,
        evidence,
        change: suggestion.change,
      });
      setWhatIfOutcome(outcome);
      setVerdict(outcome.verdict);
      await persistIdeaVerdict({
        ideaDbId: savedIdeaUuidRef.current ?? savedIdeaUuid,
        titleText: baseTitle,
        descriptionText: `${ideaText}\n[What-If v${outcome.version}: ${suggestion.change}]`.trim(),
        versionNum: outcome.version,
        verdictObj: outcome.verdict,
        evidenceItems: evidence,
      });
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "What-If re-run failed.",
      );
    } finally {
      setWhatIfBusy(false);
    }
  }

  async function handleChallengeDimension(dimScore: DimensionScore) {
    if (!verdict) {
      return;
    }
    setChallengingDim(dimScore.dimension);
    setChallengeNotice(null);
    try {
      const checkResp = await apiClient.checkClaims(
        [dimScore.reason],
        evidence,
        verdict,
      );
      if (!checkResp.passed) {
        const updatedScores = verdict.scores.map((s) =>
          s.dimension === dimScore.dimension
            ? {
                ...s,
                confidence: Math.max(0, Number((s.confidence - 0.1).toFixed(2))),
                reason: `[Challenged — unsupported citation] ${s.reason}`,
              }
            : s,
        );
        setVerdict({ ...verdict, scores: updatedScores });
        setChallengeNotice(
          `Critic flagged "${dimScore.dimension}" claim as unsupported and reduced confidence.`,
        );
      } else {
        setChallengeNotice(
          `Critic verified "${dimScore.dimension}" claim against cited evidence.`,
        );
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Challenge check failed.",
      );
    } finally {
      setChallengingDim(null);
    }
  }

  return (
    <div ref={heroRef} className="stack-md">
      <header className="hero-header">
        <p className="eyebrow">01 / VALIDATE DOSSIER</p>
        <h1 className="hero-title">
          <span className="reveal-mask">
            <span className="reveal-line">Evidence-Grounded</span>
          </span>
          <span className="reveal-mask">
            <span className="reveal-line">Go / No-Go Review</span>
          </span>
        </h1>
        <p className="hero-subtitle">
          Submit a candidate concept to execute parallel rubric scorers, hard gate
          checks, and Skeptic vs. Critic verification.
        </p>
        <hr className="hairline-rule hairline-draw" />
      </header>

      <section className="panel">
        <h2>Idea Brief (U5)</h2>
        <form onSubmit={handleFormSubmit} className="stack-sm">
          <label className="field">
            <span>Idea Identifier</span>
            <input
              type="text"
              value={ideaId}
              onChange={(e) => setIdeaId(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Idea Description</span>
            <textarea
              rows={4}
              value={ideaText}
              onChange={(e) => setIdeaText(e.target.value)}
              placeholder="Describe the problem, target user, and proposed technical solution..."
            />
          </label>
          <div>
            <KineticButton
              type="submit"
              label="Run Go / No-Go Validation"
              className="btn btn-primary"
              disabled={
                runStatus === "running" || runStatus === "awaiting_approval"
              }
            />
          </div>
        </form>
      </section>

      {clarifyingQuestions.length > 0 ? (
        <section className="panel panel-subtle">
          <h3>Clarifying Questions Needed</h3>
          <form onSubmit={handleClarificationSubmit} className="stack-sm">
            {clarifyingQuestions.map((question, idx) => (
              <label key={idx} className="field">
                <span>{question}</span>
                <input
                  type="text"
                  required
                  value={answers[idx] ?? ""}
                  onChange={(e) =>
                    setAnswers((prev) => ({ ...prev, [idx]: e.target.value }))
                  }
                />
              </label>
            ))}
            <div>
              <KineticButton
                type="submit"
                label="Submit Clarifications & Re-Validate"
                className="btn btn-primary"
              />
            </div>
          </form>
        </section>
      ) : null}

      <LiveProgressPanel
        runId={runId}
        status={runStatus}
        events={events}
        spentUsd={spentUsd}
      />

      {challengeNotice ? <p className="banner-info">{challengeNotice}</p> : null}
      {errorMessage ? <p className="banner-error">{errorMessage}</p> : null}

      {verdict ? (
        <section className="panel panel-subtle">
          <div className="section-header">
            <div className="badge-group">
              {cacheHit ? (
                <span className="badge badge-go">CACHE HIT · $0.00</span>
              ) : (
                <span className="mono muted-note">LIVE RUN</span>
              )}
              {saveStatus ? (
                <span className="mono muted-note">{saveStatus}</span>
              ) : null}
            </div>
            <KineticButton
              label={
                saveBusy
                  ? "Saving..."
                  : savedVersion !== null
                    ? `Saved to History (v${savedVersion})`
                    : "Save to History"
              }
              className="btn btn-secondary btn-sm"
              disabled={saveBusy}
              onClick={() => {
                const targetVerdict = whatIfOutcome?.verdict ?? verdict;
                const targetText = whatIfOutcome
                  ? `${ideaText}\n[What-If v${whatIfOutcome.version}]`.trim()
                  : ideaText;
                void persistIdeaVerdict({
                  ideaDbId: savedIdeaUuidRef.current ?? savedIdeaUuid,
                  titleText:
                    ideaId.trim() || ideaText.slice(0, 80) || "Untitled Idea",
                  descriptionText: targetText,
                  versionNum: targetVerdict.version,
                  verdictObj: targetVerdict,
                  evidenceItems: evidence,
                });
              }}
            />
          </div>
        </section>
      ) : null}

      {verdict ? (
        <VerdictCard
          verdict={verdict}
          evidence={evidence}
          whatIfOutcome={whatIfOutcome}
          whatIfBusy={whatIfBusy}
          challengingDimension={challengingDim}
          onApplyWhatIf={handleApplyWhatIf}
          onChallengeDimension={handleChallengeDimension}
        />
      ) : null}

      <BudgetApprovalModal
        open={approvalModal.open}
        runId={runId ?? ""}
        estimatedCostUsd={approvalModal.estimatedCostUsd}
        remainingBudgetUsd={approvalModal.remainingBudgetUsd}
        reason={approvalModal.reason}
        submitting={approvalBusy}
        onDecision={handleApprovalDecision}
      />
    </div>
  );
}
