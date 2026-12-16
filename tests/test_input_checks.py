"""Value-dimension schema enforcement, numeric input checks and product-neutral ledgers."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from value_evidence.contract import validate_claim_contract
from value_evidence.dimensions import validate_dimension
from value_evidence.model import evaluate_claim, evaluate_portfolio, validate_claim
from value_evidence.scorecard import render_markdown

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
DIMENSIONS = json.loads((EXAMPLES / "synthetic-value-dimensions-claim.json").read_text())


def dimensions_claim():
    return copy.deepcopy(DIMENSIONS["claims"][0])


def ledger(calls):
    return {
        "total_signals": 10,
        "ai_eligible_signals": 6,
        "actual_ai_calls": calls,
        "routes": [
            {"route": "rules", "signal_count": 4, "ai_eligible": False, "ai_calls": 0},
            {"route": "model", "signal_count": 6, "ai_eligible": True, "ai_calls": calls},
        ],
    }


# --- value-dimensions schema ------------------------------------------------------


def test_published_dimensions_schema_accepts_notes_and_the_example():
    claim = dimensions_claim()
    claim["financial_model"]["value_dimensions"][0]["_notes"] = "free-form annotation"
    assert validate_claim_contract(claim) == []


@pytest.mark.parametrize(
    ("index", "inputs"),
    [
        (0, {"calls_avoided": 10}),  # inference: a call count without a price
        (2, {"tickets_avoided": 3}),  # downstream: half an impact pair
    ],
)
def test_dimension_inputs_are_checked_against_their_type(index, inputs):
    claim = dimensions_claim()
    claim["financial_model"]["value_dimensions"][index]["inputs"] = inputs
    errors = validate_claim_contract(claim)
    assert any(f"value_dimensions.{index}.inputs" in e for e in errors)


def test_unknown_dimension_fields_are_rejected():
    claim = dimensions_claim()
    claim["financial_model"]["value_dimensions"][1]["confidense"] = "high"
    assert any("confidense" in e for e in validate_claim_contract(claim))


# --- numeric inputs --------------------------------------------------------------


@pytest.mark.parametrize("value", [True, False, float("nan"), float("inf")])
def test_booleans_and_non_finite_values_are_not_numbers(value):
    line = {
        "dimension": "inference_cost_avoided",
        "inputs": {"calls_avoided": value, "cost_per_call_usd": 1},
        "source": "s",
        "confidence": "high",
        "evidence_basis": "observed",
    }
    assert "inputs.calls_avoided must be a non-negative number" in validate_dimension(line)


# --- route ledgers and the scorecard ----------------------------------------------


def ledger_claim(**measurement):
    return {
        "id": "p.calls",
        "product": "example-product",
        "outcome_id": "o",
        "value_type": "cost_avoidance",
        "measurement": {"observed": 1, "unit": "calls", **measurement},
        "counterfactual": {"method": "matched_control", "expected_without_product": 6},
        "attribution": {"product_share": 1.0, "competing_factors": ["mix"]},
        "financial_model": {"gross_value": 1, "currency": "USD", "customer_validated": False},
        "evidence": {
            "confidence": "low",
            "sources": ["ledger"],
            "reproducible": True,
            "validation_state": "candidate",
            "value_eligible": False,
        },
        "realization_cost": 1,
    }


@pytest.mark.parametrize("name", ["product_route_ledger", "cascade_route_ledger"])
def test_product_ledger_under_either_name(name):
    claim = ledger_claim(baseline_route_ledger=ledger(6), **{name: ledger(2)})
    assert validate_claim(claim) == []
    usage = evaluate_claim(claim)["ai_usage"]
    assert usage["product_ai_calls"] == 2
    assert usage["cascade_ai_calls"] == 2  # deprecated alias


def test_both_ledger_names_at_once_are_rejected():
    claim = ledger_claim(product_route_ledger=ledger(2), cascade_route_ledger=ledger(2))
    assert any("supply one" in e for e in validate_claim(claim))


def test_scorecard_names_the_product_and_survives_a_missing_product_ledger():
    claim = ledger_claim(baseline_route_ledger=ledger(6))
    card = render_markdown(evaluate_portfolio([claim]), "red-hat")
    assert "AI calls with example-product: **unknown**" in card
    assert "Cascade" not in card
