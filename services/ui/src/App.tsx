import { useState } from "react";
import { AuthProfilePanel } from "./components/AuthProfilePanel";
import { DiscoverPage } from "./pages/DiscoverPage";
import { HistoryComparePage } from "./pages/HistoryComparePage";
import { OpsPage } from "./pages/OpsPage";
import { ValidatePage } from "./pages/ValidatePage";
import type { StudentProfile } from "./types/api";

type RouteTab = "validate" | "discover" | "history" | "ops";

const NAV_ITEMS: Array<{ id: RouteTab; label: string }> = [
  { id: "validate", label: "01 / VALIDATE" },
  { id: "discover", label: "02 / DISCOVER" },
  { id: "history", label: "03 / HISTORY" },
  { id: "ops", label: "04 / AGENTOPS" },
];

function initialTabFromPath(): RouteTab {
  if (typeof window !== "undefined" && window.location.pathname === "/ops") {
    return "ops";
  }
  return "validate";
}

export function App() {
  const [activeTab, setActiveTab] = useState<RouteTab>(initialTabFromPath);
  const [budgetCapUsd, setBudgetCapUsd] = useState<number>(0.5);
  const [profile, setProfile] = useState<StudentProfile>({
    user_id: "local_builder",
    skills: ["python", "fastapi", "react", "typescript"],
    weeks_available: 8,
    hours_per_week: 15,
    team_size: 2,
    compute: "laptop",
    goal: "startup",
    interests: ["devtools", "ai-agents"],
  });

  function navigateTab(tab: RouteTab) {
    setActiveTab(tab);
    const targetPath = tab === "ops" ? "/ops" : "/";
    if (typeof window !== "undefined" && window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  }

  function scrollToProfile() {
    const el = document.getElementById("builder-profile-panel");
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand-wordmark">
            <span>Idea Validator</span>
            <span className="brand-tag">GO / NO-GO</span>
          </div>

          <nav className="nav-tabs" aria-label="Main Navigation">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`nav-btn ${activeTab === item.id ? "active" : ""}`}
                onClick={() => navigateTab(item.id)}
              >
                <span className="roll-label" data-label={item.label}>
                  <span className="roll-label-text">{item.label}</span>
                </span>
              </button>
            ))}
          </nav>

          <div className="topbar-actions">
            <button
              type="button"
              className="chip-btn"
              onClick={scrollToProfile}
            >
              Profile · ${budgetCapUsd.toFixed(2)}
            </button>
          </div>
        </div>
      </header>

      <div className="app-shell">
        <div className="mobile-nav" aria-label="Mobile Navigation">
          {NAV_ITEMS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-btn ${activeTab === item.id ? "active" : ""}`}
              onClick={() => navigateTab(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>

        <div className="editorial-grid">
          <div className="editorial-aside">
            <AuthProfilePanel
              profile={profile}
              budgetCapUsd={budgetCapUsd}
              onProfileChange={setProfile}
              onBudgetCapChange={setBudgetCapUsd}
            />
          </div>

          <main className="editorial-main">
            {activeTab === "validate" ? (
              <ValidatePage profile={profile} budgetCapUsd={budgetCapUsd} />
            ) : null}
            {activeTab === "discover" ? (
              <DiscoverPage profile={profile} budgetCapUsd={budgetCapUsd} />
            ) : null}
            {activeTab === "history" ? <HistoryComparePage /> : null}
            {activeTab === "ops" ? <OpsPage /> : null}
          </main>
        </div>
      </div>
    </>
  );
}

export default App;
