"""SQLite schema, connection helpers, and demo bootstrap."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .policy import Policy, classify, fit_policy


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    model_provider TEXT NOT NULL,
    model_name TEXT NOT NULL,
    run_json TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    question_id TEXT NOT NULL,
    split TEXT NOT NULL CHECK (split IN ('dev', 'test')),
    category TEXT NOT NULL,
    question TEXT NOT NULL,
    context TEXT NOT NULL,
    gold_answer TEXT NOT NULL,
    accepted_answers_json TEXT NOT NULL,
    response TEXT NOT NULL,
    sampled_responses_json TEXT NOT NULL,
    scores_json TEXT NOT NULL,
    confidence REAL NOT NULL,
    correct INTEGER NOT NULL CHECK (correct IN (0, 1)),
    grader TEXT NOT NULL,
    tier TEXT NOT NULL CHECK (tier IN ('auto_accept', 'review', 'hold')),
    UNIQUE (run_id, question_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    decision TEXT NOT NULL CHECK (decision IN ('correct', 'incorrect', 'unsure')),
    corrected_answer TEXT,
    note TEXT,
    reviewer TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS review_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    event_json TEXT NOT NULL,
    reviewer TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    accept_budget REAL NOT NULL,
    quarantine_budget REAL NOT NULL,
    accept_threshold REAL NOT NULL,
    hold_threshold REAL NOT NULL,
    fit_split TEXT NOT NULL DEFAULT 'dev',
    created_at TEXT NOT NULL,
    applied INTEGER NOT NULL DEFAULT 1,
    meta_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_items_run_tier ON items(run_id, tier);
CREATE INDEX IF NOT EXISTS idx_review_events_item ON review_events(item_id, id);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    target = str(db_path) if db_path is not None else str(config.get_db_path())
    if target == ":memory:":
        connection = sqlite3.connect(":memory:", check_same_thread=False)
    else:
        path = Path(target).expanduser().resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=30, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    connection.commit()


def _insert_policy(connection: sqlite3.Connection, run_id: str, policy: Policy, meta: dict[str, Any]) -> int:
    connection.execute("UPDATE policies SET applied = 0 WHERE run_id = ?", (run_id,))
    cursor = connection.execute(
        """
        INSERT INTO policies (
            run_id, accept_budget, quarantine_budget, accept_threshold,
            hold_threshold, fit_split, created_at, applied, meta_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
        """,
        (
            run_id,
            policy.accept_budget,
            policy.quarantine_budget,
            policy.accept_threshold,
            policy.hold_threshold,
            policy.fit_split,
            utc_now(),
            json.dumps(meta, ensure_ascii=False),
        ),
    )
    return int(cursor.lastrowid)


def _retier(connection: sqlite3.Connection, run_id: str, policy: Policy) -> None:
    rows = connection.execute(
        "SELECT id, confidence FROM items WHERE run_id = ?",
        (run_id,),
    ).fetchall()
    connection.executemany(
        "UPDATE items SET tier = ? WHERE id = ?",
        [(classify(float(row["confidence"]), policy), int(row["id"])) for row in rows],
    )


def seed_from_artifact(connection: sqlite3.Connection, artifact: dict[str, Any]) -> bool:
    """Insert one evaluated run when the database is empty.

    Returns ``True`` when rows were added and ``False`` when the database already
    had a run. The function is intentionally idempotent for local quickstart.
    """

    init_db(connection)
    existing = connection.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
    if existing:
        return False

    run = artifact["run"]
    items = artifact["items"]
    default_policy = artifact["default_policy"]
    run_id = str(run["id"])

    connection.execute(
        """
        INSERT INTO runs (id, name, created_at, model_provider, model_name, run_json, active)
        VALUES (?, ?, ?, ?, ?, ?, 1)
        """,
        (
            run_id,
            run["name"],
            run["created_at"],
            run["model"]["provider"],
            run["model"]["name"],
            json.dumps(run, ensure_ascii=False),
        ),
    )

    dev_scores = [float(item["confidence"]) for item in items if item["split"] == "dev"]
    policy = fit_policy(
        dev_scores,
        float(default_policy["accept_budget"]),
        float(default_policy["quarantine_budget"]),
    )

    for item in items:
        connection.execute(
            """
            INSERT INTO items (
                run_id, question_id, split, category, question, context,
                gold_answer, accepted_answers_json, response, sampled_responses_json,
                scores_json, confidence, correct, grader, tier
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                item["question_id"],
                item["split"],
                item["category"],
                item["question"],
                item["context"],
                item["gold_answer"],
                json.dumps(item["accepted_answers"], ensure_ascii=False),
                item["response"],
                json.dumps(item["sampled_responses"], ensure_ascii=False),
                json.dumps(item["scores"], ensure_ascii=False),
                float(item["confidence"]),
                1 if item["correct"] else 0,
                item["grader"],
                classify(float(item["confidence"]), policy),
            ),
        )
    _insert_policy(connection, run_id, policy, {"source": "seed", "artifact": "bundled pilot run"})
    connection.commit()
    return True


def ensure_seeded(
    db_path: str | Path | None = None,
    artifact_path: str | Path | None = None,
) -> None:
    path = Path(artifact_path or config.get_run_path())
    with path.open("r", encoding="utf-8") as handle:
        artifact = json.load(handle)
    connection = connect(db_path)
    try:
        seed_from_artifact(connection, artifact)
    finally:
        connection.close()
