from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def make_item(
    question_id: str,
    split: str,
    confidence: float,
    correct: bool,
    *,
    score_a: float | None = None,
    score_b: float | None = None,
) -> dict:
    a = confidence if score_a is None else score_a
    b = confidence if score_b is None else score_b
    return {
        "question_id": question_id,
        "split": split,
        "category": "测试类别",
        "question": f"问题 {question_id} 是什么？",
        "context": f"这是 {question_id} 的资料。",
        "gold_answer": "答案甲",
        "accepted_answers": ["答案甲"],
        "response": "答案甲" if correct else "答案乙",
        "sampled_responses": ["答案甲", "答案甲" if correct else "答案乙"],
        "scores": {"semantic_negentropy": a, "cosine_sim": b},
        "confidence": confidence,
        "correct": correct,
        "grader": "deterministic_answer_alias_v2",
    }


@pytest.fixture
def artifact(tmp_path: Path) -> Path:
    items = [
        make_item("t-01", "dev", 0.90, True),
        make_item("t-02", "dev", 0.60, True, score_a=0.70, score_b=0.50),
        make_item("t-03", "dev", 0.20, False),
        make_item("t-04", "test", 0.95, True),
        make_item("t-05", "test", 0.70, False, score_a=0.68, score_b=0.72),
        make_item("t-06", "test", 0.50, True, score_a=0.40, score_b=0.60),
        make_item("t-07", "test", 0.10, False),
    ]
    payload = {
        "schema_version": 1,
        "run": {
            "id": "test-run",
            "name": "Test run",
            "created_at": "2026-01-01T00:00:00Z",
            "model": {"provider": "ollama", "name": "test-model", "temperature": 1.0},
            "dataset": {
                "name": "fixture",
                "questions": len(items),
                "dev": 3,
                "test": 4,
                "synthetic": True,
                "license": "MIT",
            },
            "uqlm": {"version": "0.6.9", "scorers": ["semantic_negentropy", "cosine_sim"], "num_responses": 2},
            "grader": {"name": "deterministic_answer_alias_v2"},
        },
        "default_policy": {"accept_budget": 0.6, "quarantine_budget": 0.1},
        "items": items,
    }
    path = tmp_path / "artifact.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def client(artifact: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.main import app

    monkeypatch.setenv("ANSWER_TRIAGE_DB", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("ANSWER_TRIAGE_RUN", str(artifact))
    with TestClient(app) as test_client:
        yield test_client
