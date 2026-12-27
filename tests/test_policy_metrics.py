import pytest

from app.metrics import (
    build_comparison,
    expected_calibration_error,
    rank_auc,
    risk_coverage_curve,
    selective_metrics,
)
from app.policy import Policy, classify, combine_scores, fit_policy, validate_budgets


def test_fit_policy_uses_dev_quantiles():
    policy = fit_policy([0.9, 0.6, 0.2], 0.6, 0.1)
    assert policy.accept_threshold == pytest.approx(0.52)
    assert policy.hold_threshold == pytest.approx(0.28)
    assert policy.fit_split == "dev"


def test_zero_quarantine_budget_keeps_everything_out_of_hold():
    policy = fit_policy([0.9, 0.6, 0.2], 0.6, 0.0)
    assert policy.hold_threshold == -1.0
    assert classify(0.0, policy) == "review"


@pytest.mark.parametrize(
    ("accept_budget", "quarantine_budget"),
    [(0.1, 0.0), (0.85, 0.1), (0.6, -0.1), (0.4, 0.6)],
)
def test_invalid_budgets(accept_budget, quarantine_budget):
    with pytest.raises(ValueError):
        validate_budgets(accept_budget, quarantine_budget)


def test_combine_scores_requires_inputs_and_clips():
    assert combine_scores({"a": 0.2, "b": 0.8}) == pytest.approx(0.5)
    assert combine_scores({"a": 1.2}) == 1.0
    with pytest.raises(ValueError):
        combine_scores({})


def test_rank_auc_handles_ties():
    assert rank_auc([0.9, 0.8, 0.2], [True, False, False]) == pytest.approx(1.0)
    assert rank_auc([0.5, 0.5], [True, False]) == pytest.approx(0.5)
    assert rank_auc([0.5], [True]) is None


def test_ece_is_bounded_and_sensitive_to_miscalibration():
    assert expected_calibration_error([0.9, 0.1], [True, False]) == pytest.approx(0.1)
    assert expected_calibration_error([0.9, 0.1], [False, True]) == pytest.approx(0.9)
    assert expected_calibration_error([], []) is None


def test_selective_metrics_and_random_baseline():
    policy = Policy(0.6, 0.1, 0.52, 0.28)
    items = [
        {"confidence": 0.95, "correct": True},
        {"confidence": 0.72, "correct": False},
        {"confidence": 0.50, "correct": True},
        {"confidence": 0.10, "correct": False},
    ]
    metrics = selective_metrics(items, policy)
    assert metrics["auto_accept_count"] == 2
    assert metrics["coverage"] == pytest.approx(0.5)
    assert metrics["selective_risk"] == pytest.approx(0.5)
    assert metrics["missed_errors"] == 1
    assert metrics["error_capture_rate"] == pytest.approx(0.5)
    assert metrics["review_load"] == pytest.approx(0.5)

    comparison = build_comparison(metrics, metrics["error_rate"])
    random_row = next(row for row in comparison if row["id"] == "random_matched")
    assert random_row["selective_risk"] == pytest.approx(0.5)
    assert random_row["expected"] is True
    assert random_row["missed_errors"] == pytest.approx(1.0)


def test_risk_coverage_curve_is_monotone_in_coverage():
    items = [
        {"confidence": 0.9, "correct": True},
        {"confidence": 0.8, "correct": True},
        {"confidence": 0.1, "correct": False},
    ]
    curve = risk_coverage_curve(items)
    assert [point["coverage"] for point in curve] == pytest.approx([1 / 3, 2 / 3, 1.0])
    assert [point["selective_risk"] for point in curve] == pytest.approx([0.0, 0.0, 1 / 3])
