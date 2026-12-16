"""ADR 0002: calibrated numbers change only through a decision record.

A failure here means a calibrated value changed. If that was intended, record it in a new or
amended ADR and CHANGELOG entry, bump the minor version, then update this test.
"""

from decimal import Decimal

from value_evidence.dimensions import DIMENSION_DEFAULTS
from value_evidence.model import AMBER_MAX_GAPS, CONFIDENCE_FACTORS, METHOD_STRENGTH


def test_confidence_factors_are_pinned():
    assert CONFIDENCE_FACTORS == {
        "unverified": Decimal(0),
        "low": Decimal("0.25"),
        "medium": Decimal("0.60"),
        "high": Decimal("0.85"),
    }


def test_rating_rules_are_pinned():
    assert AMBER_MAX_GAPS == 2
    assert list(METHOD_STRENGTH) == [
        "assertion",
        "expert_estimate",
        "modeled_baseline",
        "historical_baseline",
        "interrupted_time_series",
        "difference_in_differences",
        "matched_control",
        "randomized_or_phased",
    ]


def test_default_values_are_pinned():
    values = {
        (dimension, name): spec["value"]
        for dimension, inputs in DIMENSION_DEFAULTS.items()
        for name, spec in inputs.items()
    }
    assert values == {
        ("infrastructure_cost_avoided", "cost_per_kwh"): 0.134,
        ("infrastructure_cost_avoided", "pue_factor"): 1.56,
        ("infrastructure_cost_avoided", "amortization_years"): 3,
        ("human_operational_cost_avoided", "avg_triage_minutes_per_signal"): 3.0,
        ("human_operational_cost_avoided", "avg_investigation_minutes_per_signal"): 15.0,
        ("human_operational_cost_avoided", "loaded_hourly_rate_usd"): 85.0,
        ("human_operational_cost_avoided", "human_touch_rate"): 0.30,
        ("incident_response_value", "baseline_mttr_minutes"): 60.0,
        ("organizational_knowledge_value", "loaded_hourly_rate_usd"): 85.0,
        ("organizational_knowledge_value", "avg_decision_time_saved_minutes"): 15.0,
        ("organizational_knowledge_value", "onboarding_weeks_baseline"): 12.0,
        ("organizational_knowledge_value", "onboarding_weeks_reduction_fraction"): 0.25,
        ("organizational_knowledge_value", "new_hire_loaded_cost_per_week_usd"): 3400.0,
        ("organizational_knowledge_value", "knowledge_loss_per_departure_usd"): 50000.0,
        ("organizational_knowledge_value", "annual_departure_rate"): 0.13,
        ("organizational_knowledge_value", "knowledge_retention_factor"): 0.50,
        ("human_cost_of_ownership", "reskilling_cost_per_fte_usd"): 24800.0,
        ("human_cost_of_ownership", "transition_months"): 6.0,
        ("human_cost_of_ownership", "productivity_loss_during_transition"): 0.20,
        ("human_cost_of_ownership", "attrition_risk"): 0.15,
        ("human_cost_of_ownership", "replacement_cost_factor"): 0.50,
        ("human_cost_of_ownership", "amortization_days"): 365,
    }


def test_every_default_states_a_basis():
    for inputs in DIMENSION_DEFAULTS.values():
        for spec in inputs.values():
            assert spec["source"].strip()


def test_only_checked_citations_are_presented_as_sources():
    """ADR 0002 amendment: every default except the two checked ones is a labelled assumption."""
    cited = {
        (dimension, name)
        for dimension, inputs in DIMENSION_DEFAULTS.items()
        for name, spec in inputs.items()
        if not spec["source"].startswith(("VEF assumption", "annualized", "typical"))
    }
    assert cited == {
        ("infrastructure_cost_avoided", "cost_per_kwh"),
        ("infrastructure_cost_avoided", "pue_factor"),
    }
