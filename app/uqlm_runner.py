"""Generate a reproducible UQLM pilot run from a local Ollama model.

This module is deliberately separate from the web application: the server only
needs the resulting artifact and never imports torch/UQLM during normal serving.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .grading import grade_response
from .policy import fit_policy


SYSTEM_PROMPT = (
    "你是青禾继续教育学院的教务问答助手。"
    "只根据给定资料回答问题，只输出最终答案本身，不要解释，不要引用资料外的知识。"
)
GRADER_NAME = "deterministic_answer_alias_v2"
SCORER_NAMES = ("semantic_negentropy", "noncontradiction", "cosine_sim")


def load_dataset(path: Path) -> list[dict[str, Any]]:
    items = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise ValueError(f"Invalid JSON on dataset line {line_number}: {error}") from error
    if not items:
        raise ValueError("The dataset is empty.")
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("Question ids must be unique.")
    if any(item["split"] not in {"dev", "test"} for item in items):
        raise ValueError("Every dataset item needs split=dev or split=test.")
    return items


def build_prompt(item: dict[str, Any]) -> str:
    return (
        f"【资料】{item['context']}\n"
        f"【问题】{item['question']}\n"
        "【作答要求】只输出最终答案。"
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_artifact(
    dataset_path: Path,
    *,
    model: str,
    base_url: str,
    scorers: list[str],
    num_responses: int,
    device: str,
    nli_model: str,
    accept_budget: float,
    quarantine_budget: float,
) -> dict[str, Any]:
    """Run UQLM and return the exact artifact written to disk."""

    os.environ.setdefault("MPLCONFIGDIR", str(config.ROOT / ".cache" / "matplotlib"))
    os.environ.setdefault("HF_HOME", str(config.ROOT / ".cache" / "huggingface"))

    from langchain_ollama import ChatOllama
    from uqlm import BlackBoxUQ

    nli_source = "local_hf_snapshot" if Path(nli_model).expanduser().exists() else nli_model
    dataset = load_dataset(dataset_path)
    prompts = [build_prompt(item) for item in dataset]
    llm = ChatOllama(
        model=model,
        base_url=base_url,
        temperature=1.0,
        num_predict=128,
        num_ctx=2048,
        keep_alive="30m",
    )
    uq = BlackBoxUQ(
        llm=llm,
        scorers=scorers,
        device=device,
        use_best=False,
        system_prompt=SYSTEM_PROMPT,
        sampling_temperature=1.0,
        nli_model_name=nli_model,
    )
    started = time.time()
    result = uq.generate_and_score_sync(
        prompts=prompts,
        num_responses=num_responses,
        show_progress_bars=False,
    )
    elapsed = time.time() - started
    data = result.to_dict()["data"]
    responses = data["responses"]
    sampled_responses = data["sampled_responses"]
    if len(responses) != len(dataset) or len(sampled_responses) != len(dataset):
        raise RuntimeError("UQLM returned an unexpected number of responses.")

    artifact_items: list[dict[str, Any]] = []
    for index, dataset_item in enumerate(dataset):
        scores = {
            scorer: float(data[scorer][index])
            for scorer in scorers
        }
        confidence = max(0.0, min(1.0, sum(scores.values()) / len(scores)))
        correct, matched_alias = grade_response(
            str(responses[index]),
            dataset_item["answer"],
            dataset_item.get("aliases", []),
        )
        artifact_items.append(
            {
                "question_id": dataset_item["id"],
                "split": dataset_item["split"],
                "category": dataset_item["category"],
                "question": dataset_item["question"],
                "context": dataset_item["context"],
                "gold_answer": dataset_item["answer"],
                "accepted_answers": dataset_item.get("aliases", []),
                "response": str(responses[index]),
                "sampled_responses": [str(sample) for sample in sampled_responses[index]],
                "scores": scores,
                "confidence": confidence,
                "correct": bool(correct),
                "matched_answer": matched_alias or None,
                "grader": GRADER_NAME,
            }
        )

    dev_scores = [item["confidence"] for item in artifact_items if item["split"] == "dev"]
    policy = fit_policy(dev_scores, accept_budget, quarantine_budget)
    timestamp = datetime.now(timezone.utc).replace(microsecond=0)
    created_at = timestamp.isoformat().replace("+00:00", "Z")
    run_id = f"pilot-{model.replace(':', '-').replace('/', '-')}-{timestamp.strftime('%Y%m%dT%H%M%SZ')}"
    artifact = {
        "schema_version": 1,
        "run": {
            "id": run_id,
            "name": "Pilot · Qwen2.5 1.5B on Qinghe mini-QA",
            "created_at": created_at,
            "model": {"provider": "ollama", "name": model, "temperature": 1.0},
            "generation": {"num_predict": 128, "num_ctx": 2048},
            "dataset": {
                "name": "青禾学院学生事务手册 MiniQA（合成）",
                "version": "1.0",
                "path": "data/datasets/qinghe_handbook_miniqa.jsonl",
                "questions": len(dataset),
                "dev": sum(item["split"] == "dev" for item in dataset),
                "test": sum(item["split"] == "test" for item in dataset),
                "synthetic": True,
                "license": "MIT",
                "sha256": _sha256(dataset_path),
                "note": "虚构机构与规则，仅用于展示不确定性分诊流程，不代表真实学校制度。",
            },
            "uqlm": {
                "version": importlib.metadata.version("uqlm"),
                "scorers": scorers,
                "num_responses": num_responses,
                "use_best": False,
                "device": device,
                "nli_model": "microsoft/deberta-large-mnli",
                "nli_model_source": nli_source,
                "sentence_transformer": "sentence-transformers/all-MiniLM-L6-v2",
                "metadata": result.to_dict().get("metadata", {}),
            },
            "prompt": {"system": SYSTEM_PROMPT, "user_template": "资料 + 问题 + 只输出最终答案"},
            "grader": {
                "name": GRADER_NAME,
                "note": "清理答案标签后匹配预设答案/别名；数字答案允许句末或句中唯一数字匹配，并对常见否定词做保守拦截。",
            },
            "runtime": {"elapsed_seconds": round(elapsed, 2)},
        },
        "default_policy": {
            **policy.to_dict(),
            "accept_budget": accept_budget,
            "quarantine_budget": quarantine_budget,
        },
        "items": artifact_items,
    }
    return artifact


def save_artifact(artifact: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(artifact, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temporary.replace(output)
