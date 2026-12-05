import { useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
import { KineticButton } from "../components/KineticButton";
import type { DiscoverOutcome, StudentProfile } from "../types/api";
import {
  animateHairlineDraw,
  animateMaskedReveal,
  animateStaggerDossier,
} from "../utils/motion";

interface DiscoverPageProps {
  profile: StudentProfile;
  budgetCapUsd: number;
}

export function DiscoverPage({ profile, budgetCapUsd }: DiscoverPageProps) {
  const [query, setQuery] = useState("devtools");
  const [maxIdeas, setMaxIdeas] = useState(3);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<DiscoverOutcome | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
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
  }, [outcome]);

  async function handleDiscover(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setErrorMessage(null);
    try {
      const result = await apiClient.startDiscover({
        profile,
        query,
        max_ideas: maxIdeas,
        budget_cap_usd: budgetCapUsd,
        background: false,
      });
      if ("ranked_ideas" in result) {
        const outcomeResult = result as DiscoverOutcome;
        setOutcome(outcomeResult);
        if (outcomeResult.error) {
          setErrorMessage(outcomeResult.error);
        }
      } else {
        const summary = await apiClient.getRun(result.run_id);
        const outcomeResult = (summary.result as DiscoverOutcome | null) ?? null;
        setOutcome(outcomeResult);
        if (outcomeResult?.error) {
          setErrorMessage(outcomeResult.error);
        } else if (summary.error) {
          setErrorMessage(summary.error);
        }
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Discovery run failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div ref={scopeRef} className="stack-md">
      <header className="hero-header">
        <p className="eyebrow">02 / DISCOVER & DEBATE</p>
        <h1 className="hero-title">
          <span className="reveal-mask">
            <span className="reveal-line">Curated Niches &</span>
          </span>
          <span className="reveal-mask">
            <span className="reveal-line">Adversarial Triage</span>
          </span>
        </h1>
        <p className="hero-subtitle">
          Synthesize rising market gaps, challenge candidates across up to 3
          Skeptic vs. Critic rounds, and rank surviving ideas.
        </p>
        <hr className="hairline-rule hairline-draw" />
      </header>

      <section className="panel">
        <h2>Explore Domain (U2)</h2>
        <form onSubmit={handleDiscover} className="inline-form">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Topic or domain (e.g., ci/cd, rag evals)"
          />
          <input
            type="number"
            min={1}
            max={5}
            value={maxIdeas}
            onChange={(e) =>
              setMaxIdeas(Math.max(1, Math.min(5, Number(e.target.value) || 3)))
            }
            aria-label="Max ideas"
          />
          <KineticButton
            type="submit"
            label={busy ? "Discovering..." : "Discover Ideas"}
            className="btn btn-primary"
            disabled={busy}
          />
        </form>
      </section>

      {errorMessage ? <p className="banner-error">{errorMessage}</p> : null}

      {outcome ? (
        <>
          <section className="panel">
            <div className="section-header">
              <h3>Ranked Candidate Ideas</h3>
              {outcome.debate ? (
                <span className="mono muted-note">
                  ROUNDS: {outcome.debate.rounds_executed} · DROPPED:{" "}
                  {outcome.dropped_count ??
                    outcome.debate.dropped_count ??
                    outcome.debate.dropped_ideas.length}
                </span>
              ) : null}
            </div>

            {outcome.ranked_ideas.length === 0 ? (
              <p className="muted-note">No candidate ideas survived the debate filter.</p>
            ) : (
              <div>
                {outcome.ranked_ideas.map((item, idx) => (
                  <article
                    key={item.idea.idea_id}
                    className="discover-card dossier-stagger"
                  >
                    <div className="section-header">
                      <div>
                        <span className="mono muted-note">
                          0{idx + 1} / {item.idea.niche.toUpperCase()}
                        </span>
                        <h3>{item.idea.title}</h3>
                        <p className="muted-note">Target: {item.idea.target_user}</p>
                      </div>
                      <div className="badge-group">
                        {item.verdict ? (
                          <>
                            <span
                              className={`badge ${
                                item.verdict.verdict === "GO"
                                  ? "badge-go"
                                  : item.verdict.verdict === "PIVOT"
                                    ? "badge-pivot"
                                    : item.verdict.verdict === "NO-GO"
                                      ? "badge-nogo"
                                      : "badge-insufficient"
                              }`}
                            >
                              {item.verdict.verdict}
                            </span>
                            <span className="dim-score-pill">
                              {item.verdict.score.toFixed(1)} / 100
                            </span>
                          </>
                        ) : (
                          <span className="badge badge-insufficient">
                            {item.status}
                          </span>
                        )}
                      </div>
                    </div>
                    <p>{item.idea.summary}</p>
                    <p className="mono muted-note">{item.reason}</p>
                  </article>
                ))}
              </div>
            )}
          </section>

          {(() => {
            const rejected =
              outcome.dropped_candidates && outcome.dropped_candidates.length > 0
                ? outcome.dropped_candidates
                : outcome.debate?.dropped_candidates &&
                    outcome.debate.dropped_candidates.length > 0
                  ? outcome.debate.dropped_candidates
                  : (outcome.debate?.dropped_ideas ?? []).map((idea) => ({
                      idea_id: idea.idea_id,
                      title: idea.title,
                      summary: idea.summary,
                      description: idea.summary,
                      round: outcome.debate?.rounds_executed ?? 1,
                      reason: "Eliminated by Skeptic vs. Critic debate.",
                      evidence_ids: idea.evidence_ids,
                    }));
            if (rejected.length === 0) {
              return null;
            }
            return (
              <section className="panel" aria-label="Rejected by Debate Filter">
                <div className="section-header">
                  <h3>Rejected by Debate Filter</h3>
                  <span className="mono muted-note">
                    {rejected.length} ELIMINATED
                  </span>
                </div>
                <div className="stack-sm">
                  {rejected.map((item) => (
                    <article
                      key={item.idea_id}
                      className="discover-card dossier-stagger"
                    >
                      <div className="section-header">
                        <div>
                          <span className="mono muted-note">
                            ROUND {item.round} · {item.idea_id}
                          </span>
                          <h4>{item.title}</h4>
                        </div>
                        <span className="badge badge-nogo">REJECTED</span>
                      </div>
                      <p>{item.summary || item.description}</p>
                      <p className="muted-note">
                        <strong>Rejection Reason:</strong> {item.reason}
                      </p>
                      {item.evidence_ids.length > 0 ? (
                        <p className="mono muted-note">
                          Evidence: {item.evidence_ids.join(", ")}
                        </p>
                      ) : null}
                    </article>
                  ))}
                </div>
              </section>
            );
          })()}
        </>
      ) : null}
    </div>
  );
}
