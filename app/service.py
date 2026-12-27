"""Application services: queue, review audit trail, and policy evaluation."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import db
from .metrics import build_comparison, rank_auc, risk_coverage_curve, selective_metrics
from .policy import Policy, classify, fit_policy, validate_budgets


class NotFoundError(LookupError):
    pass


ITEM_SELECT = """
SELECT
    i.*,
    r.decision AS review_decision,
    r.corrected_answer AS review_corrected_answer,
    r.note AS review_note,
    r.reviewer AS review_reviewer,
    r.created_at AS review_created_at,
    r.updated_at AS review_updated_at
FROM items i
LEFT JOIN reviews r ON r.item_id = i.id
"""


def active_run(connection: sqlite3.Connection) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM runs WHERE active = 1 ORDER BY created_at DESC LIMIT 1").fetchone()
    if row is None:
        raise NotFoundError("No active evaluation run is loaded.")
    return row


def active_policy(connection: sqlite3.Connection, run_id: str) -> tuple[Policy, sqlite3.Row]:
    row = connection.execute(
        "SELECT * FROM policies WHERE run_id = ? AND applied = 1 ORDER BY id DESC LIMIT 1",
        (run_id,),
    ).fetchone()
    if row is None:
        raise NotFoundError("No active policy is available.")
    policy = Policy(
        accept_budget=float(row["accept_budget"]),
        quarantine_budget=float(row["quarantine_budget"]),
        accept_threshold=float(row["accept_threshold"]),
        hold_threshold=float(row["hold_threshold"]),
        fit_split=row["fit_split"],
    )
    return policy, row


def _review_from_row(row: sqlite3.Row) -> dict[str, Any] | None:
    if row["review_decision"] is None:
        return None
    return {
        "decision": row["review_decision"],
        "corrected_answer": row["review_corrected_answer"],
        "note": row["review_note"],
        "reviewer": row["review_reviewer"],
        "created_at": row["review_created_at"],
        "updated_at": row["review_updated_at"],
    }


def serialize_item(
    row: sqlite3.Row,
    *,
    detail: bool = False,
    reveal_reference: bool = True,
) -> dict[str, Any]:
    review = _review_from_row(row)
    payload: dict[str, Any] = {
        "id": int(row["id"]),
        "question_id": row["question_id"],
        "split": row["split"],
        "category": row["category"],
        "question": row["question"],
        "confidence": round(float(row["confidence"]), 6),
        "scores": json.loads(row["scores_json"]),
        "tier": row["tier"],
        "status": "reviewed" if review else "pending",
        "review": review,
    }
    if detail:
        payload.update(
            {
                "context": row["context"],
                "response": row["response"],
                "sampled_responses": json.loads(row["sampled_responses_json"]),
            }
        )
    if review is not None and reveal_reference:
        payload["reference"] = {
            "answer": row["gold_answer"],
            "accepted_answers": json.loads(row["accepted_answers_json"]),
            "correct": bool(row["correct"]),
            "grader": row["grader"],
        }
        if review["decision"] != "unsure":
            payload["review_matches_reference"] = (review["decision"] == "correct") == bool(row["correct"])
        else:
            payload["review_matches_reference"] = None
    return payload


def _item_row(connection: sqlite3.Connection, run_id: str, item_id: int) -> sqlite3.Row:
    row = connection.execute(
        ITEM_SELECT + " WHERE i.run_id = ? AND i.id = ?",
        (run_id, item_id),
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Item {item_id} does not exist in the active run.")
    return row


def list_items(
    connection: sqlite3.Connection,
    *,
    status: str = "all",
    tier: str = "all",
    query: str = "",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    run = active_run(connection)
    where = ["i.run_id = ?"]
    params: list[Any] = [run["id"]]
    if status == "pending":
        where.append("r.item_id IS NULL")
    elif status == "reviewed":
        where.append("r.item_id IS NOT NULL")
    elif status != "all":
        raise ValueError("status must be one of: all, pending, reviewed")

    if tier == "attention":
        where.append("i.tier IN ('review', 'hold')")
    elif tier in ("auto_accept", "review", "hold"):
        where.append("i.tier = ?")
        params.append(tier)
    elif tier != "all":
        raise ValueError("tier must be one of: all, attention, auto_accept, review, hold")

    query = query.strip()
    if query:
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("(i.question LIKE ? ESCAPE '\\' OR i.category LIKE ? ESCAPE '\\' OR i.question_id LIKE ? ESCAPE '\\')")
        params.extend([f"%{escaped}%"] * 3)

    where_sql = " AND ".join(where)
    total = connection.execute(
        "SELECT COUNT(*) AS n FROM items i LEFT JOIN reviews r ON r.item_id = i.id WHERE " + where_sql,
        params,
    ).fetchone()["n"]
    rows = connection.execute(
        ITEM_SELECT
        + " WHERE "
        + where_sql
        + """
          ORDER BY
            CASE i.tier WHEN 'hold' THEN 0 WHEN 'review' THEN 1 ELSE 2 END,
            i.confidence ASC,
            i.id ASC
          LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()
    return {
        "items": [serialize_item(row) for row in rows],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


def get_item(connection: sqlite3.Connection, item_id: int) -> dict[str, Any]:
    run = active_run(connection)
    row = _item_row(connection, run["id"], item_id)
    payload = serialize_item(row, detail=True)
    events = connection.execute(
        "SELECT id, event_type, event_json, reviewer, created_at FROM review_events WHERE item_id = ? ORDER BY id DESC",
        (item_id,),
    ).fetchall()
    payload["history"] = [
        {
            "id": event["id"],
            "event_type": event["event_type"],
            "reviewer": event["reviewer"],
            "created_at": event["created_at"],
            "details": json.loads(event["event_json"]),
        }
        for event in events
    ]
    return payload


def save_review(
    connection: sqlite3.Connection,
    item_id: int,
    *,
    decision: str,
    corrected_answer: str | None,
    note: str | None,
    reviewer: str | None,
) -> dict[str, Any]:
    if decision not in {"correct", "incorrect", "unsure"}:
        raise ValueError("decision must be correct, incorrect, or unsure")
    reviewer = (reviewer or "本地复核员").strip()[:80] or "本地复核员"
    corrected_answer = (corrected_answer or "").strip()[:500] or None
    note = (note or "").strip()[:2000] or None
    run = active_run(connection)
    _item_row(connection, run["id"], item_id)
    before = connection.execute("SELECT * FROM reviews WHERE item_id = ?", (item_id,)).fetchone()
    now = db.utc_now()
    payload = {
        "decision": decision,
        "corrected_answer": corrected_answer,
        "note": note,
        "reviewer": reviewer,
    }
    if before is None:
        connection.execute(
            """
            INSERT INTO reviews (item_id, decision, corrected_answer, note, reviewer, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (item_id, decision, corrected_answer, note, reviewer, now, now),
        )
        event_type = "review_created"
        event_payload: dict[str, Any] = {"after": payload}
    else:
        connection.execute(
            """
            UPDATE reviews
            SET decision = ?, corrected_answer = ?, note = ?, reviewer = ?, updated_at = ?
            WHERE item_id = ?
            """,
            (decision, corrected_answer, note, reviewer, now, item_id),
        )
        event_type = "review_updated"
        event_payload = {
            "before": {
                "decision": before["decision"],
                "corrected_answer": before["corrected_answer"],
                "note": before["note"],
                "reviewer": before["reviewer"],
            },
            "after": payload,
        }
    connection.execute(
        """
        INSERT INTO review_events (item_id, event_type, event_json, reviewer, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (item_id, event_type, json.dumps(event_payload, ensure_ascii=False), reviewer, now),
    )
    connection.commit()
    return get_item(connection, item_id)


def _run_payload(run: sqlite3.Row) -> dict[str, Any]:
    return json.loads(run["run_json"])


def _policy_payload(policy: Policy, row: sqlite3.Row) -> dict[str, Any]:
    return {
        **policy.to_dict(),
        "applied_at": row["created_at"],
        "source": json.loads(row["meta_json"]).get("source", "applied"),
    }


def _evaluate(rows: list[sqlite3.Row], policy: Policy) -> tuple[dict[str, Any], list[dict], list[dict]]:
    items = [
        {
            "confidence": float(row["confidence"]),
            "correct": bool(row["correct"]),
            "scores": json.loads(row["scores_json"]),
        }
        for row in rows
    ]
    metrics = selective_metrics(items, policy)
    curve = risk_coverage_curve(items)
    comparison = build_comparison(metrics, metrics["error_rate"])
    return metrics, curve, comparison


def _scorer_auc(rows: list[sqlite3.Row]) -> dict[str, float | None]:
    if not rows:
        return {}
    correct = [bool(row["correct"]) for row in rows]
    names: list[str] = []
    for row in rows[:1]:
        names.extend(json.loads(row["scores_json"]).keys())
    aucs: dict[str, float | None] = {}
    for name in names:
        values = [float(json.loads(row["scores_json"])[name]) for row in rows]
        aucs[name] = rank_auc(values, correct)
    aucs["consensus"] = rank_auc([float(row["confidence"]) for row in rows], correct)
    return aucs


def _round_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for key, value in metrics.items():
        result[key] = round(value, 6) if isinstance(value, float) else value
    return result


def _workspace_summary(rows: list[sqlite3.Row]) -> dict[str, Any]:
    counts = {"total": len(rows), "auto_accept": 0, "review": 0, "hold": 0, "reviewed": 0}
    agreement_total = 0
    agreement_matches = 0
    pending_attention = 0
    for row in rows:
        counts[row["tier"]] += 1
        if row["review_decision"] is not None:
            counts["reviewed"] += 1
            if row["review_decision"] != "unsure":
                agreement_total += 1
                if (row["review_decision"] == "correct") == bool(row["correct"]):
                    agreement_matches += 1
        elif row["tier"] in ("review", "hold"):
            pending_attention += 1
    counts["pending_attention"] = pending_attention
    counts["review_agreement"] = {
        "matches": agreement_matches,
        "total": agreement_total,
        "rate": agreement_matches / agreement_total if agreement_total else None,
    }
    return counts


def overview(connection: sqlite3.Connection) -> dict[str, Any]:
    run = active_run(connection)
    policy, policy_row = active_policy(connection, run["id"])
    run_meta = _run_payload(run)
    rows = connection.execute(ITEM_SELECT + " WHERE i.run_id = ? ORDER BY i.id", (run["id"],)).fetchall()
    test_rows = [row for row in rows if row["split"] == "test"]
    metrics, curve, comparison = _evaluate(test_rows, policy)
    recent = connection.execute(
        ITEM_SELECT
        + """
          WHERE i.run_id = ? AND i.tier IN ('hold', 'review') AND r.item_id IS NULL
          ORDER BY CASE i.tier WHEN 'hold' THEN 0 ELSE 1 END, i.confidence ASC, i.id ASC
          LIMIT 4
        """,
        (run["id"],),
    ).fetchall()
    return {
        "run": run_meta,
        "policy": _policy_payload(policy, policy_row),
        "workspace": _workspace_summary(rows),
        "holdout": _round_metrics(metrics),
        "curve": curve,
        "comparison": comparison,
        "scorer_auroc": _scorer_auc(test_rows),
        "recent_items": [serialize_item(row) for row in recent],
        "metric_notes": {
            "selective_risk": "自动通过的回答中，实际错误的占比；越低越好。",
            "review_load": "没有自动放行的占比，包含人工复核与暂缓放行。",
            "error_capture_rate": "所有错误回答中，被人工复核或暂缓放行拦截的占比。",
            "auroc": "以置信度区分正确与错误回答的排序能力；0.5 接近随机。",
            "ece": "5 个等宽分箱的期望校准误差；仅 15 道留出题，数值不稳定，仅作描述。",
        },
    }


def simulate_policy(
    connection: sqlite3.Connection,
    accept_budget: float,
    quarantine_budget: float,
) -> dict[str, Any]:
    validate_budgets(accept_budget, quarantine_budget)
    run = active_run(connection)
    rows = connection.execute(ITEM_SELECT + " WHERE i.run_id = ? ORDER BY i.id", (run["id"],)).fetchall()
    dev_rows = [row for row in rows if row["split"] == "dev"]
    test_rows = [row for row in rows if row["split"] == "test"]
    policy = fit_policy([float(row["confidence"]) for row in dev_rows], accept_budget, quarantine_budget)
    metrics, curve, comparison = _evaluate(test_rows, policy)
    return {
        "policy": policy.to_dict(),
        "holdout": _round_metrics(metrics),
        "curve": curve,
        "comparison": comparison,
        "scorer_auroc": _scorer_auc(test_rows),
        "fit_n": len(dev_rows),
        "evaluation_n": len(test_rows),
    }


def apply_policy(
    connection: sqlite3.Connection,
    accept_budget: float,
    quarantine_budget: float,
) -> dict[str, Any]:
    simulation = simulate_policy(connection, accept_budget, quarantine_budget)
    run = active_run(connection)
    policy = Policy(**simulation["policy"])
    db._insert_policy(
        connection,
        run["id"],
        policy,
        {
            "source": "policy_lab",
            "holdout_snapshot": simulation["holdout"],
        },
    )
    db._retier(connection, run["id"], policy)
    connection.commit()
    return overview(connection)
