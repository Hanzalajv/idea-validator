# ADR-0002: Deterministic Verdict Gates and Stability

- **Status:** Accepted
- **Date:** 2026-12-04
- **Scope:** M11 Verdict Engine

## Context

The verdict endpoint needs to provide explainable decisions from the six
dimension scores and cited evidence. Unsupported evidence must not be
converted into a confident decision, and a verdict close to a threshold should
expose its sensitivity. A what-if response must be actionable and must verify
that a projected GO remains stable.

## Decision

M11 uses a deterministic, goal-weighted score and four explicit policy gates;
it does not ask an LLM to choose the final verdict. The goal-specific default
weights are in `config/verdict_defaults.yaml`, and the scoring formula is:

```text
overall_score = sum((dimension_score / 5) * normalized_weight_percent)
```

The result is rounded to two decimals on a 0–100 scale. Confidence is averaged
using the same normalized weights. The `startup`, `portfolio`, and
`course_project` profiles use different weights; the configuration file is the
source of those values.

The four gates are:

1. **Evidence sufficiency:** at least three unique cited evidence IDs mapped to
   at least two distinct platforms, with confidence at or above the configured
   minimum. Platform metadata is supplied in the existing
   `config.evidence_sources` request field.
2. **Risk:** risk score must meet the configured risk floor (default 2.0).
3. **Feasibility:** feasibility must meet the configured floor (default 2.0),
   adjusted upward for low available team hours or an empty skills list.
4. **Demand / viability:** demand-pain must meet its configured floor (default
   2.0).

Classification order is deliberate: evidence failure or low confidence yields
`INSUFFICIENT_EVIDENCE`; risk, feasibility, or demand failure yields `NO-GO`;
otherwise the score thresholds classify `GO` (default 70 or higher), `PIVOT`
(default 50 or higher), or `NO-GO`.

The shared `GateResults` schema has no separate demand field, so the demand
gate outcome is represented in `gates.details["demand"]`. The schema is not
modified by M11.

Stability re-evaluates each dimension at both fixed ±0.25 perturbations and
confidence-adjusted perturbations of ±`0.25 * (1 - confidence)`. If any
perturbation changes the verdict, the response is `BORDERLINE` and lists the
affected dimension names in `sensitivity.flipped_by`; otherwise it is
`STABLE`.

`POST /whatif` first recommends evidence/platform additions when evidence
sufficiency fails. Otherwise it raises gated scores through robust margins,
then allocates remaining score improvement in descending weight order. It
re-evaluates the projected scores and returns a recommendation only after
confirming a `GO` verdict with `STABLE` sensitivity.

## Alternatives considered

- **LLM-selected verdict:** rejected for the final classification because a
  deterministic, auditable policy is required.
- **Weighted score without gates:** rejected because a high aggregate score
  must not conceal insufficient evidence or critical risk, feasibility, or
  demand failures.
- **Single perturbation size:** rejected because the response should include
  both the fixed policy margin and a smaller confidence-adjusted sensitivity
  check.

## Consequences

- The decision path and threshold behavior are reproducible and can be
  calibrated with deterministic test cases.
- Evidence platform metadata is part of request configuration because the
  shared request schema does not otherwise carry the ID-to-platform mapping.
- `BORDERLINE` is a stability label, not a fifth verdict class.
- The calibration matrix in `eval/results/m11_confusion_matrix.json` is based
  on synthetic policy-conformance cases. Its perfect result is not a
  production-quality or market-prediction metric.

## Implementation references

- `services/verdict/src/scorer.py`
- `services/verdict/src/gates.py`
- `services/verdict/src/engine.py`
- `services/verdict/src/stability.py`
- `services/verdict/src/whatif.py`
- `services/verdict/src/main.py`
- `eval/verdict/m11_calibration_cases.json`
