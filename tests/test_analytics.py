"""Unit tests for Analytics validity gate, verdict wording, and rupee simulator."""
from policypaisa.dashboard_data import check_eval_validity, compute_verdict, simulate_rupees


def test_validity_gate_rejects_incomplete_baseline():
    rows = [
        {"config": "baseline", "llm_calls": 0, "answer_acc": 0.0, "var_cost_per_conv": 3e-5},
        {"config": "full", "llm_calls": 12, "answer_acc": 1.0, "var_cost_per_conv": 5e-4, "saving_var_pct": -1565.7},
    ]
    gate = check_eval_validity(rows)
    assert gate["valid"] is False
    assert "0 LLM calls" in gate["reason"]


def test_validity_gate_accepts_healthy_baseline():
    rows = [
        {"config": "baseline", "llm_calls": 20, "answer_acc": 0.9, "var_cost_per_conv": 0.002},
        {"config": "full", "llm_calls": 6, "answer_acc": 0.95, "var_cost_per_conv": 0.0005, "saving_var_pct": 75.0},
    ]
    gate = check_eval_validity(rows)
    assert gate["valid"] is True


def test_verdict_withholds_savings_when_invalid():
    rows = [
        {"config": "baseline", "llm_calls": 0, "answer_acc": 0.0, "var_cost_per_conv": 3e-5},
        {"config": "full", "llm_calls": 12, "answer_acc": 1.0, "var_cost_per_conv": 5e-4, "saving_var_pct": -1565.7},
    ]
    v = compute_verdict(rows)
    assert v["valid"] is False
    assert "withheld" in v["cost_sentence"].lower()
    assert "withheld" in v["acc_sentence"].lower()


def test_verdict_includes_accuracy_with_savings_when_valid():
    rows = [
        {"config": "baseline", "llm_calls": 20, "answer_acc": 0.9, "var_cost_per_conv": 0.002},
        {"config": "full", "llm_calls": 6, "answer_acc": 0.95, "var_cost_per_conv": 0.0005, "saving_var_pct": 75.0},
    ]
    v = compute_verdict(rows, [{"cache": "guarded", "wrong_reuses": 0}, {"cache": "naive", "wrong_reuses": 10}])
    assert v["valid"] is True
    assert "95.0% accuracy" in v["headline"]
    assert "90.0% baseline" in v["headline"]
    assert "0 wrong reuses" in v["cache_sentence"]


def test_simulator_arithmetic_is_consistent():
    sim = simulate_rupees(0.002, 0.0005, convs_per_month=10000, usd_to_inr=85.0)
    assert sim["baseline_monthly_inr"] == 1700.0
    assert sim["optimised_monthly_inr"] == 425.0
    assert sim["saved_monthly_inr"] == 1275.0
    assert sim["saved_yearly_inr"] == 15300.0
