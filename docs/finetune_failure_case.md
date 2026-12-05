# Fine-Tuning Failure Case Analysis (1 / 60 Test Miss)

On `eval/results/test_60.jsonl`, the fine-tuned QLoRA adapter (`Qwen/Qwen2.5-1.5B-Instruct`, rank 16) achieved **100.0% valid `DimensionScore` JSON**, **0.0 MAE**, and **98.33% (`59 / 60`) real evidence-ID citation accuracy**. Below is the single `real_evidence_id_pct` failure case observed in `eval/results/ft_preds.jsonl`.

## Example Metadata
- **Test index**: `37` (`#38` of `60`)
- **`idea_id`**: `seed_idea_052`
- **`dimension`**: `learning`

## Input Prompt Payload
- **Idea text**:
  > `Local-First RAG Regression Harness (#52) targeting ai-evals teams with Python/FastAPI backend and automated workflow integration.`
- **Computed features**:
  `{"new_skill_count": 1, "portfolio_signal_score": 0.4, "architecture_depth": 0.4, "stretch_ratio": 0.34}`
- **Input evidence IDs (`valid_ids`)**:
  1. `ev_seed_idea_052_learning_hn`
  2. `ev_ingest_ebcdfdaf1ab0309b`

## Model Output (`ft_preds.jsonl`)
```json
{
  "confidence": 0.75,
  "dimension": "learning",
  "evidence_ids": [
    "ev_seed_idea_052_learning_hn",
    "ev_ingest_ebcdfdaf1ab09b"
  ],
  "features": {
    "architecture_depth": 0.4,
    "new_skill_count": 1,
    "portfolio_signal_score": 0.4,
    "stretch_ratio": 0.34
  },
  "model": "seed-curator-v1",
  "reason": "Rubric anchor 2 matched for learning on Local-First RAG Regression Harness.",
  "rubric_version": "learning@v1",
  "score": 2.0
}
```
*(For comparison, the un-tuned base model on the exact same example emitted invalid wrapper JSON `{"DimensionScore": {"Learning": 0.7, "Reasoning": 0.3}}` with zero evidence IDs.)*

## Root Cause: Why Fine-Tuning Didn't Prevent This Failure
1. **Unstructured random hex suffix in `evidence_id`**: The model accurately predicted the score (`2.0`), confidence (`0.75`), features, rubric version, and the human-readable ID (`ev_seed_idea_052_learning_hn`), but dropped two characters (`"30"`) when reproducing the 16-hex hash suffix (`ev_ingest_ebcdfdaf1ab0309b` -> `ev_ingest_ebcdfdaf1ab09b`).
2. **BPE subword sensitivity on high-entropy hashes**: QLoRA training teaches rubric calibration and strict `DimensionScore` JSON formatting, not lossless character-by-character copy attention over arbitrary 16-character hexadecimal hashes split across multiple BPE subword tokens. Without either **short positional aliases** in the prompt (`ev_1`, `ev_2` mapped back post-generation) or **grammar/enum constrained decoding**, unconstrained autoregressive decoding can still drop or transpose a subword token inside a random hash ID.
3. **Production mitigation (M10 reliability loop)**: `services/scorer` detects any cited `evidence_id` absent from the input set (`_validate_score_json` raises `ValueError: Hallucinated evidence_ids not in input`), retries once with a `REPAIR HINT` listing valid input IDs, and falls back to the hosted Gemini model while logging the fallback event.
