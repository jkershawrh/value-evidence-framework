import importlib.util
from copy import deepcopy
from pathlib import Path

import pytest

from value_evidence.contract import validate_claim_contract
from value_evidence.model import evaluate_claim

SCRIPT = Path(__file__).parents[1] / "scripts" / "soak-to-claim.py"
SPEC = importlib.util.spec_from_file_location("soak_to_claim", SCRIPT)
soak = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(soak)


def snapshot(phase, signals, handled, forwarded, usage_requests):
    return {
        "phase": phase,
        "timestamp": "20260904T000000Z" if phase == "start" else "20260905T000000Z",
        "stats": {
            "stats": {
                "signals_processed": signals,
                "cascade_handled": handled,
                "cascade_forwarded": forwarded,
                "fn_count": 0,
                "llm_dropped": 0,
                "llm_priority_dropped": 0,
                "ledger_writes_dropped": 0,
                "ledger_memory_events_dropped": 0,
            }
        },
        "classifier_stats": {
            "coverage": {
                "sc_authoritative": handled,
                "llm_fallback": forwarded,
                "sc_failure": 0,
                "severity_gated": 0,
                "margin_gated": 0,
            },
            "metrics": {"comparisons": forwarded, "agreements": forwarded, "disagreements": 0},
        },
        "racmaas_usage": {
            "started_at": "epoch-a",
            "totals": {
                "requests": usage_requests,
                "completed_requests": usage_requests,
                "failed_requests": 0,
                "unknown_usage_requests": 0,
                "input_tokens": usage_requests * 100,
                "output_tokens": usage_requests * 10,
                "total_tokens": usage_requests * 110,
                "inference_milliseconds": usage_requests * 20,
            },
        },
    }


def test_unpriced_soak_does_not_invent_roi_or_counterfactual():
    claim = soak.build_claim(snapshot("start", 10, 8, 2, 2), snapshot("end", 20, 16, 4, 4))
    item = claim["claims"][0]
    assert item["measurement"]["observed"] == 8
    assert item["measurement"]["unit"] == "signals_handled"
    assert item["financial_model"]["gross_value"] == 0
    assert item["financial_model"]["value_dimensions"] == []
    assert item["counterfactual"]["method"] == "assertion"
    assert len(item["_unknowns"]) == 4
    assert item["evidence"]["value_eligible"] is False
    assert item["evidence"]["validation_state"] == "hypothesis"
    assert item["evidence"]["confidence"] == "unverified"
    assert item["realization_cost"] is None
    assert validate_claim_contract(item) == []
    result = evaluate_claim(item)
    assert result["confidence_adjusted_value"] == 0
    assert result["net_value"] is None
    assert "realization cost is unknown" in result["gaps"]
    assert item["evidence"]["false_suppression_rate"] is None


def test_reset_counter_remains_unknown_and_fails_safety_closed():
    start = snapshot("start", 10, 8, 2, 2)
    end = snapshot("end", 5, 4, 1, 4)
    claim = soak.build_claim(start, end)["claims"][0]
    assert claim["measurement"]["observed"] is None
    assert claim["evidence"]["dangerous_misses"] == 0
    assert claim["evidence"]["value_eligible"] is False


def test_explicit_bounded_cost_inputs_enable_calculation_but_not_silent_effort():
    start = snapshot("start", 10, 8, 2, 2)
    end = snapshot("end", 20, 16, 4, 4)
    end["cost_inputs"] = {
        "pricing": {
            "pricing_class": "approved-proxy",
            "source": "approved_rate_card",
            "input_cost_per_1k_tokens_usd": 0.0025,
            "output_cost_per_1k_tokens_usd": 0.01,
        },
        "baseline_ai_eligible_fraction": 0.5,
        "ai_eligible_fraction_basis": "observed",
        "counterfactual_method": "matched_control",
        "matched_workload": True,
        "product_share": 1.0,
        "customer_validated": True,
        "other_realization_cost_usd": 0,
        "engineering_effort": [],
    }
    claim = soak.build_claim(start, end)["claims"][0]
    inference = claim["financial_model"]["value_dimensions"][0]
    assert inference["inputs"]["observed_cost_difference_usd"] == 0.0014
    assert claim["financial_model"]["gross_value"] == 0.0  # value lines are priced in cents
    assert claim["financial_model"]["initial_engineering_cost_usd"] is None
    assert any(u.startswith("realization_cost") for u in claim["_unknowns"])
    assert claim["evidence"]["review_readiness"]["ready_for_review"] is False
    assert claim["evidence"]["value_eligible"] is False
    assert validate_claim_contract(claim) == []


def test_claim_period_comes_from_the_measured_window():
    claim = soak.build_claim(snapshot("start", 10, 8, 2, 2), snapshot("end", 20, 16, 4, 4))
    assert claim["claims"][0]["financial_model"]["period_days"] == 1.0


def test_soaks_share_one_outcome_and_state_their_window():
    """Back-to-back soaks keep one outcome ID; the window stops them double counting."""
    claim = soak.build_claim(snapshot("start", 10, 8, 2, 2), snapshot("end", 20, 16, 4, 4))
    item = claim["claims"][0]
    assert item["outcome_id"] == "cascade-soak"
    assert item["measurement"]["period_start"] == "2026-09-04T00:00:00+00:00"
    assert item["measurement"]["period_end"] == "2026-09-05T00:00:00+00:00"
    assert validate_claim_contract(item) == []


EFFORT = [
    {
        "activity": activity,
        "role": "platform_engineer",
        "hours": 1,
        "loaded_rate_usd": 100,
        "lifecycle": "initial",
        "source": "effort_log",
    }
    for activity in (
        "ruleset_design",
        "ruleset_review",
        "ruleset_testing",
        "ruleset_deployment",
        "ruleset_monitoring",
        "ruleset_maintenance",
    )
]


def complete_inputs():
    return {
        "pricing": {
            "pricing_class": "approved-proxy",
            "source": "approved_rate_card",
            "input_cost_per_1k_tokens_usd": 2.5,
            "output_cost_per_1k_tokens_usd": 10,
        },
        "baseline_ai_eligible_fraction": 0.5,
        "ai_eligible_fraction_basis": "observed",
        "counterfactual_method": "matched_control",
        "expected_without_product": 200,
        "matched_workload": True,
        "product_share": 1.0,
        "customer_validated": True,
        "other_realization_cost_usd": 0,
        "engineering_effort": EFFORT,
        "value_dimensions": [
            {
                "dimension": "human_operational_cost_avoided",
                "inputs": {"signals_not_requiring_human_review": 100},
                "source": "pilot_work_log",
                "confidence": "medium",
                "evidence_basis": "observed",
            },
            {
                "dimension": "human_cost_of_ownership",
                "inputs": {"fte_displaced": 0.1, "annual_loaded_cost_per_fte_usd": 100000},
                "source": "finance",
                "confidence": "medium",
                "evidence_basis": "estimated",
            },
        ],
    }


def soak_claim(inputs):
    end = snapshot("end", 1000, 800, 200, 200)
    end["cost_inputs"] = inputs
    return soak.build_claim(snapshot("start", 0, 0, 0, 0), end)["claims"][0]


def test_complete_inputs_make_a_valid_candidate_never_an_eligible_claim():
    claim = soak_claim(complete_inputs())
    assert validate_claim_contract(claim) == []
    assert claim["_unknowns"] == []
    assert claim["evidence"]["review_readiness"] == {
        "ready_for_review": True,
        "unmet": [],
        "note": claim["evidence"]["review_readiness"]["note"],
    }
    assert claim["evidence"]["validation_state"] == "candidate"
    assert claim["evidence"]["confidence"] == "medium"
    assert claim["evidence"]["value_eligible"] is False
    assert claim["realization_cost"] == 600


def test_gross_value_covers_every_value_line_but_not_costs():
    claim = soak_claim(complete_inputs())
    lines = claim["financial_model"]["value_dimensions"]
    assert lines[0]["dimension"] == "inference_cost_avoided"
    inference = lines[0]["inputs"]["observed_cost_difference_usd"]
    # 100 signals x 0.30 touch rate x 18 min x $85/h = $765.00 of human operational cost
    assert claim["financial_model"]["gross_value"] == round(round(inference, 2) + 765.0, 2)
    assert evaluate_claim(claim)["dimension_cost"] > 0


def test_weak_counterfactual_is_not_ready_for_review():
    inputs = complete_inputs()
    inputs["counterfactual_method"] = "modeled_baseline"
    claim = soak_claim(inputs)
    assert claim["evidence"]["review_readiness"]["ready_for_review"] is False
    assert claim["evidence"]["confidence"] == "unverified"
    assert validate_claim_contract(claim) == []


@pytest.mark.parametrize(
    ("field", "value"), [("counterfactual_method", "unmeasured"), ("product_share", 2)]
)
def test_invalid_operator_inputs_stop_the_script(field, value):
    inputs = complete_inputs()
    inputs[field] = value
    with pytest.raises(ValueError, match="invalid claim"):
        soak_claim(inputs)


def test_malformed_value_line_stops_the_script():
    inputs = deepcopy(complete_inputs())
    inputs["value_dimensions"][0]["inputs"] = {}
    with pytest.raises(ValueError, match="invalid value dimensions"):
        soak_claim(inputs)
