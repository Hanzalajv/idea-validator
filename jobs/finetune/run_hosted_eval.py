"""Evaluate the configured hosted Gemini API on the 60-example scorer test set (M10t)."""

from __future__ import annotations

import argparse
import asyncio
import os
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from jobs.finetune.benchmark import PredictionRecord
from jobs.finetune.train_lora import format_chat_messages, load_jsonl_records
from libs.schemas import DimensionName

_DIMENSION_ENUM: list[DimensionName] = [
    "demand_pain",
    "competition",
    "differentiation",
    "feasibility",
    "risk",
    "learning",
]

_DIMENSION_SCORE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "dimension": {"type": "string", "enum": list(_DIMENSION_ENUM)},
        "score": {"type": "number"},
        "confidence": {"type": "number"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "features": {"type": "object"},
        "reason": {"type": "string"},
        "rubric_version": {"type": "string"},
        "model": {"type": "string"},
    },
    "required": [
        "dimension",
        "score",
        "confidence",
        "evidence_ids",
        "features",
        "reason",
        "rubric_version",
        "model",
    ],
}


def _retry_delay_seconds(resp: httpx.Response, attempt: int) -> float:
    raw_after = resp.headers.get("Retry-After", "").strip()
    if raw_after:
        try:
            return min(max(float(raw_after), 1.0), 65.0)
        except ValueError:
            pass
    return float(min(4.0 * (2**attempt), 65.0))


def _estimate_cost_usd(prompt_tokens: int, completion_tokens: int) -> float:
    return round((prompt_tokens * 0.15 + completion_tokens * 0.60) / 1_000_000, 8)


async def _evaluate_single_record(
    record: dict[str, Any],
    *,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    endpoint_url: str,
    api_key: str,
    model: str,
) -> PredictionRecord:
    messages = format_chat_messages(record)[:2]
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0.0,
        "max_tokens": 1024,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "DimensionScore",
                "schema": _DIMENSION_SCORE_JSON_SCHEMA,
            },
        },
        "messages": messages,
    }

    async with semaphore:
        started = time.perf_counter()
        data: dict[str, Any] = {}
        for attempt in range(8):
            try:
                resp = await client.post(endpoint_url, headers=headers, json=payload)
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt < 7:
                    await asyncio.sleep(min(2.0 * (2**attempt), 30.0))
                    continue
                raise
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < 7:
                await asyncio.sleep(_retry_delay_seconds(resp, attempt))
                continue
            resp.raise_for_status()
            data = resp.json()
            break
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)

    raw_output = str(data["choices"][0]["message"]["content"])
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens", 0))
    tokens_out = int(usage.get("completion_tokens", 0))

    return PredictionRecord(
        idea_id=str(record["idea_id"]),
        dimension=record["dimension"],
        raw_output=raw_output,
        latency_ms=latency_ms,
        cost_usd=_estimate_cost_usd(tokens_in, tokens_out),
    )


async def _collect_predictions(
    records: list[dict[str, Any]],
    *,
    client: httpx.AsyncClient,
    concurrency: int,
    min_interval_seconds: float,
    endpoint_url: str,
    api_key: str,
    model: str,
) -> list[PredictionRecord]:
    semaphore = asyncio.Semaphore(max(concurrency, 1))
    predictions: list[PredictionRecord] = []
    if concurrency <= 1:
        for idx, rec in enumerate(records):
            pred = await _evaluate_single_record(
                rec,
                client=client,
                semaphore=semaphore,
                endpoint_url=endpoint_url,
                api_key=api_key,
                model=model,
            )
            predictions.append(pred)
            if min_interval_seconds > 0 and idx + 1 < len(records):
                await asyncio.sleep(min_interval_seconds)
        return predictions

    return await asyncio.gather(
        *[
            _evaluate_single_record(
                rec,
                client=client,
                semaphore=semaphore,
                endpoint_url=endpoint_url,
                api_key=api_key,
                model=model,
            )
            for rec in records
        ]
    )


async def run_hosted_evaluation(
    *,
    test_file: Path = Path("eval/results/test_60.jsonl"),
    output_file: Path = Path("eval/results/hosted_preds.jsonl"),
    base_url: str,
    api_key: str,
    model: str,
    concurrency: int = 1,
    min_interval_seconds: float = 1.0,
    timeout_seconds: float = 45.0,
    http_client: httpx.AsyncClient | None = None,
) -> list[PredictionRecord]:
    """Run hosted Gemini evaluation across all test examples and write JSONL predictions."""
    clean_base = base_url.strip().rstrip("/")
    clean_key = api_key.strip()
    clean_model = model.strip()
    if not (clean_base and clean_key and clean_model):
        raise RuntimeError(
            "LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL must be configured."
        )

    records = load_jsonl_records(test_file)
    endpoint_url = f"{clean_base}/chat/completions"

    if http_client is not None:
        predictions = await _collect_predictions(
            records,
            client=http_client,
            concurrency=concurrency,
            min_interval_seconds=min_interval_seconds,
            endpoint_url=endpoint_url,
            api_key=clean_key,
            model=clean_model,
        )
    else:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            predictions = await _collect_predictions(
                records,
                client=client,
                concurrency=concurrency,
                min_interval_seconds=min_interval_seconds,
                endpoint_url=endpoint_url,
                api_key=clean_key,
                model=clean_model,
            )

    output_file.parent.mkdir(parents=True, exist_ok=True)
    with output_file.open("w", encoding="utf-8") as fh:
        for pred in predictions:
            fh.write(pred.model_dump_json() + "\n")
    return predictions


def main(argv: list[str] | None = None) -> int:
    load_dotenv(override=False)
    parser = argparse.ArgumentParser(
        description="Run hosted LLM evaluation on test_60.jsonl."
    )
    parser.add_argument(
        "--test-file",
        type=Path,
        default=Path("eval/results/test_60.jsonl"),
    )
    parser.add_argument(
        "--output-file",
        type=Path,
        default=Path("eval/results/hosted_preds.jsonl"),
    )
    parser.add_argument(
        "--base-url",
        default=os.getenv("LLM_BASE_URL", ""),
    )
    parser.add_argument(
        "--api-key",
        default=os.getenv("LLM_API_KEY", ""),
    )
    parser.add_argument(
        "--model",
        default=os.getenv("LLM_MODEL", ""),
    )
    parser.add_argument("--concurrency", type=int, default=1)
    parser.add_argument("--min-interval", type=float, default=1.0)
    parser.add_argument("--timeout", type=float, default=45.0)
    args = parser.parse_args(argv)

    predictions = asyncio.run(
        run_hosted_evaluation(
            test_file=args.test_file,
            output_file=args.output_file,
            base_url=args.base_url,
            api_key=args.api_key,
            model=args.model,
            concurrency=args.concurrency,
            min_interval_seconds=args.min_interval,
            timeout_seconds=args.timeout,
        )
    )
    print(f"Wrote {len(predictions)} hosted predictions to {args.output_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
