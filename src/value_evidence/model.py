"""Pure calculation kernel. Inputs remain plain dictionaries for portable contracts."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from .dimensions import evaluate_dimensions, validate_dimensions

CONFIDENCE_FACTORS = {
    "unverified": Decimal(0),
    "low": Decimal("0.25"),
    "medium": Decimal("0.60"),
    "high": Decimal("0.85"),
}
METHOD_STRENGTH = {
    "assertion": 0,
    "expert_estimate": 1,
    "modeled_baseline": 2,
    "historical_baseline": 3,
    "interrupted_time_series": 4,
    "difference_in_differences": 5,
    "matched_control": 6,
    "randomized_or_phased": 7,
}

REQUIRED = (
    "id",
    "product",
    "outcome_id",
    "value_type",
    "measurement",
    "counterfactual",
    "attribution",
    "financial_model",
    "evidence",
    "realization_cost",
)


SECTIONS = ("measurement", "counterfactual", "attribution", "financial_model", "evidence")


def _number(value: Any) -> Decimal | None:
    """Return a finite Decimal for a JSON number, or None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _check_non_negative(value: Any, label: str, errors: list[str]) -> None:
    number = _number(value)
    if number is None:
        shown = repr(value)
        shown = shown if len(shown) <= 40 else f"{type(value).__name__}"
        errors.append(f"{label} must be a number (got {shown})")
    elif number < 0:
        errors.append(f"{label} must be non-negative")


def validate_claim(claim: dict[str, Any]) -> list[str]:
    """Semantic checks the calculation kernel relies on. Never raises on bad values."""
    if not isinstance(claim, dict):
        return ["claim must be a JSON object"]
    errors = [f"missing required field: {key}" for key in REQUIRED if key not in claim]
    if errors:
        return errors
    errors = [f"{key} must be an object" for key in SECTIONS if not isinstance(claim[key], dict)]
    if errors:
        return errors
    share = _number(claim["attribution"].get("product_share"))
    if share is None or not Decimal(0) <= share <= Decimal(1):
        errors.append("attribution.product_share must be a number between 0 and 1")
    confidence = claim["evidence"].get("confidence")
    if confidence not in CONFIDENCE_FACTORS:
        errors.append(f"unknown evidence confidence: {confidence}")
    method = claim["counterfactual"].get("method")
    if method not in METHOD_STRENGTH:
        errors.append(f"unknown counterfactual method: {method}")
    _check_non_negative(
        claim["financial_model"].get("gross_value"), "financial_model.gross_value", errors
    )
    _check_non_negative(claim["realization_cost"], "realization_cost", errors)
    if not claim["evidence"].get("sources"):
        errors.append("evidence.sources must contain at least one source")
    for ledger_name in ("baseline_route_ledger", "cascade_route_ledger"):
        ledger = claim["measurement"].get(ledger_name)
        if ledger is not None:
            errors.extend(_validate_route_ledger(ledger_name, ledger))
    efforts = claim["financial_model"].get("engineering_effort", [])
    if not isinstance(efforts, list):
        errors.append("financial_model.engineering_effort must be a list")
        efforts = []
    for index, effort in enumerate(efforts):
        prefix = f"financial_model.engineering_effort[{index}]"
        if not isinstance(effort, dict):
            errors.append(f"{prefix} must be an object")
            continue
        if effort.get("lifecycle") not in {"initial", "recurring"}:
            errors.append(f"{prefix}.lifecycle must be initial or recurring")
        hours = _number(effort.get("hours"))
        rate = _number(effort.get("loaded_rate_usd"))
        if hours is None or rate is None or min(hours, rate) < 0:
            errors.append(f"{prefix} hours and rate must be non-negative")
    dims = claim["financial_model"].get("value_dimensions")
    if dims is not None:
        errors.extend(validate_dimensions(dims))
    return errors


def _validate_route_ledger(name: str, ledger: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if not isinstance(ledger, dict):
        return [f"measurement.{name} must be an object"]
    total = ledger.get("total_signals")
    routes = ledger.get("routes", [])
    if not isinstance(routes, list) or not all(isinstance(route, dict) for route in routes):
        return [f"measurement.{name}.routes must be a list of objects"]
    if not isinstance(total, int) or total < 0:
        return [f"measurement.{name}.total_signals must be a non-negative integer"]
    counts = [route.get(key, 0) for route in routes for key in ("signal_count", "ai_calls")]
    if any(isinstance(c, bool) or not isinstance(c, int) or c < 0 for c in counts):
        return [f"measurement.{name} route signal_count and ai_calls must be non-negative integers"]
    route_total = sum(route.get("signal_count", 0) for route in routes)
    call_total = sum(route.get("ai_calls", 0) for route in routes)
    if route_total != total:
        errors.append(f"measurement.{name} routes must partition total_signals")
    if call_total != ledger.get("actual_ai_calls"):
        errors.append(f"measurement.{name} route calls must equal actual_ai_calls")
    for index, route in enumerate(routes):
        if not route.get("ai_eligible", False) and route.get("ai_calls", 0):
            errors.append(f"measurement.{name}.routes[{index}] non-eligible route has AI calls")
    return errors


def _rating(claim: dict[str, Any]) -> tuple[str, list[str]]:
    gaps: list[str] = []
    method = claim["counterfactual"]["method"]
    confidence = claim["evidence"]["confidence"]
    if METHOD_STRENGTH[method] < METHOD_STRENGTH["historical_baseline"]:
        gaps.append("counterfactual is not based on observed comparison data")
    if confidence in {"unverified", "low"}:
        gaps.append("evidence confidence is below medium")
    if not claim["financial_model"].get("customer_validated", False):
        gaps.append("financial assumptions are not customer-validated")
    if not claim["evidence"].get("reproducible", False):
        gaps.append("calculation is not independently reproducible")
    if not claim["attribution"].get("competing_factors"):
        gaps.append("competing explanations are not recorded")
    if (
        not gaps
        and METHOD_STRENGTH[method] >= METHOD_STRENGTH["matched_control"]
        and confidence == "high"
    ):
        return "green", gaps
    if len(gaps) <= 2 and confidence != "unverified":
        return "amber", gaps
    return "red", gaps


def evaluate_claim(claim: dict[str, Any]) -> dict[str, Any]:
    errors = validate_claim(claim)
    if errors:
        raise ValueError("; ".join(errors))
    gross = Decimal(str(claim["financial_model"]["gross_value"]))
    share = Decimal(str(claim["attribution"]["product_share"]))
    factor = CONFIDENCE_FACTORS[claim["evidence"]["confidence"]]
    attributable = gross * share
    adjusted = attributable * factor
    cost = Decimal(str(claim["realization_cost"]))
    rating, gaps = _rating(claim)
    baseline = claim["measurement"].get("baseline_route_ledger", {})
    cascade = claim["measurement"].get("cascade_route_ledger", {})
    financial = claim["financial_model"]

    dims_raw = financial.get("value_dimensions")
    dims_evaluated = evaluate_dimensions(dims_raw) if dims_raw else None

    result: dict[str, Any] = {
        "id": claim["id"],
        "product": claim["product"],
        "outcome_id": claim["outcome_id"],
        "currency": claim["financial_model"].get("currency", "USD"),
        "gross_value": float(gross),
        "attributable_value": float(attributable),
        "confidence_adjusted_value": float(adjusted),
        "realization_cost": float(cost),
        "net_value": float(adjusted - cost),
        "value_leverage": float(adjusted / cost) if cost else None,
        "rating": rating,
        "gaps": gaps,
        "ai_usage": {
            "baseline_eligible_signals": baseline.get("ai_eligible_signals"),
            "baseline_ai_calls": baseline.get("actual_ai_calls"),
            "cascade_eligible_signals": cascade.get("ai_eligible_signals"),
            "cascade_ai_calls": cascade.get("actual_ai_calls"),
            "avoided_inference_cost": claim["measurement"].get("raw_inference_cost_avoided_usd"),
        },
        "engineering_cost": {
            "initial": financial.get("initial_engineering_cost_usd", 0),
            "recurring": financial.get("recurring_engineering_cost_usd", 0),
        },
    }

    if dims_evaluated:
        result["value_dimensions"] = dims_evaluated

    return result


def evaluate_portfolio(claims: list[dict[str, Any]]) -> dict[str, Any]:
    results = [evaluate_claim(claim) for claim in claims]
    shares: dict[str, Decimal] = defaultdict(Decimal)
    for claim in claims:
        shares[claim["outcome_id"]] += Decimal(str(claim["attribution"]["product_share"]))
    collisions = {outcome: float(total) for outcome, total in shares.items() if total > 1}
    if collisions:
        details = ", ".join(f"{key}={value:.2f}" for key, value in collisions.items())
        raise ValueError(f"outcome attribution exceeds 100%: {details}")
    return {
        "claims": results,
        "totals": {
            key: sum(item[key] for item in results)
            for key in (
                "gross_value",
                "attributable_value",
                "confidence_adjusted_value",
                "realization_cost",
                "net_value",
            )
        },
    }
