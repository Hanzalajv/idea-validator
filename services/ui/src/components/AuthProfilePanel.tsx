import { useEffect, useState } from "react";
import {
  apiClient,
  clearStoredAuth,
  getStoredToken,
  getStoredUserId,
  storeAuth,
} from "../api/client";
import { KineticButton } from "./KineticButton";
import type { ComputeTier, ProjectGoal, StudentProfile } from "../types/api";

interface AuthProfilePanelProps {
  profile: StudentProfile;
  budgetCapUsd: number;
  onProfileChange: (profile: StudentProfile) => void;
  onBudgetCapChange: (budget: number) => void;
}

export function AuthProfilePanel({
  profile,
  budgetCapUsd,
  onProfileChange,
  onBudgetCapChange,
}: AuthProfilePanelProps) {
  const [authMode, setAuthMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [userId, setUserId] = useState<string | null>(() => getStoredUserId());
  const [isAuthed, setIsAuthed] = useState<boolean>(() => Boolean(getStoredToken()));
  const [skillsText, setSkillsText] = useState(profile.skills.join(", "));
  const [interestsText, setInterestsText] = useState(profile.interests.join(", "));
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSkillsText(profile.skills.join(", "));
    setInterestsText(profile.interests.join(", "));
  }, [profile]);

  useEffect(() => {
    const syncAuth = () => {
      const token = getStoredToken();
      setIsAuthed(Boolean(token));
      setUserId(getStoredUserId());
    };
    window.addEventListener("idea-validator-auth-changed", syncAuth);
    return () => window.removeEventListener("idea-validator-auth-changed", syncAuth);
  }, []);

  async function handleAuthSubmit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const auth =
        authMode === "register"
          ? await apiClient.register(email, password)
          : await apiClient.login(email, password);
      storeAuth(auth);
      setUserId(auth.user_id);
      setIsAuthed(true);
      onProfileChange({ ...profile, user_id: auth.user_id });
      setStatusMessage(
        authMode === "register" ? "Account created and signed in." : "Signed in.",
      );
      try {
        const fetched = await apiClient.getProfile();
        onProfileChange(fetched);
      } catch {
        // Profile may not exist yet (404)
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleProfileSave(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setErrorMessage(null);
    setStatusMessage(null);

    const parsedSkills = skillsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const parsedInterests = interestsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);

    const updated: StudentProfile = {
      ...profile,
      user_id: userId ?? profile.user_id,
      skills: parsedSkills,
      interests: parsedInterests,
    };
    onProfileChange(updated);

    if (!isAuthed) {
      setStatusMessage("Profile updated locally for this session.");
      setBusy(false);
      return;
    }

    try {
      const saved = await apiClient.putProfile(updated);
      onProfileChange(saved);
      setStatusMessage("Profile saved to Gateway.");
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setBusy(false);
    }
  }

  function handleLogout() {
    clearStoredAuth();
    setIsAuthed(false);
    setUserId(null);
    setStatusMessage("Signed out.");
  }

  return (
    <aside
      id="builder-profile-panel"
      className="sidebar-card"
      aria-label="Account and Builder Profile"
    >
      <p className="eyebrow">00 / BUILDER DOSSIER</p>
      <div className="section-header">
        <h2>Account & Constraints</h2>
        {isAuthed ? (
          <KineticButton
            label="Sign Out"
            className="btn btn-secondary btn-sm"
            onClick={handleLogout}
          />
        ) : null}
      </div>

      {!isAuthed ? (
        <form onSubmit={handleAuthSubmit} className="stack-sm">
          <div className="tab-row">
            <button
              type="button"
              className={`chip-btn ${authMode === "login" ? "active" : ""}`}
              onClick={() => setAuthMode("login")}
            >
              Log In
            </button>
            <button
              type="button"
              className={`chip-btn ${authMode === "register" ? "active" : ""}`}
              onClick={() => setAuthMode("register")}
            >
              Sign Up
            </button>
          </div>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="builder@example.com"
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              required
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Minimum 6 characters"
            />
          </label>
          <KineticButton
            type="submit"
            label={authMode === "register" ? "Create Account" : "Sign In"}
            className="btn btn-primary"
            disabled={busy}
          />
        </form>
      ) : (
        <p className="mono muted-note">SIGNED IN · {userId}</p>
      )}

      <hr className="hairline-rule" />

      <form onSubmit={handleProfileSave} className="stack-sm">
        <h3>Student / Builder Profile</h3>
        <label className="field">
          <span>Skills (comma-separated)</span>
          <input
            type="text"
            value={skillsText}
            onChange={(e) => setSkillsText(e.target.value)}
          />
        </label>
        <div className="grid-2">
          <label className="field">
            <span>Hours / Week</span>
            <input
              type="number"
              min={1}
              value={profile.hours_per_week}
              onChange={(e) =>
                onProfileChange({
                  ...profile,
                  hours_per_week: Math.max(1, Number(e.target.value) || 1),
                })
              }
            />
          </label>
          <label className="field">
            <span>Weeks Available</span>
            <input
              type="number"
              min={1}
              value={profile.weeks_available}
              onChange={(e) =>
                onProfileChange({
                  ...profile,
                  weeks_available: Math.max(1, Number(e.target.value) || 1),
                })
              }
            />
          </label>
        </div>
        <div className="grid-2">
          <label className="field">
            <span>Team Size</span>
            <input
              type="number"
              min={1}
              value={profile.team_size}
              onChange={(e) =>
                onProfileChange({
                  ...profile,
                  team_size: Math.max(1, Number(e.target.value) || 1),
                })
              }
            />
          </label>
          <label className="field">
            <span>Run Budget Cap ($)</span>
            <input
              type="number"
              min={0}
              step="0.01"
              value={budgetCapUsd}
              onChange={(e) =>
                onBudgetCapChange(Math.max(0, Number(e.target.value) || 0))
              }
            />
          </label>
        </div>
        <div className="grid-2">
          <label className="field">
            <span>Goal</span>
            <select
              value={profile.goal}
              onChange={(e) =>
                onProfileChange({
                  ...profile,
                  goal: e.target.value as ProjectGoal,
                })
              }
            >
              <option value="startup">startup</option>
              <option value="portfolio">portfolio</option>
              <option value="course_project">course_project</option>
            </select>
          </label>
          <label className="field">
            <span>Compute</span>
            <select
              value={profile.compute}
              onChange={(e) =>
                onProfileChange({
                  ...profile,
                  compute: e.target.value as ComputeTier,
                })
              }
            >
              <option value="laptop">laptop</option>
              <option value="free_gpu">free_gpu</option>
              <option value="paid">paid</option>
            </select>
          </label>
        </div>
        <label className="field">
          <span>Interests (comma-separated)</span>
          <input
            type="text"
            value={interestsText}
            onChange={(e) => setInterestsText(e.target.value)}
          />
        </label>
        <KineticButton
          type="submit"
          label="Save Profile"
          className="btn btn-secondary"
          disabled={busy}
        />
      </form>

      {statusMessage ? <p className="banner-info">{statusMessage}</p> : null}
      {errorMessage ? <p className="banner-error">{errorMessage}</p> : null}
    </aside>
  );
}
