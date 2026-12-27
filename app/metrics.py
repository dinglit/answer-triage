"""Evaluation metrics for selective prediction and triage policies."""

from __future__ import annotations

from typing import Iterable, Mapping, Sequence

from .policy import Policy, classify


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def rank_auc(confidences: Sequence[float], correct: Sequence[bool]) -> float | None:
    """Mann-Whitney AUROC; ties receive half credit."""

    positives = [float(s) for s, y in zip(confidences, correct) if y]
    negatives = [float(s) for s, y in zip(confidences, correct) if not y]
    if not positives or not negatives:
        return None
    wins = 0.0
    for pos in positives:
        for neg in negatives:
            if pos > neg:
                wins += 1.0
            elif pos == neg:
                wins += 0.5
    return wins / (len(positives) * len(negatives))


def expected_calibration_error(
    confidences: Sequence[float],
    correct: Sequence[bool],
    n_bins: int = 5,
) -> float | None:
    """Equal-width ECE; descriptive only on a small pilot split."""

    if not confidences:
        return None
    buckets: list[list[tuple[float, float]]] = [[] for _ in range(n_bins)]
    for confidence, label in zip(confidences, correct):
        index = min(n_bins - 1, max(0, int(float(confidence) * n_bins)))
        buckets[index].append((float(confidence), 1.0 if label else 0.0))
    total = len(confidences)
    return sum(
        len(bucket) / total * abs(_mean([p[0] for p in bucket]) - _mean([p[1] for p in bucket]))
        for bucket in buckets
        if bucket
    )


def selective_metrics(items: Sequence[Mapping], policy: Policy) -> dict:
    """Evaluate a fitted policy on items carrying ``confidence`` and ``correct``."""

    if not items:
        raise ValueError("cannot evaluate an empty split")
    confidences = [float(item["confidence"]) for item in items]
    correct = [bool(item["correct"]) for item in items]
    tiers = [classify(score, policy) for score in confidences]
    auto_indices = [i for i, tier in enumerate(tiers) if tier == "auto_accept"]
    review_count = sum(tier == "review" for tier in tiers)
    hold_count = sum(tier == "hold" for tier in tiers)
    total = len(items)
    total_errors = sum(not label for label in correct)
    auto_errors = sum(not correct[i] for i in auto_indices)
    auto_count = len(auto_indices)
    coverage = auto_count / total
    selective_risk = auto_errors / auto_count if auto_count else None
    error_capture = 1.0 - auto_errors / total_errors if total_errors else None
    accuracy = sum(correct) / total
    return {
        "n": total,
        "accuracy": accuracy,
        "error_rate": 1.0 - accuracy,
        "auto_accept_count": auto_count,
        "review_count": review_count,
        "hold_count": hold_count,
        "coverage": coverage,
        "review_share": review_count / total,
        "hold_share": hold_count / total,
        "review_load": 1.0 - coverage,
        "selective_risk": selective_risk,
        "missed_errors": auto_errors,
        "total_errors": total_errors,
        "error_capture_rate": error_capture,
        "auroc": rank_auc(confidences, correct),
        "ece": expected_calibration_error(confidences, correct),
    }


def risk_coverage_curve(items: Sequence[Mapping]) -> list[dict]:
    """Selective risk as the top-k most confident answers are auto-released."""

    if not items:
        return []
    ordered = sorted(items, key=lambda item: float(item["confidence"]), reverse=True)
    errors = 0
    curve: list[dict] = []
    for k, item in enumerate(ordered, start=1):
        errors += int(not bool(item["correct"]))
        curve.append(
            {
                "coverage": k / len(ordered),
                "selective_risk": errors / k,
                "accepted": k,
                "errors": errors,
            }
        )
    return curve


def build_comparison(metrics: Mapping, error_rate: float) -> list[dict]:
    """Compare active triage with no triage and random acceptance at equal coverage."""

    coverage = float(metrics["coverage"])
    return [
        {
            "id": "all_release",
            "label": "全部直接放行",
            "coverage": 1.0,
            "selective_risk": error_rate,
            "review_load": 0.0,
            "missed_errors": float(metrics["total_errors"]),
            "expected": False,
        },
        {
            "id": "random_matched",
            "label": "随机放行 · 同覆盖率",
            "coverage": coverage,
            "selective_risk": error_rate if coverage > 0 else None,
            "review_load": 1.0 - coverage,
            "missed_errors": float(metrics["total_errors"]) * coverage,
            "expected": True,
        },
        {
            "id": "uncertainty",
            "label": "AnswerTriage · 不确定性分流",
            "coverage": coverage,
            "selective_risk": metrics["selective_risk"],
            "review_load": metrics["review_load"],
            "missed_errors": float(metrics["missed_errors"]),
            "expected": False,
        },
    ]
