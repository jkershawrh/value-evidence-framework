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
    validate_claim,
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


# --- outcome windows: one outcome may not be claimed twice for the same time -------


def windowed(claim_id, start, end, share=1.0, outcome="cluster-ops-hours"):
    item = claim(
        id=claim_id,
        outcome_id=outcome,
        attribution={"product_share": share, "competing_factors": ["seasonality"]},
    )
    if start is not None:
        item["measurement"]["period_start"] = start
        item["measurement"]["period_end"] = end
    return item


def test_one_outcome_over_consecutive_periods_is_not_double_counting():
    """Back-to-back windows share an outcome ID without adding their shares."""
    claims = [
        windowed("p.nov", "2026-11-01", "2026-12-01"),
        windowed("p.dec", "2026-12-01", "2027-01-01"),
    ]
    assert portfolio_errors(claims) == []


def test_one_outcome_over_overlapping_periods_is_rejected():
    claims = [
        windowed("p.nov", "2026-11-01", "2026-12-01"),
        windowed("p.mid", "2026-11-15T00:00:00Z", "2026-12-15T00:00:00Z"),
    ]
    errors = portfolio_errors(claims)
    assert len(errors) == 1
    assert "overlapping periods" in errors[0]
    assert "claims p.mid, p.nov" in errors[0]


def test_overlapping_shares_that_fit_within_100_percent_are_allowed():
    claims = [
        windowed("a.nov", "2026-11-01", "2026-12-01", share=0.6),
        windowed("b.nov", "2026-11-10", "2026-11-20", share=0.4),
    ]
    assert portfolio_errors(claims) == []
    claims.append(windowed("c.mid", "2026-11-15", "2026-11-16", share=0.1))
    assert any("1.10" in e for e in portfolio_errors(claims))


def test_a_claim_without_a_window_overlaps_every_period():
    """Fail closed: an unstated period could be any period."""
    claims = [
        windowed("p.nov", "2026-11-01", "2026-12-01"),
        windowed("p.open", None, None),
    ]
    assert any("p.nov, p.open" in e for e in portfolio_errors(claims))


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        ("2026-11-01", None, "period_end must be an ISO 8601 date"),
        ("2026-11-01T00:00:00", "2026-11-02", "period_start must be an ISO 8601 date"),
        ("2026-11-02", "2026-11-01", "must be after"),
        ("yesterday", "2026-11-01", "period_start must be an ISO 8601 date"),
    ],
)
def test_malformed_windows_are_rejected(start, end, message):
    item = windowed("p.bad", start, end)
    assert any(message in e for e in validate_claim(item))


def test_window_must_agree_with_period_days():
    item = windowed("p.day", "2026-11-01T00:00:00Z", "2026-11-02T00:30:00Z")
    item["financial_model"]["period_days"] = 1
    assert validate_claim(item) == []  # within the one-hour tolerance
    item["measurement"]["period_end"] = "2026-11-08T00:00:00Z"
    assert any("must agree within one hour" in e for e in validate_claim(item))
