import { useEffect, useRef, useState } from "react";
import { apiClient, getStoredToken } from "../api/client";
import { KineticButton } from "../components/KineticButton";
import type {
  CompareResponse,
  IdeaListItem,
  IdeaVersionsResponse,
} from "../types/api";
import {
  animateHairlineDraw,
  animateMaskedReveal,
  animateStaggerDossier,
} from "../utils/motion";

export function HistoryComparePage() {
  const [ideas, setIdeas] = useState<IdeaListItem[]>([]);
  const [versions, setVersions] = useState<IdeaVersionsResponse | null>(null);
  const [ideaA, setIdeaA] = useState("");
  const [ideaB, setIdeaB] = useState("");
  const [comparison, setComparison] = useState<CompareResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const scopeRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (getStoredToken()) {
      void handleLoadIdeas();
    }
    // Load persisted user ideas automatically when opening Archive & Comparison
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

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
  }, [ideas, comparison]);

  async function handleLoadIdeas() {
    if (!getStoredToken()) {
      setErrorMessage(
        "Sign in from the Account & Constraints panel first to load your saved ideas.",
      );
      return;
    }
    setBusy(true);
    setErrorMessage(null);
    try {
      const items = await apiClient.listIdeas();
      setIdeas(items);
      const validIds = new Set(items.map((item) => item.id));
      const nextA = ideaA && validIds.has(ideaA) ? ideaA : items[0]?.id ?? "";
      setIdeaA(nextA);
      setIdeaB((prevB) => {
        if (prevB && validIds.has(prevB)) {
          return prevB;
        }
        const distinctSecond = items.find((item) => item.id !== nextA);
        return distinctSecond?.id ?? "";
      });
    } catch (err) {
      setErrorMessage(
        err instanceof Error
          ? err.message
          : "Failed to load saved ideas (sign in first).",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleLoadVersions(id: string) {
    if (!getStoredToken()) {
      setErrorMessage("Sign in from the Account & Constraints panel first.");
      return;
    }
    setErrorMessage(null);
    try {
      const data = await apiClient.getIdeaVersions(id);
      setVersions(data);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load versions.",
      );
    }
  }

  async function handleCompare(event: React.FormEvent) {
    event.preventDefault();
    if (ideas.length < 2 || !ideaA || !ideaB || ideaA === ideaB) {
      return;
    }
    if (!getStoredToken()) {
      setErrorMessage("Sign in from the Account & Constraints panel first.");
      return;
    }
    setErrorMessage(null);
    try {
      const data = await apiClient.compareIdeas(ideaA, ideaB);
      setComparison(data);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Comparison failed.");
    }
  }

  function formatIdeaOptionLabel(item: IdeaListItem): string {
    const versionLabel = item.latest_version
      ? `v${item.latest_version.version}`
      : "v0";
    const verdictLabel = item.latest_verdict
      ? `${item.latest_verdict.verdict} (${item.latest_verdict.score.toFixed(1)})`
      : "Pending";
    const hasDuplicateTitle =
      ideas.filter((candidate) => candidate.title === item.title).length > 1;
    return hasDuplicateTitle
      ? `${item.title} · ${versionLabel} · ${verdictLabel} · #${item.id.slice(0, 6)}`
      : `${item.title} · ${versionLabel} · ${verdictLabel}`;
  }

  const sameIdeaSelected = Boolean(ideaA) && Boolean(ideaB) && ideaA === ideaB;
  const canCompare =
    ideas.length >= 2 && Boolean(ideaA) && Boolean(ideaB) && !sameIdeaSelected;

  return (
    <div ref={scopeRef} className="stack-md">
      <header className="hero-header">
        <p className="eyebrow">03 / ARCHIVE & COMPARISON</p>
        <h1 className="hero-title">
          <span className="reveal-mask">
            <span className="reveal-line">Version Ledger &</span>
          </span>
          <span className="reveal-mask">
            <span className="reveal-line">Dimension Matrix</span>
          </span>
        </h1>
        <p className="hero-subtitle">
          Inspect historical iterations and compare two validated concepts side by
          side across all 6 rubric dimensions.
        </p>
        <hr className="hairline-rule hairline-draw" />
      </header>

      <section className="panel">
        <div className="section-header">
          <h2>Saved Ideas (U9)</h2>
          <KineticButton
            label={busy ? "Refreshing..." : "Refresh Ideas"}
            className="btn btn-primary"
            disabled={busy}
            onClick={handleLoadIdeas}
          />
        </div>

        {errorMessage ? <p className="banner-error">{errorMessage}</p> : null}

        {ideas.length > 0 ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Title</th>
                <th>Source</th>
                <th>Latest Version</th>
                <th>Latest Verdict</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {ideas.map((item) => (
                <tr key={item.id}>
                  <td>{item.title}</td>
                  <td className="mono">{item.source}</td>
                  <td className="mono">
                    {item.latest_version ? `v${item.latest_version.version}` : "-"}
                  </td>
                  <td className="mono">
                    {item.latest_verdict
                      ? `${item.latest_verdict.verdict} (${item.latest_verdict.score.toFixed(1)})`
                      : "Pending"}
                  </td>
                  <td>
                    <KineticButton
                      label="Versions"
                      className="btn btn-secondary btn-sm"
                      onClick={() => handleLoadVersions(item.id)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </section>

      {versions ? (
        <section className="panel dossier-stagger">
          <h3>Version History: {versions.title}</h3>
          <div className="stack-sm">
            {versions.versions.map((ver) => (
              <div key={ver.id} className="discover-card">
                <strong className="mono">VERSION {ver.version}</strong>
                <p>{ver.text}</p>
                <p className="mono muted-note">
                  Verdicts:{" "}
                  {ver.verdicts.length > 0
                    ? ver.verdicts
                        .map(
                          (v) =>
                            `${v.verdict} (${v.score.toFixed(1)}, ${v.stability})`,
                        )
                        .join(" | ")
                    : "None"}
                </p>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section className="panel">
        <h3>Compare Two Ideas Side-by-Side</h3>
        <form onSubmit={handleCompare} className="inline-form">
          <label className="field compare-select-field">
            <span>Idea A</span>
            <select
              aria-label="Idea A"
              value={ideaA}
              disabled={ideas.length === 0}
              onChange={(e) => setIdeaA(e.target.value)}
            >
              {ideas.length === 0 ? (
                <option value="">Load saved ideas first</option>
              ) : (
                ideas.map((item) => (
                  <option key={item.id} value={item.id}>
                    {formatIdeaOptionLabel(item)}
                  </option>
                ))
              )}
            </select>
          </label>
          <label className="field compare-select-field">
            <span>Idea B</span>
            <select
              aria-label="Idea B"
              value={ideaB}
              disabled={ideas.length === 0}
              onChange={(e) => setIdeaB(e.target.value)}
            >
              {ideas.length === 0 ? (
                <option value="">Load saved ideas first</option>
              ) : (
                ideas.map((item) => (
                  <option key={item.id} value={item.id}>
                    {formatIdeaOptionLabel(item)}
                  </option>
                ))
              )}
            </select>
          </label>
          <KineticButton
            type="submit"
            label="Compare"
            className="btn btn-primary"
            disabled={!canCompare}
          />
        </form>
        {ideas.length < 2 ? (
          <p className="muted-note">
            Save at least two validated ideas to enable side-by-side comparison.
          </p>
        ) : sameIdeaSelected ? (
          <p className="muted-note">
            Select two distinct ideas in Idea A and Idea B to compare.
          </p>
        ) : null}

        {comparison ? (
          <table className="data-table">
            <thead>
              <tr>
                <th>Dimension</th>
                <th>{comparison.a.title}</th>
                <th>{comparison.b.title}</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <strong>Overall Verdict</strong>
                </td>
                <td className="mono">
                  {comparison.a.latest_verdict
                    ? `${comparison.a.latest_verdict.verdict} (${comparison.a.latest_verdict.score.toFixed(1)})`
                    : "-"}
                </td>
                <td className="mono">
                  {comparison.b.latest_verdict
                    ? `${comparison.b.latest_verdict.verdict} (${comparison.b.latest_verdict.score.toFixed(1)})`
                    : "-"}
                </td>
              </tr>
              {comparison.a.dimension_scores.map((dimA, idx) => {
                const dimB = comparison.b.dimension_scores[idx];
                return (
                  <tr key={dimA.dimension}>
                    <td className="mono">{dimA.dimension}</td>
                    <td className="mono">{dimA.score.toFixed(1)} / 5</td>
                    <td className="mono">
                      {dimB ? `${dimB.score.toFixed(1)} / 5` : "-"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        ) : null}
      </section>
    </div>
  );
}
