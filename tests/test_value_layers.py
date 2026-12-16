"""Claim period, gross-value consistency, per-dimension confidence and undiscounted costs."""

import pytest

from value_evidence.dimensions import InfrastructureCostAvoided, evaluate_dimensions
from value_evidence.economics import build_financial_model
from value_evidence.model import evaluate_claim, validate_claim

INFRA = {"units_avoided": 1, "hardware_cost_per_unit_usd": 36500, "power_watts": 0}
HCO = {"fte_displaced": 1, "annual_loaded_cost_per_fte_usd": 100000}
SOURCE = {
    "id": "s",
    "kind": "product_telemetry",
    "uri": "file://runs/s.json",
    "retrieved_at": "2026-12-01T00:00:00Z",
    "confidence": "high",
    "validation_state": "accepted",
}


def dim(kind, inputs, confidence="high", basis="observed"):
    return {
        "dimension": kind,
        "inputs": inputs,
        "source": "test",
        "confidence": confidence,
        "evidence_basis": basis,
    }


def claim(dimensions, gross, period_days=1, confidence="high", share=1.0, cost=0):
    financial = {
        "gross_value": gross,
        "currency": "USD",
        "customer_validated": True,
        "value_dimensions": dimensions,
    }
    if period_days is not None:
        financial["period_days"] = period_days
    return {
        "id": "p.claim",
        "product": "product",
        "outcome_id": "outcome-1",
        "value_type": "cost_avoidance",
        "measurement": {"observed": 1, "unit": "x"},
        "counterfactual": {"method": "matched_control", "expected_without_product": 2},
        "attribution": {"product_share": share, "competing_factors": ["other"]},
        "financial_model": financial,
        "evidence": {
            "confidence": confidence,
            "sources": [dict(SOURCE)],
            "reproducible": True,
            "validation_state": "accepted",
            "value_eligible": True,
        },
        "realization_cost": cost,
    }


def observed(value, confidence="high"):
    return dim("inference_cost_avoided", {"observed_cost_difference_usd": value}, confidence)


# --- claim period -----------------------------------------------------------


def test_annual_infrastructure_is_scaled_to_the_claim_period():
    # 36,500 capex over the default 3-year amortization = 12,166.67/year = 33.33/day
    annual = InfrastructureCostAvoided.calculate(INFRA)
    assert annual == 12166.67
    [one_day] = evaluate_dimensions([dim("infrastructure_cost_avoided", INFRA)], period_days=1)
    assert one_day["value_usd"] == 33.33
    assert "1/365" in one_day["period_basis"]


def test_rate_dimension_without_period_fails_validation():
    errors = validate_claim(claim([dim("infrastructure_cost_avoided", INFRA)], 33.33, None))
    assert any("period_days" in error for error in errors)


def test_window_dimensions_need_no_period():
    assert validate_claim(claim([observed(46)], 46, period_days=None)) == []


@pytest.mark.parametrize("period", [0, -1, "1", True, float("inf")])
def test_invalid_period_is_rejected(period):
    errors = validate_claim(claim([observed(46)], 46, period_days=period))
    assert "financial_model.period_days must be a positive number of days" in errors


def test_rate_scaling_is_capped_at_the_amortization_horizon():
    [year] = evaluate_dimensions([dim("human_cost_of_ownership", HCO)], period_days=365)
    [longer] = evaluate_dimensions([dim("human_cost_of_ownership", HCO)], period_days=1000)
    assert longer["value_usd"] == year["value_usd"]


def test_okv_scales_only_its_daily_paths():
    inputs = {
        "decisions_informed_per_period": 6,
        "avg_decision_time_saved_minutes": 10,
        "loaded_hourly_rate_usd": 60,
        "knowledge_consumers": 365,
        "annual_departure_rate": 1,
        "knowledge_loss_per_departure_usd": 100,
        "knowledge_retention_factor": 1,
    }
    # decisions: 6 x 10 min x $60/h = $60 for the window; retention: $100/day
    [one] = evaluate_dimensions([dim("organizational_knowledge_value", inputs)], period_days=1)
    [seven] = evaluate_dimensions([dim("organizational_knowledge_value", inputs)], period_days=7)
    assert one["value_usd"] == 160.0
    assert seven["value_usd"] == 760.0


# --- gross value consistency --------------------------------------------------


def test_gross_value_must_match_the_dimensions():
    errors = validate_claim(claim([observed(46)], 1_000_000))
    assert any("must equal the sum of the value dimensions" in error for error in errors)


def test_empty_dimension_list_means_no_dimensions():
    assert validate_claim(claim([], 410)) == []


def test_gross_value_allows_one_cent_of_rounding():
    assert validate_claim(claim([observed(46)], 46.01)) == []


def test_cost_dimensions_are_not_netted_into_gross():
    dims = [observed(100), dim("human_cost_of_ownership", HCO)]
    assert validate_claim(claim(dims, 100)) == []
    errors = validate_claim(claim(dims, 100 - evaluate_dimensions(dims, 1)[1]["value_usd"]))
    assert any("must equal" in error for error in errors)


def test_build_financial_model_gross_excludes_costs_and_is_not_floored():
    economics = {
        "period_days": 1,
        "value_dimensions": [observed(10), dim("human_cost_of_ownership", HCO)],
    }
    model, _ = build_financial_model(economics)
    assert model["gross_value"] == 10
    assert model["period_days"] == 1


# --- per-dimension confidence -------------------------------------------------


def test_each_dimension_is_adjusted_at_the_lower_confidence():
    dims = [observed(100, "high"), observed(100, "low"), observed(100, "unverified")]
    result = evaluate_claim(claim(dims, 300, confidence="medium"))
    # medium (0.60) caps the high line; low is 0.25; unverified contributes nothing
    assert result["confidence_adjusted_value"] == pytest.approx(60 + 25 + 0)
    assert [d["effective_confidence"] for d in result["value_dimensions"]] == [
        "medium",
        "low",
        "unverified",
    ]


def test_benchmark_dimensions_cannot_make_a_claim_green():
    dims = [
        dim(
            "inference_cost_avoided",
            {"observed_cost_difference_usd": 50},
            "high",
            "industry_benchmark",
        )
    ]
    result = evaluate_claim(claim(dims, 50))
    assert result["rating"] != "green"
    assert any("not observation" in gap for gap in result["gaps"])


def test_low_confidence_dimension_is_a_gap():
    result = evaluate_claim(claim([observed(50, "low")], 50))
    assert result["rating"] != "green"
    assert any("confidence below medium" in gap for gap in result["gaps"])


def test_observed_high_confidence_dimensions_can_be_green():
    assert evaluate_claim(claim([observed(50)], 50, cost=10))["rating"] == "green"


# --- human cost is a cost -------------------------------------------------------


def test_human_cost_is_neither_attributed_nor_discounted():
    dims = [observed(1000), dim("human_cost_of_ownership", HCO)]
    hco = evaluate_dimensions(dims, 1)[1]["value_usd"]
    strong = evaluate_claim(claim(dims, 1000, confidence="high", share=1.0, cost=10))
    weak = evaluate_claim(claim(dims, 1000, confidence="low", share=0.5, cost=10))
    for result in (strong, weak):
        assert result["dimension_cost"] == hco
        assert result["net_value"] == pytest.approx(result["confidence_adjusted_value"] - 10 - hco)
    assert weak["value_leverage"] == pytest.approx(weak["confidence_adjusted_value"] / (10 + hco))
