from __future__ import annotations

import hashlib
import json

import pytest

from app.config import DEFAULT_DATASET_PATH, DEFAULT_RUN_PATH
from app.policy import combine_scores


@pytest.fixture(scope="module")
def artifact() -> dict:
    return json.loads(DEFAULT_RUN_PATH.read_text(encoding="utf-8"))


def test_bundled_pilot_run_has_expected_shape(artifact):
    items = artifact["items"]
    assert artifact["schema_version"] == 1
    assert len(items) == 30
    assert sum(item["split"] == "dev" for item in items) == 15
    assert sum(item["split"] == "test" for item in items) == 15
    assert artifact["run"]["model"]["name"] == "qwen2.5:1.5b"
    assert artifact["run"]["uqlm"]["version"] == "0.6.9"
    assert len(artifact["run"]["uqlm"]["scorers"]) == 3
    assert artifact["run"]["uqlm"]["use_best"] is False


def test_bundled_pilot_scores_and_answers_are_consistent(artifact):
    for item in artifact["items"]:
        assert item["response"].strip()
        assert len(item["sampled_responses"]) == artifact["run"]["uqlm"]["num_responses"]
        assert set(item["scores"]) == set(artifact["run"]["uqlm"]["scorers"])
        assert all(0.0 <= score <= 1.0 for score in item["scores"].values())
        assert item["confidence"] == pytest.approx(combine_scores(item["scores"]), abs=1e-7)
        assert isinstance(item["correct"], bool)
        assert item["grader"] == "deterministic_answer_alias_v2"


def test_bundled_dataset_hash_matches_artifact(artifact):
    digest = hashlib.sha256(DEFAULT_DATASET_PATH.read_bytes()).hexdigest()
    assert digest == artifact["run"]["dataset"]["sha256"]


def test_bundled_artifact_has_no_machine_specific_paths(artifact):
    raw = DEFAULT_RUN_PATH.read_text(encoding="utf-8")
    assert "D:\\\\" not in raw
    assert "C:\\\\Users\\\\" not in raw
    assert "/home/" not in raw
    assert artifact["run"]["uqlm"]["nli_model"] == "microsoft/deberta-large-mnli"
    assert artifact["run"]["uqlm"]["nli_model_source"] in {
        "microsoft/deberta-large-mnli",
        "local_hf_snapshot",
    }
