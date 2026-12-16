"""Court rulings R6-R7: method-capped confidence and portfolio guards."""

from __future__ import annotations

import pytest
from test_fail_closed import claim

from value_evidence.model import (
    METHOD_STRENGTH,
    evaluate_claim,
    evaluate_portfolio,
    normalize_outcome_id,
    portfolio_errors,
)
from value_evidence.scorecard import render_markdown

WEAK = [m for m, s in METHOD_STRENGTH.items() if s < METHOD_STRENGTH["historical_baseline"]]
OBSERVED = [m for m, s in METHOD_STRENGTH.items() if s >= METHOD_STRENGTH["historical_baseline"]]


# --- R6: no observed counterfactual, no confidence-adjusted value ----------------


@pytest.mark.parametrize("method", WEAK)
def test_weak_counterfactual_earns_no_adjusted_value(method):
    """Court C2: an assertion at self-declared high kept 85% of $10M."""
    item = claim(
        counterfactual={"method": method},
        evidence={
            "sources": ["self-report"],
            "validation_state": "hypothesis",
            "value_eligible": False,
        },
    )
    result = evaluate_claim(item)
    assert result["applied_confidence"] == "unverified"
    assert result["confidence_adjusted_value"] == 0
    assert f"a {method} counterfactual has no observed comparison" in result["confidence_cap"]
    assert result["rating"] == "red"


@pytest.mark.parametrize("method", OBSERVED)
def test_observed_counterfactuals_keep_their_confidence(method):
    result = evaluate_claim(claim(counterfactual={"method": method}))
    assert result["applied_confidence"] == "high"
    assert result["confidence_cap"] is None


def test_method_and_source_caps_are_both_reported():
    item = claim(
        counterfactual={"method": "modeled_baseline"},
        evidence={
            "sources": [{**claim()["evidence"]["sources"][0], "validation_state": "reviewed"}],
            "validation_state": "candidate",
            "value_eligible": False,
        },
    )
    result = evaluate_claim(item)
    assert result["applied_confidence"] == "unverified"
    assert "modeled_baseline" in result["confidence_cap"]


# --- R7: outcome IDs, duplicates, currencies and periods ---------------------------


@pytest.mark.parametrize(
    "variant",
    ["Incident-Reduction", " incident_reduction ", "INCIDENT REDUCTION", "incident--reduction"],
)
def test_outcome_ids_are_compared_after_normalization(variant):
    assert normalize_outcome_id(variant) == normalize_outcome_id("incident-reduction")


def test_case_variant_outcome_ids_cannot_double_claim():
    """Court C5: 'incident-reduction' and 'Incident-Reduction' each took 100%."""
    first = claim(id="a", outcome_id="incident-reduction")
    second = claim(id="b", outcome_id="Incident-Reduction")
    errors = portfolio_errors([first, second])
    assert any("exceeds 100%" in e and "Incident-Reduction" in e for e in errors)
    with pytest.raises(ValueError, match="exceeds 100%"):
        evaluate_portfolio([first, second])


def test_superseded_claims_do_not_block_their_replacement():
    old = claim(id="old", evidence={"validation_state": "expired", "value_eligible": False})
    new = claim(id="new")
    assert portfolio_errors([old, new]) == []


def test_duplicate_claim_ids_are_rejected():
    first = claim(outcome_id="outcome-a")
    second = claim(outcome_id="outcome-b")
    assert "duplicate claim id(s): p.value" in portfolio_errors([first, second])


def test_currencies_are_never_added_together():
    """Court C5: USD 100 and JPY 1,000,000 were totalled as '$850,085.00'."""
    usd = claim(id="usd", outcome_id="o-usd")
    jpy = claim(
        id="jpy",
        outcome_id="o-jpy",
        financial_model={"currency": "JPY", "gross_value": 1_000_000},
        realization_cost=10_000,
    )
    portfolio = evaluate_portfolio([usd, jpy])
    assert portfolio["totals"]["mixed"] is True
    assert portfolio["totals"]["confidence_adjusted_value"] is None
    by_currency = {g["currency"]: g for g in portfolio["totals_by_group"]}
    assert by_currency["USD"]["confidence_adjusted_value"] == 8500
    assert by_currency["JPY"]["confidence_adjusted_value"] == 850_000
    card = render_markdown(portfolio, "red-hat")
    assert "never added together" in card
    assert "JPY 850,000.00" in card
    assert "$850" not in card
    assert "not measurable across currencies or periods" in card


def test_claim_periods_are_never_added_together():
    day = claim(id="day", outcome_id="o-day", financial_model={"period_days": 1})
    year = claim(id="year", outcome_id="o-year", financial_model={"period_days": 365})
    portfolio = evaluate_portfolio([day, year])
    assert portfolio["totals"]["mixed"] is True
    assert [g["period_days"] for g in portfolio["totals_by_group"]] == [1, 365]


def test_one_currency_and_period_keeps_a_single_total():
    portfolio = evaluate_portfolio(
        [claim(id="a", outcome_id="o-a"), claim(id="b", outcome_id="o-b")]
    )
    assert portfolio["totals"]["mixed"] is False
    assert portfolio["totals"]["confidence_adjusted_value"] == 17000
