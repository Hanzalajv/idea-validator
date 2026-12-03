"""Kaggle/Colab free-GPU QLoRA fine-tuning script for Qwen2.5-1.5B-Instruct (M10t)."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class LoraTrainingConfig:
    """Hyperparameters for 4-bit QLoRA fine-tuning."""

    base_model: str = "Qwen/Qwen2.5-1.5B-Instruct"
    train_file: Path = Path("eval/finetune_data/train.jsonl")
    val_file: Path = Path("eval/finetune_data/val.jsonl")
    output_dir: Path = Path("models/scorer-qwen2.5-1.5b-lora")
    rank: int = 16
    learning_rate: float = 2e-4
    epochs: int = 3
    batch_size: int = 4
    merge_adapter: bool = True


def format_chat_messages(record: dict[str, Any]) -> list[dict[str, str]]:
    """Format a FinetuneExample dictionary into system/user/assistant chat turns."""
    system_msg = (
        "You are an objective rubric scoring model. Output ONLY valid JSON matching "
        "DimensionScore using ONLY evidence_ids present in the input."
    )
    user_payload = {
        "idea_id": record["idea_id"],
        "idea_text": record["idea_text"],
        "dimension": record["dimension"],
        "features": record["features"],
        "evidence": record["evidence"],
    }
    assistant_msg = json.dumps(record["target"], sort_keys=True)
    return [
        {"role": "system", "content": system_msg},
        {"role": "user", "content": json.dumps(user_payload, sort_keys=True)},
        {"role": "assistant", "content": assistant_msg},
    ]


def load_jsonl_records(path: Path) -> list[dict[str, Any]]:
    """Load JSONL lines into dictionaries."""
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def run_training(cfg: LoraTrainingConfig) -> None:
    """Execute 4-bit QLoRA fine-tuning (lazy ML imports for GPU runtimes)."""
    import torch
    from datasets import Dataset
    from peft import LoraConfig, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    bnb_config = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )

    tokenizer = AutoTokenizer.from_pretrained(cfg.base_model)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    model = AutoModelForCausalLM.from_pretrained(
        cfg.base_model,
        quantization_config=bnb_config,
        device_map="auto",
    )
    model = prepare_model_for_kbit_training(model)

    lora_config = LoraConfig(
        r=cfg.rank,
        lora_alpha=cfg.rank * 2,
        lora_dropout=0.05,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )

    def _to_text(raw: dict[str, Any]) -> dict[str, str]:
        messages = format_chat_messages(raw)
        rendered = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=False
        )
        return {"text": str(rendered)}

    train_rows = [_to_text(r) for r in load_jsonl_records(cfg.train_file)]
    val_rows = [_to_text(r) for r in load_jsonl_records(cfg.val_file)]

    train_ds = Dataset.from_list(train_rows)
    val_ds = Dataset.from_list(val_rows)

    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    sft_args = SFTConfig(
        output_dir=str(cfg.output_dir),
        num_train_epochs=cfg.epochs,
        per_device_train_batch_size=cfg.batch_size,
        per_device_eval_batch_size=cfg.batch_size,
        gradient_accumulation_steps=4,
        learning_rate=cfg.learning_rate,
        logging_steps=10,
        eval_strategy="epoch",
        save_strategy="epoch",
        bf16=torch.cuda.is_available(),
        dataset_text_field="text",
    )

    trainer = SFTTrainer(
        model=model,
        args=sft_args,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        peft_config=lora_config,
        processing_class=tokenizer,
    )
    trainer.train()

    adapter_dir = cfg.output_dir / "adapter"
    trainer.model.save_pretrained(str(adapter_dir))
    tokenizer.save_pretrained(str(adapter_dir))

    if cfg.merge_adapter:
        merged = trainer.model.merge_and_unload()
        merged_dir = cfg.output_dir / "merged"
        merged.save_pretrained(str(merged_dir))
        tokenizer.save_pretrained(str(merged_dir))


def parse_args(argv: list[str] | None = None) -> LoraTrainingConfig:
    """Parse CLI arguments for QLoRA training."""
    parser = argparse.ArgumentParser(description="QLoRA fine-tuning for M10 scorer.")
    parser.add_argument("--base-model", default="Qwen/Qwen2.5-1.5B-Instruct")
    parser.add_argument(
        "--train-file", type=Path, default=Path("eval/finetune_data/train.jsonl")
    )
    parser.add_argument(
        "--val-file", type=Path, default=Path("eval/finetune_data/val.jsonl")
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("models/scorer-qwen2.5-1.5b-lora")
    )
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=4)
    parser.add_argument("--no-merge", action="store_true")
    args = parser.parse_args(argv)
    return LoraTrainingConfig(
        base_model=args.base_model,
        train_file=args.train_file,
        val_file=args.val_file,
        output_dir=args.output_dir,
        rank=args.rank,
        learning_rate=args.lr,
        epochs=args.epochs,
        batch_size=args.batch_size,
        merge_adapter=not args.no_merge,
    )


def main(argv: list[str] | None = None) -> int:
    cfg = parse_args(argv)
    run_training(cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
