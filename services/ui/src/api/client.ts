import { getRuntimeConfig } from "../config";
import type {
  AgentOpsMetrics,
  AuthResponse,
  ChallengeResponse,
  ClaimCheckResponse,
  CompareResponse,
  DimensionName,
  DimensionScore,
  DiscoverOutcome,
  EvidenceItem,
  IdeaListItem,
  IdeaSaveResponse,
  IdeaVersionsResponse,
  RunEvent,
  RunSummaryResponse,
  StudentProfile,
  TraceRecord,
  ValidateOutcome,
  Verdict,
  WhatIfOutcome,
} from "../types/api";

const TOKEN_STORAGE_KEY = "idea_validator_jwt";
const USER_STORAGE_KEY = "idea_validator_user_id";

export function getStoredToken(): string | null {
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function getStoredUserId(): string | null {
  return window.localStorage.getItem(USER_STORAGE_KEY);
}

export function storeAuth(auth: AuthResponse): void {
  window.localStorage.setItem(TOKEN_STORAGE_KEY, auth.access_token);
  window.localStorage.setItem(USER_STORAGE_KEY, auth.user_id);
}

export function clearStoredAuth(): void {
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  window.localStorage.removeItem(USER_STORAGE_KEY);
  window.dispatchEvent(new Event("idea-validator-auth-changed"));
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function requestJson<T>(
  baseUrl: string,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (!headers.has("Content-Type") && init.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(`${baseUrl}${path}`, { ...init, headers });
  if (!response.ok) {
    if (response.status === 401 && token) {
      clearStoredAuth();
    }
    let detail = `Request failed (${response.status})`;
    try {
      const parsed = (await response.json()) as { detail?: string };
      if (parsed.detail) {
        detail = parsed.detail;
      }
    } catch {
      // Keep status message fallback
    }
    throw new ApiError(response.status, detail);
  }
  return (await response.json()) as T;
}

export const apiClient = {
  // Gateway (M2)
  register(email: string, password: string): Promise<AuthResponse> {
    return requestJson<AuthResponse>(getRuntimeConfig().GATEWAY_URL, "/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  login(email: string, password: string): Promise<AuthResponse> {
    return requestJson<AuthResponse>(getRuntimeConfig().GATEWAY_URL, "/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  getProfile(): Promise<StudentProfile> {
    return requestJson<StudentProfile>(getRuntimeConfig().GATEWAY_URL, "/profile");
  },

  putProfile(profile: Omit<StudentProfile, "user_id"> & { user_id?: string }): Promise<StudentProfile> {
    return requestJson<StudentProfile>(getRuntimeConfig().GATEWAY_URL, "/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    });
  },

  async listIdeas(): Promise<IdeaListItem[]> {
    const res = await requestJson<{ ideas: IdeaListItem[] }>(
      getRuntimeConfig().GATEWAY_URL,
      "/ideas",
    );
    return res.ideas;
  },

  saveIdea(payload: {
    idea_id?: string | null;
    title: string;
    text: string;
    source?: "own" | "generated";
    version?: number;
    verdict: Verdict;
    evidence?: EvidenceItem[];
    profile?: StudentProfile;
  }): Promise<IdeaSaveResponse> {
    return requestJson<IdeaSaveResponse>(getRuntimeConfig().GATEWAY_URL, "/ideas", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getIdeaVersions(ideaId: string): Promise<IdeaVersionsResponse> {
    return requestJson<IdeaVersionsResponse>(
      getRuntimeConfig().GATEWAY_URL,
      `/ideas/${encodeURIComponent(ideaId)}/versions`,
    );
  },

  compareIdeas(ideaA: string, ideaB: string): Promise<CompareResponse> {
    const params = new URLSearchParams({ a: ideaA, b: ideaB });
    return requestJson<CompareResponse>(
      getRuntimeConfig().GATEWAY_URL,
      `/compare?${params.toString()}`,
    );
  },

  // Orchestrator (M3)
  startValidate(payload: {
    idea_id: string;
    idea_text: string;
    profile: StudentProfile;
    budget_cap_usd?: number;
    background?: boolean;
  }): Promise<ValidateOutcome | { run_id: string; status: string }> {
    return requestJson<ValidateOutcome | { run_id: string; status: string }>(
      getRuntimeConfig().ORCHESTRATOR_URL,
      "/validate",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  startDiscover(payload: {
    profile: StudentProfile;
    query: string;
    max_ideas?: number;
    budget_cap_usd?: number;
    background?: boolean;
  }): Promise<DiscoverOutcome | { run_id: string; status: string }> {
    return requestJson<DiscoverOutcome | { run_id: string; status: string }>(
      getRuntimeConfig().ORCHESTRATOR_URL,
      "/discover",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  runWhatIf(
    ideaId: string,
    payload: {
      idea_text: string;
      prior_version: number;
      prior_scores: DimensionScore[];
      prior_verdict: Verdict | null;
      profile: StudentProfile;
      evidence: EvidenceItem[];
      change: string;
      target_dimensions?: DimensionName[];
    },
  ): Promise<WhatIfOutcome> {
    return requestJson<WhatIfOutcome>(
      getRuntimeConfig().ORCHESTRATOR_URL,
      `/ideas/${encodeURIComponent(ideaId)}/whatif`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  getRun(runId: string): Promise<RunSummaryResponse> {
    return requestJson<RunSummaryResponse>(
      getRuntimeConfig().ORCHESTRATOR_URL,
      `/runs/${encodeURIComponent(runId)}`,
    );
  },

  approveRun(runId: string, approved: boolean): Promise<{ run_id: string; approved: boolean; status: string }> {
    return requestJson<{ run_id: string; approved: boolean; status: string }>(
      getRuntimeConfig().ORCHESTRATOR_URL,
      `/runs/${encodeURIComponent(runId)}/approve`,
      {
        method: "POST",
        body: JSON.stringify({ approved }),
      },
    );
  },

  // Critic (M12)
  checkClaims(
    claims: string[],
    evidence: EvidenceItem[],
    verdict?: Verdict,
  ): Promise<ClaimCheckResponse> {
    return requestJson<ClaimCheckResponse>(getRuntimeConfig().CRITIC_URL, "/check", {
      method: "POST",
      body: JSON.stringify({ claims, evidence, verdict: verdict ?? null }),
    });
  },

  challengeScores(
    scores: DimensionScore[],
    objections: Array<{
      dimension: DimensionName;
      claim: string;
      evidence_ids: string[];
    }>,
    evidence: EvidenceItem[],
  ): Promise<ChallengeResponse> {
    return requestJson<ChallengeResponse>(
      getRuntimeConfig().CRITIC_URL,
      "/challenge",
      {
        method: "POST",
        body: JSON.stringify({ scores, objections, evidence }),
      },
    );
  },

  // AgenticOps (M13)
  getMetrics(): Promise<AgentOpsMetrics> {
    return requestJson<AgentOpsMetrics>(getRuntimeConfig().AGENTOPS_URL, "/metrics");
  },

  getRunTrace(runId: string): Promise<TraceRecord[]> {
    return requestJson<TraceRecord[]>(
      getRuntimeConfig().AGENTOPS_URL,
      `/runs/${encodeURIComponent(runId)}/trace`,
    );
  },
};

export function subscribeRunEvents(
  runId: string,
  onEvent: (event: RunEvent) => void,
  onError?: (err: Event) => void,
): () => void {
  const url = `${getRuntimeConfig().ORCHESTRATOR_URL}/runs/${encodeURIComponent(runId)}/events`;
  const source = new EventSource(url);

  const eventNames = [
    "step_started",
    "tool_call",
    "approval_required",
    "approval_resolved",
    "completed",
    "error",
  ] as const;

  const handler = (rawEvent: MessageEvent<string>): void => {
    try {
      const parsed = JSON.parse(rawEvent.data) as RunEvent;
      onEvent(parsed);
      if (parsed.event_type === "completed" || parsed.event_type === "error") {
        source.close();
      }
    } catch {
      // Ignore malformed SSE keepalive frames
    }
  };

  for (const name of eventNames) {
    source.addEventListener(name, handler as EventListener);
  }

  source.onerror = (err: Event) => {
    onError?.(err);
  };

  return () => {
    source.close();
  };
}
