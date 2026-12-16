"""Court rulings R2-R5: the calculator fails closed on eligibility, defaults and cost.

Each test replays a demonstration from the product-court review of HEAD 8d24201, where
a validated claim reached GREEN or full dollar value without the evidence to earn it.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from value_evidence.contract import validate_claim_contract
from value_evidence.dimensions import evaluate_dimensions
from value_evidence.model import evaluate_claim, evaluate_portfolio, validate_claim
from value_evidence.scorecard import render_markdown

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def source(state="accepted", confidence="high", **extra):
    value = {
        "id": f"src-{state}-{confidence}",
        "kind": "product_telemetry",
        "uri": "file://runs/telemetry.json",
        "retrieved_at": "2026-12-01T00:00:00Z",
        "confidence": confidence,
        "validation_state": state,
    }
    value.update(extra)
    return value


def claim(**overrides):
    """A decision-grade claim that earns GREEN; overrides weaken one thing at a time."""
    value = {
        "schema_version": "vef.claim.v1alpha2",
        "id": "p.value",
        "product": "product",
        "outcome_id": "outcome-1",
        "value_type": "cost_avoidance",
        "measurement": {"observed": 10, "unit": "hours"},
        "counterfactual": {"method": "matched_control", "expected_without_product": 30},
        "attribution": {"product_share": 1.0, "competing_factors": ["training"]},
        "financial_model": {"gross_value": 10000, "currency": "USD", "customer_validated": True},
        "evidence": {
            "confidence": "high",
            "sources": [source()],
            "reproducible": True,
            "validation_state": "accepted",
            "value_eligible": True,
        },
        "realization_cost": 1000,
    }
    for key, update in overrides.items():
        if isinstance(update, dict) and isinstance(value.get(key), dict):
            value[key] = {**value[key], **update}
        else:
            value[key] = update
    return value


def test_baseline_fixture_is_valid_green_and_counted():
    item = claim()
    assert validate_claim_contract(item) == []
    result = evaluate_claim(item)
    assert result["rating"] == "green"
    assert result["status"] == "counted"


# --- R2: eligibility and source confidence ---------------------------------------


def test_self_declared_hypothesis_cannot_be_green_or_counted():
    """Court C1: a hypothesis sourced to 'trust-me' scored GREEN at $8.5M."""
    item = claim(
        evidence={
            "sources": ["trust-me"],
            "validation_state": "hypothesis",
            "value_eligible": False,
        }
    )
    assert validate_claim_contract(item) == []
    result = evaluate_claim(item)
    assert result["rating"] != "green"
    assert result["status"] == "directional"
    portfolio = evaluate_portfolio([item])
    assert portfolio["totals"]["confidence_adjusted_value"] == 0
    assert portfolio["directional_totals"]["confidence_adjusted_value"] == 8500


@pytest.mark.parametrize("state", ["hypothesis", "candidate", "reviewed"])
def test_unaccepted_claims_are_directional(state):
    item = claim(evidence={"validation_state": state, "value_eligible": False})
    result = evaluate_claim(item)
    assert result["status"] == "directional"
    assert result["rating"] != "green"


def test_eligible_claim_resting_on_a_rejected_source_is_invalid():
    """Court C1: value_eligible and accepted, but the only source was rejected."""
    item = claim(evidence={"sources": [source("rejected", "unverified")]})
    errors = validate_claim_contract(item)
    assert any("accepted source at medium or high" in e for e in errors)


def test_claim_confidence_is_capped_by_its_best_accepted_source():
    item = claim(evidence={"sources": [source("accepted", "medium")]})
    result = evaluate_claim(item)
    assert result["stated_confidence"] == "high"
    assert result["applied_confidence"] == "medium"
    assert "capped at medium" in result["confidence_cap"]
    assert result["confidence_adjusted_value"] == 6000
    assert result["rating"] != "green"


def test_unaccepted_sources_lend_at_most_low_confidence():
    item = claim(
        evidence={
            "sources": [source("reviewed", "high")],
            "validation_state": "candidate",
            "value_eligible": False,
        }
    )
    result = evaluate_claim(item)
    assert result["applied_confidence"] == "low"
    assert result["confidence_adjusted_value"] == 2500


# --- R3: defaults are recorded and cannot pass as observation ---------------------


def human_ops(**inputs):
    return {
        "dimension": "human_operational_cost_avoided",
        "inputs": {"signals_not_requiring_human_review": 100000, **inputs},
        "source": "triage log",
        "confidence": "high",
        "evidence_basis": "observed",
    }


def test_defaults_labelled_observed_are_recorded_and_downgraded():
    """Court C3: benchmark defaults labelled 'observed' produced a GREEN $1.5M."""
    [line] = evaluate_dimensions([human_ops()])
    assert set(line["applied_defaults"]) == {
        "avg_triage_minutes_per_signal",
        "avg_investigation_minutes_per_signal",
        "loaded_hourly_rate_usd",
        "human_touch_rate",
    }
    assert all(entry["source"] for entry in line["applied_defaults"].values())
    assert line["stated_evidence_basis"] == "observed"
    assert line["evidence_basis"] == "industry_benchmark"

    gross = line["value_usd"]
    item = claim(financial_model={"gross_value": gross, "value_dimensions": [human_ops()]})
    result = evaluate_claim(item)
    assert result["rating"] != "green"
    assert any("benchmark defaults applied" in gap for gap in result["gaps"])


def test_fully_supplied_inputs_keep_the_observed_basis():
    supplied = human_ops(
        avg_triage_minutes_per_signal=2,
        avg_investigation_minutes_per_signal=10,
        loaded_hourly_rate_usd=90,
        human_touch_rate=0.2,
    )
    [line] = evaluate_dimensions([supplied])
    assert line["applied_defaults"] == {}
    assert line["evidence_basis"] == "observed"


def test_downstream_impact_is_never_observed():
    downstream = {
        "dimension": "downstream_business_impact",
        "inputs": {"support_ticket_cost_usd": 20, "tickets_avoided": 10},
        "source": "support estimate",
        "confidence": "high",
        "evidence_basis": "observed",
    }
    [line] = evaluate_dimensions([downstream])
    assert line["evidence_basis"] == "estimated"


def test_okv_records_only_the_defaults_its_active_paths_use():
    okv = {
        "dimension": "organizational_knowledge_value",
        "inputs": {"decisions_informed_per_period": 10},
        "source": "decision log",
        "confidence": "medium",
        "evidence_basis": "observed",
    }
    [line] = evaluate_dimensions([okv])
    assert set(line["applied_defaults"]) == {
        "avg_decision_time_saved_minutes",
        "loaded_hourly_rate_usd",
    }


# --- R4: realization cost --------------------------------------------------------


def test_effort_cannot_be_left_out_of_realization_cost():
    """Court C4: 10,000 hours at $200 with realization_cost 0 scored GREEN."""
    effort = [{"lifecycle": "initial", "hours": 10000, "loaded_rate_usd": 200}]
    item = claim(financial_model={"engineering_effort": effort}, realization_cost=0)
    errors = validate_claim(item)
    assert any("less than the engineering effort" in e for e in errors)
    assert (
        validate_claim(
            claim(financial_model={"engineering_effort": effort}, realization_cost=2_000_000)
        )
        == []
    )


def test_unknown_cost_is_expressible_and_fails_closed():
    item = claim(
        evidence={"validation_state": "candidate", "value_eligible": False},
        realization_cost=None,
    )
    assert validate_claim_contract(item) == []
    result = evaluate_claim(item)
    assert result["realization_cost"] is None
    assert result["net_value"] is None
    assert result["value_leverage"] is None
    assert "realization cost is unknown" in result["gaps"]
    assert result["rating"] == "red"


def test_unknown_cost_alone_forces_red():
    """ADR 0002: a claim that would otherwise be amber is red while its cost is unknown."""
    known = claim(evidence={"validation_state": "candidate", "value_eligible": False})
    assert evaluate_claim(known)["rating"] == "amber"
    unknown = copy.deepcopy(known)
    unknown["realization_cost"] = None
    result = evaluate_claim(unknown)
    assert result["rating"] == "red"
    assert len(result["gaps"]) <= 2


def test_an_eligible_claim_must_state_its_cost():
    errors = validate_claim_contract(claim(realization_cost=None))
    assert any("realization_cost" in e for e in errors)


def test_unknown_cost_makes_counted_net_value_unknown():
    known = claim(id="known")
    unknown = claim(id="unknown", outcome_id="outcome-2")
    unknown["realization_cost"] = None
    totals = evaluate_portfolio([known, unknown])["totals"]
    assert totals["net_value"] is None
    assert totals["unknown_cost_claims"] == 1


def test_zero_or_partial_cost_cannot_be_green():
    assert evaluate_claim(claim(realization_cost=0))["rating"] != "green"
    partial = claim(realization_cost_detail={"fully_loaded": False})
    result = evaluate_claim(partial)
    assert result["rating"] != "green"
    assert "realization cost is not fully loaded" in result["gaps"]


# --- R5: states in totals and on the card -----------------------------------------


@pytest.mark.parametrize("state", ["expired", "rejected"])
def test_expired_and_rejected_claims_are_red_and_excluded(state):
    item = claim(evidence={"validation_state": state, "value_eligible": False})
    result = evaluate_claim(item)
    assert result["rating"] == "red"
    assert result["status"] == "excluded"
    portfolio = evaluate_portfolio([item])
    assert portfolio["totals"]["confidence_adjusted_value"] == 0
    assert portfolio["directional_totals"]["confidence_adjusted_value"] == 0
    assert portfolio["counts"]["excluded"] == 1


def test_scorecard_shows_state_status_and_unknown_cost():
    item = claim(
        evidence={"validation_state": "candidate", "value_eligible": False},
        realization_cost=None,
    )
    for audience in ("customer", "red-hat"):
        card = render_markdown(evaluate_portfolio([item]), audience)
        assert "(candidate; directional, not counted)" in card
        assert "Cost to realize: **unknown**" in card
        assert "0 of 1" in card


def test_readme_quick_start_counts_no_unaccepted_value():
    """Court C6: the README quick start showed $246 from an expired claim."""
    claims = json.loads((EXAMPLES / "claims.json").read_text())["claims"]
    portfolio = evaluate_portfolio(copy.deepcopy(claims))
    assert portfolio["totals"]["confidence_adjusted_value"] == 0
    assert portfolio["counts"]["counted"] == 0


def test_synthetic_accepted_example_is_the_one_counted_green_claim():
    claims = json.loads((EXAMPLES / "synthetic-accepted-claim.json").read_text())["claims"]
    assert all(validate_claim_contract(c) == [] for c in claims)
    [result] = evaluate_portfolio(claims)["claims"]
    assert result["rating"] == "green"
    assert result["status"] == "counted"
