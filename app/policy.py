"""Threshold fitting and confidence aggregation.

UQLM owns the uncertainty scorers. This module only turns their confidence
outputs into a transparent triage policy. Thresholds are fit on a development
split; the holdout split is never used to choose them.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Iterable, Mapping


TIERS = ("auto_accept", "review", "hold")
TIER_LABELS = {
    "auto_accept": "自动通过",
    "review": "人工复核",
    "hold": "暂缓放行",
}


@dataclass(frozen=True)
class Policy:
    accept_budget: float
    quarantine_budget: float
    accept_threshold: float
    hold_threshold: float
    fit_split: str = "dev"

    def to_dict(self) -> dict:
        return asdict(self)


def validate_budgets(accept_budget: float, quarantine_budget: float) -> None:
    if not (0.2 <= accept_budget <= 0.9):
        raise ValueError("accept_budget must be between 0.20 and 0.90")
    if not (0.0 <= quarantine_budget <= 0.3):
        raise ValueError("quarantine_budget must be between 0.00 and 0.30")
    if accept_budget + quarantine_budget > 0.9 + 1e-9:
        raise ValueError("accept_budget + quarantine_budget must not exceed 0.90")


def linear_quantile(values: Iterable[float], q: float) -> float:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        raise ValueError("cannot fit a policy on an empty development set")
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * min(max(q, 0.0), 1.0)
    lower = math.floor(position)
    upper = math.ceil(position)
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def fit_policy(dev_confidences: Iterable[float], accept_budget: float, quarantine_budget: float) -> Policy:
    validate_budgets(accept_budget, quarantine_budget)
    scores = [float(score) for score in dev_confidences]
    accept_threshold = linear_quantile(scores, 1.0 - accept_budget)
    hold_threshold = linear_quantile(scores, quarantine_budget) if quarantine_budget > 0 else -1.0
    return Policy(
        accept_budget=float(accept_budget),
        quarantine_budget=float(quarantine_budget),
        accept_threshold=round(accept_threshold, 8),
        hold_threshold=round(hold_threshold, 8),
        fit_split="dev",
    )


def classify(confidence: float, policy: Policy) -> str:
    if confidence >= policy.accept_threshold:
        return "auto_accept"
    if confidence < policy.hold_threshold:
        return "hold"
    return "review"


def combine_scores(scores: Mapping[str, float]) -> float:
    """Unweighted mean of UQLM confidence scores, clipped to [0, 1].

    This is an explicit engineering aggregation, not a new uncertainty scorer.
    """

    values = [float(value) for value in scores.values()]
    if not values:
        raise ValueError("at least one UQLM confidence score is required")
    return min(1.0, max(0.0, sum(values) / len(values)))
