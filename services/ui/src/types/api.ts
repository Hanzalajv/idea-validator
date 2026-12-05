export type DimensionName =
  | "demand_pain"
  | "competition"
  | "differentiation"
  | "feasibility"
  | "risk"
  | "learning";

export type VerdictLabel = "GO" | "PIVOT" | "NO-GO" | "INSUFFICIENT_EVIDENCE";
export type StabilityLabel = "STABLE" | "BORDERLINE";
export type ComputeTier = "laptop" | "free_gpu" | "paid";
export type ProjectGoal = "startup" | "portfolio" | "course_project";

export interface StudentProfile {
  user_id: string;
  skills: string[];
  weeks_available: number;
  hours_per_week: number;
  team_size: number;
  compute: ComputeTier;
  goal: ProjectGoal;
  interests: string[];
}

export interface EvidenceItem {
  evidence_id: string;
  card_id: string;
  quote: string;
  source: string;
  url: string;
  retrieved_at: string;
}

export interface DimensionScore {
  dimension: DimensionName;
  score: number;
  confidence: number;
  evidence_ids: string[];
  features: Record<string, number | string>;
  reason: string;
  rubric_version: string;
  model: string;
}

export interface GateResults {
  evidence: "pass" | "fail";
  feasibility: "pass" | "fail";
  risk: "pass" | "fail";
  duplicate: "pass" | "fail";
  details: Record<string, string>;
}

export interface WhatIfSuggestion {
  change: string;
  new_score: number;
  new_verdict: VerdictLabel;
}

export interface SensitivityResult {
  runs: number;
  flipped: number;
  flipped_by: string[];
}

export interface Verdict {
  idea_id: string;
  version: number;
  run_id: string;
  verdict: VerdictLabel;
  stability: StabilityLabel;
  score: number;
  confidence: number;
  gates: GateResults;
  weights: Record<DimensionName, number>;
  thresholds: Record<string, number>;
  scores: DimensionScore[];
  weakest_dimension: DimensionName | null;
  what_would_make_go: WhatIfSuggestion[];
  sensitivity: SensitivityResult;
  versions: Record<string, string>;
}

export interface TraceRecord {
  run_id: string;
  step_id: number;
  parent_step: number | null;
  agent: string;
  kind: "tool_call" | "llm_call" | "decision";
  tool: string | null;
  input: string;
  output: string;
  tokens_in: number;
  tokens_out: number;
  cost_usd: number;
  latency_ms: number;
  retries: number;
  model: string | null;
  cache_hit: boolean;
  error: string | null;
  ts: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user_id: string;
}

export interface VerdictSummary {
  id: string;
  run_id: string;
  verdict: string;
  stability: string;
  score: number;
  confidence: number;
  created_at: string;
}

export interface IdeaListItem {
  id: string;
  title: string;
  source: string;
  created_at: string;
  latest_version: {
    id: string;
    version: number;
    text: string;
    created_at: string;
  } | null;
  latest_verdict: VerdictSummary | null;
}

export interface IdeaVersionsResponse {
  idea_id: string;
  title: string;
  source: string;
  versions: Array<{
    id: string;
    version: number;
    text: string;
    created_at: string;
    verdicts: VerdictSummary[];
  }>;
}

export interface DimensionScoreCompare {
  dimension: string;
  score: number;
  confidence: number;
  evidence: unknown[];
  reason: string;
  rubric_version: string;
  model: string;
}

export interface CompareResponse {
  a: {
    idea_id: string;
    title: string;
    source: string;
    latest_version: number | null;
    latest_verdict: VerdictSummary | null;
    dimension_scores: DimensionScoreCompare[];
  };
  b: {
    idea_id: string;
    title: string;
    source: string;
    latest_version: number | null;
    latest_verdict: VerdictSummary | null;
    dimension_scores: DimensionScoreCompare[];
  };
}

export type RunEventType =
  | "step_started"
  | "tool_call"
  | "approval_required"
  | "approval_resolved"
  | "completed"
  | "error";

export interface RunEvent {
  event_type: RunEventType;
  run_id: string;
  agent: string;
  step: string;
  spent_usd: number;
  payload: Record<string, unknown>;
  ts: string;
}

export interface ValidateOutcome {
  run_id: string;
  status: "completed" | "needs_clarification" | "rejected" | "declined" | "failed";
  verdict: Verdict | null;
  clarifying_questions: string[];
  evidence?: EvidenceItem[];
  cache_hit?: boolean;
  error: string | null;
  traces_emitted: number;
}

export interface CandidateIdea {
  idea_id: string;
  title: string;
  summary: string;
  target_user: string;
  niche: string;
  evidence_ids: string[];
  gaps_addressed: string[];
  complaints: string[];
  missing_features: string[];
}

export interface DroppedCandidate {
  idea_id: string;
  title: string;
  summary: string;
  description: string;
  round: number;
  reason: string;
  evidence_ids: string[];
}

export interface RankedIdeaResult {
  idea: CandidateIdea;
  verdict: Verdict | null;
  status: string;
  reason: string;
}

export interface DiscoverOutcome {
  run_id: string;
  status: string;
  debate: {
    rounds_executed: number;
    surviving_ideas: CandidateIdea[];
    dropped_ideas: CandidateIdea[];
    dropped_candidates?: DroppedCandidate[];
    dropped_count?: number;
  } | null;
  ranked_ideas: RankedIdeaResult[];
  dropped_candidates?: DroppedCandidate[];
  dropped_count?: number;
  error: string | null;
}

export interface IdeaSaveResponse {
  idea_id: string;
  version_id: string;
  verdict_id: string;
  version: number;
  title: string;
  verdict: string;
  score: number;
}

export interface WhatIfOutcome {
  run_id: string;
  idea_id: string;
  version: number;
  rerun_dimensions: DimensionName[];
  verdict: Verdict;
  score_diff: number | null;
  verdict_changed: boolean;
}

export interface RunSummaryResponse {
  run_id: string;
  mode: "validate" | "discover" | "whatif";
  status: string;
  spent_usd: number;
  budget_cap_usd: number;
  pending_approval: {
    step?: string;
    estimated_cost_usd?: number;
    reason?: string;
  } | null;
  events_count: number;
  events: RunEvent[];
  result: ValidateOutcome | DiscoverOutcome | WhatIfOutcome | null;
  error: string | null;
}

export interface ClaimCheckResponse {
  passed: boolean;
  unsupported_claims: string[];
  checked_count: number;
  details: Array<Record<string, string>>;
}

export interface ChallengeResponse {
  scores: DimensionScore[];
  accepted_objections: Array<{
    dimension: DimensionName;
    claim: string;
    evidence_ids: string[];
  }>;
  discarded_objections: Array<{
    dimension: DimensionName;
    claim: string;
    evidence_ids: string[];
    reason: string;
  }>;
  penalties_by_dimension: Record<DimensionName, number>;
}

export interface AgentOpsMetrics {
  total_runs: number;
  cost_per_verdict_avg: number;
  latency_ms_by_agent: Record<string, number>;
  cache_hit_rate: number;
  fallback_count: number;
  approval_count: number;
  blocked_injection_count: number;
}
