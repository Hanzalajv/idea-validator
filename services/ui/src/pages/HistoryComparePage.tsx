import { useEffect, useRef, useState } from "react";
import { apiClient } from "../api/client";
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
    setBusy(true);
    setErrorMessage(null);
    try {
      const items = await apiClient.listIdeas();
      setIdeas(items);
      if (items.length >= 2) {
        setIdeaA(items[0].id);
        setIdeaB(items[1].id);
      } else if (items.length === 1) {
        setIdeaA(items[0].id);
      }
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
    if (!ideaA || !ideaB) {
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
            label={busy ? "Loading..." : "Load My Ideas"}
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
          <input
            type="text"
            value={ideaA}
            onChange={(e) => setIdeaA(e.target.value)}
            placeholder="Idea A UUID"
          />
          <input
            type="text"
            value={ideaB}
            onChange={(e) => setIdeaB(e.target.value)}
            placeholder="Idea B UUID"
          />
          <KineticButton type="submit" label="Compare" className="btn btn-primary" />
        </form>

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
