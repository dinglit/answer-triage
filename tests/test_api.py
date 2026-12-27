from __future__ import annotations

import json
import sqlite3

from app import db


def _item_id(client, tier: str, question_id: str) -> int:
    response = client.get("/api/items", params={"tier": tier})
    assert response.status_code == 200
    return next(item["id"] for item in response.json()["items"] if item["question_id"] == question_id)


def test_health_and_overview(client):
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["items"] == 7

    overview = client.get("/api/overview").json()
    assert overview["run"]["id"] == "test-run"
    assert overview["policy"]["accept_threshold"] == 0.52
    assert overview["policy"]["hold_threshold"] == 0.28
    assert overview["workspace"] == {
        "total": 7,
        "auto_accept": 4,
        "review": 1,
        "hold": 2,
        "reviewed": 0,
        "pending_attention": 3,
        "review_agreement": {"matches": 0, "total": 0, "rate": None},
    }
    holdout = overview["holdout"]
    assert holdout["n"] == 4
    assert holdout["auto_accept_count"] == 2
    assert holdout["selective_risk"] == 0.5
    assert holdout["missed_errors"] == 1
    assert overview["recent_items"][0]["question_id"] == "t-07"
    assert "reference" not in overview["recent_items"][0]
    assert len(overview["curve"]) == 4
    assert overview["comparison"][2]["id"] == "uncertainty"


def test_item_reference_is_hidden_until_reviewed(client):
    item_id = _item_id(client, "hold", "t-07")
    detail = client.get(f"/api/items/{item_id}").json()
    assert "reference" not in detail
    assert "gold_answer" not in detail
    assert "correct" not in detail
    assert detail["scores"] == {"semantic_negentropy": 0.1, "cosine_sim": 0.1}
    assert len(detail["sampled_responses"]) == 2

    reviewed = client.post(
        f"/api/items/{item_id}/review",
        json={
            "decision": "incorrect",
            "reviewer": "测试复核员",
            "note": "回答错误",
        },
    )
    assert reviewed.status_code == 200
    payload = reviewed.json()
    assert payload["reference"]["correct"] is False
    assert payload["review_matches_reference"] is True
    assert payload["review"]["reviewer"] == "测试复核员"
    event = payload["history"][0]
    assert event["event_type"] == "review_created"

    updated = client.post(
        f"/api/items/{item_id}/review",
        json={"decision": "correct", "reviewer": "测试复核员", "note": "复核后改判"},
    ).json()
    assert updated["review_matches_reference"] is False
    assert [event["event_type"] for event in updated["history"]] == ["review_updated", "review_created"]
    assert updated["history"][0]["details"]["before"]["decision"] == "incorrect"

    overview = client.get("/api/overview").json()
    assert overview["workspace"]["reviewed"] == 1
    assert overview["workspace"]["pending_attention"] == 2
    assert overview["workspace"]["review_agreement"]["total"] == 1
    assert overview["workspace"]["review_agreement"]["matches"] == 0


def test_list_filters_and_search(client):
    pending_attention = client.get("/api/items", params={"status": "pending", "tier": "attention"}).json()
    assert pending_attention["total"] == 3
    assert [item["question_id"] for item in pending_attention["items"]] == ["t-07", "t-03", "t-06"]
    assert client.get("/api/items", params={"tier": "auto_accept"}).json()["total"] == 4
    assert client.get("/api/items", params={"q": "t-04"}).json()["total"] == 1
    assert client.get("/api/items").json()["total"] == 7
    assert client.get("/api/items", params={"status": "reviewed"}).json()["total"] == 0


def test_simulate_does_not_mutate_apply_does(client):
    before = client.get("/api/overview").json()
    simulated = client.post(
        "/api/policy/simulate",
        json={"accept_budget": 0.3, "quarantine_budget": 0.1},
    )
    assert simulated.status_code == 200
    body = simulated.json()
    assert body["policy"]["accept_threshold"] == 0.72
    assert body["holdout"]["coverage"] == 0.25
    assert body["holdout"]["hold_count"] == 1
    after_sim = client.get("/api/overview").json()
    assert after_sim["policy"]["accept_budget"] == before["policy"]["accept_budget"]
    assert after_sim["workspace"] == before["workspace"]

    applied = client.post(
        "/api/policy/apply",
        json={"accept_budget": 0.3, "quarantine_budget": 0.1},
    )
    assert applied.status_code == 200
    assert applied.json()["policy"]["accept_budget"] == 0.3
    assert applied.json()["policy"]["quarantine_budget"] == 0.1
    assert applied.json()["holdout"]["coverage"] == 0.25
    assert applied.json()["workspace"]["auto_accept"] == 2
    assert applied.json()["workspace"]["hold"] == 2

    with sqlite3.connect(db.config.get_db_path()) as connection:
        applied_rows = connection.execute("SELECT COUNT(*) FROM policies WHERE applied = 1").fetchone()[0]
    assert applied_rows == 1


def test_invalid_policy_and_review_payloads_are_rejected(client):
    assert client.post(
        "/api/policy/simulate",
        json={"accept_budget": 0.1, "quarantine_budget": 0.1},
    ).status_code == 422
    assert client.post(
        "/api/policy/apply",
        json={"accept_budget": 0.8, "quarantine_budget": 0.2},
    ).status_code == 422
    assert client.post(
        "/api/policy/simulate",
        json={"accept_budget": 0.6},
    ).status_code == 422
    item_id = _item_id(client, "hold", "t-07")
    assert client.post(f"/api/items/{item_id}/review", json={"decision": "maybe"}).status_code == 422
    assert client.get("/api/items/99999").status_code == 404


def test_seed_is_idempotent(artifact, tmp_path):
    connection = db.connect(tmp_path / "seed.sqlite3")
    try:
        loaded = json.loads(artifact.read_text(encoding="utf-8"))
        assert db.seed_from_artifact(connection, loaded) is True
        assert db.seed_from_artifact(connection, loaded) is False
        assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 7
    finally:
        connection.close()
