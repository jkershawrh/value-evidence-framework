"""Pure calculation kernel. Inputs remain plain dictionaries for portable contracts."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from .dimensions import evaluate_dimensions, validate_dimensions

CONFIDENCE_FACTORS = {
    "unverified": Decimal(0),
    "low": Decimal("0.25"),
    "medium": Decimal("0.60"),
    "high": Decimal("0.85"),
}
CONFIDENCE_ORDER = ("unverified", "low", "medium", "high")
# Dimension values are rounded to cents, so allow one cent of rounding drift.
GROSS_TOLERANCE = Decimal("0.01")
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

# Only an accepted, value-eligible claim is decision-grade: it alone can be green and
# counted in portfolio totals. Everything else is directional. Expired and rejected
# claims are excluded from every total and always rate red.
ACCEPTED_STATE = "accepted"
EXCLUDED_STATES = frozenset({"expired", "rejected"})
COST_TOLERANCE = Decimal("0.01")
# ADR 0002: a claim that needs more than two fixes is not close to decision-grade.
AMBER_MAX_GAPS = 2
# The route ledger for the arm with the product. cascade_route_ledger is the legacy name
# from the first producer and is still accepted.
PRODUCT_LEDGER_NAMES = ("product_route_ledger", "cascade_route_ledger")
# A measured window's length may differ from financial_model.period_days by this much.
WINDOW_TOLERANCE = timedelta(hours=1)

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
    # null means "not yet known": allowed, but it fails closed (no net value, never green).
    if claim["realization_cost"] is not None:
        _check_non_negative(claim["realization_cost"], "realization_cost", errors)
    if not claim["evidence"].get("sources"):
        errors.append("evidence.sources must contain at least one source")
    elif claim["evidence"].get("value_eligible") is True and not _accepted_sources(claim):
        errors.append(
            "a value_eligible claim needs at least one accepted source at medium or high confidence"
        )
    for ledger_name in ("baseline_route_ledger", *PRODUCT_LEDGER_NAMES):
        ledger = claim["measurement"].get(ledger_name)
        if ledger is not None:
            errors.extend(_validate_route_ledger(ledger_name, ledger))
    if all(name in claim["measurement"] for name in PRODUCT_LEDGER_NAMES):
        errors.append(
            "measurement has both product_route_ledger and its legacy alias "
            "cascade_route_ledger; supply one"
        )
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
    cost = _number(claim["realization_cost"])
    effort_cost = engineering_effort_cost(claim)
    if cost is not None and effort_cost is not None and cost + COST_TOLERANCE < effort_cost:
        errors.append(
            f"realization_cost ({cost}) is less than the engineering effort it must include "
            f"({effort_cost}); realization cost is fully loaded"
        )
    dims = claim["financial_model"].get("value_dimensions")
    if dims is not None:
        period = claim["financial_model"].get("period_days")
        dim_errors = validate_dimensions(dims, period)
        errors.extend(dim_errors)
        gross = _number(claim["financial_model"].get("gross_value"))
        # An empty list means "no dimensions", exactly as evaluate_claim treats it.
        if dims and not dim_errors and gross is not None:
            expected = _benefit_total(evaluate_dimensions(dims, period))
            if abs(gross - expected) > GROSS_TOLERANCE:
                errors.append(
                    f"financial_model.gross_value ({gross}) must equal the sum of the "
                    f"value dimensions for the claim period ({expected}); cost dimensions "
                    "such as human_cost_of_ownership are not netted into gross value"
                )
    errors.extend(_window_errors(claim))
    return errors


def _instant(value: Any) -> datetime | None:
    """An ISO 8601 date or timezone-aware date-time; a bare date means midnight UTC."""
    if not isinstance(value, str):
        return None
    try:
        if len(value) == 10:
            day = date.fromisoformat(value)
            return datetime(day.year, day.month, day.day, tzinfo=UTC)
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def claim_window(claim: dict[str, Any]) -> tuple[datetime, datetime] | None:
    """The claim's measured window, [period_start, period_end), or None if not stated."""
    measurement = claim.get("measurement") or {}
    start = _instant(measurement.get("period_start"))
    end = _instant(measurement.get("period_end"))
    return (start, end) if start and end and end > start else None


def _window_errors(claim: dict[str, Any]) -> list[str]:
    measurement = claim["measurement"]
    raw = {k: measurement.get(k) for k in ("period_start", "period_end")}
    if raw["period_start"] is None and raw["period_end"] is None:
        return []
    errors = [
        f"measurement.{k} must be an ISO 8601 date or a date-time with a timezone"
        for k, v in raw.items()
        if _instant(v) is None
    ]
    if errors:
        return errors
    window = claim_window(claim)
    if window is None:
        return ["measurement.period_end must be after measurement.period_start"]
    days = _number(claim["financial_model"].get("period_days"))
    if days is not None:
        length = window[1] - window[0]
        if abs(length - timedelta(days=float(days))) > WINDOW_TOLERANCE:
            errors.append(
                f"measurement window is {length.total_seconds() / 86400:g} days but "
                f"financial_model.period_days is {days}; they must agree within one hour"
            )
    return errors


def engineering_effort_cost(claim: dict[str, Any]) -> Decimal | None:
    """Total cost of the claim's engineering effort rows, or None if any row is unusable."""
    efforts = claim["financial_model"].get("engineering_effort", [])
    if not isinstance(efforts, list):
        return None
    total = Decimal(0)
    for effort in efforts:
        if not isinstance(effort, dict):
            return None
        hours = _number(effort.get("hours"))
        rate = _number(effort.get("loaded_rate_usd"))
        if hours is None or rate is None:
            return None
        total += hours * rate
    return total


def _structured_sources(claim: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in claim["evidence"].get("sources", []) if isinstance(s, dict)]


def _accepted_sources(claim: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        s
        for s in _structured_sources(claim)
        if s.get("validation_state") == ACCEPTED_STATE and s.get("confidence") in {"medium", "high"}
    ]


def _source_confidence(source: dict[str, Any]) -> str:
    """How much confidence one structured source can lend a claim.

    Accepted sources lend their own confidence. Candidate or reviewed sources are not
    yet accepted, so they lend at most ``low``. Rejected or expired sources lend none.
    """
    confidence = source.get("confidence")
    if confidence not in CONFIDENCE_ORDER:
        return "unverified"
    state = source.get("validation_state")
    if state == ACCEPTED_STATE:
        return confidence
    if state in {"candidate", "reviewed"}:
        return _effective_confidence(confidence, "low")
    return "unverified"


def applied_confidence(claim: dict[str, Any]) -> tuple[str, str | None]:
    """The claim confidence its evidence supports, and why it was capped (if it was).

    Two caps apply, and the lower wins:

    - **Counterfactual.** A claim whose counterfactual is weaker than an observed
      historical baseline (assertion, expert estimate, modeled baseline) has no observed
      comparison, so it earns no confidence-adjusted value at all.
    - **Sources.** A claim cannot be more confident than its best structured source.
      Claims with only free-text sources keep their stated confidence here, but they can
      never be value-eligible, so they are never counted.
    """
    stated = claim["evidence"]["confidence"]
    applied, reasons = stated, []
    method = claim["counterfactual"]["method"]
    if METHOD_STRENGTH[method] < METHOD_STRENGTH["historical_baseline"]:
        applied = "unverified"
        reasons.append(
            f"capped at unverified: a {method} counterfactual has no observed comparison"
        )
    structured = _structured_sources(claim)
    if structured:
        best = max((_source_confidence(s) for s in structured), key=CONFIDENCE_ORDER.index)
        capped = _effective_confidence(applied, best)
        if capped != applied:
            applied = capped
            reasons.append(
                f"capped at {capped}: the best source supports {best} "
                "(sources lend their confidence only once accepted)"
            )
    return applied, ("; ".join(reasons) or None)


def claim_status(claim: dict[str, Any]) -> str:
    """counted (decision-grade), directional, or excluded (expired or rejected)."""
    evidence = claim["evidence"]
    state = evidence.get("validation_state")
    if state in EXCLUDED_STATES:
        return "excluded"
    if evidence.get("value_eligible") is True and state == ACCEPTED_STATE:
        return "counted"
    return "directional"


def _benefit_total(evaluated: list[dict[str, Any]]) -> Decimal:
    return sum(
        (Decimal(str(d["value_usd"])) for d in evaluated if not d.get("is_cost")), Decimal(0)
    )


def _cost_total(evaluated: list[dict[str, Any]]) -> Decimal:
    return sum((Decimal(str(d["value_usd"])) for d in evaluated if d.get("is_cost")), Decimal(0))


def _effective_confidence(claim_confidence: str, dimension_confidence: str) -> str:
    """A dimension can lower confidence below the claim's, never raise it."""
    return min(claim_confidence, dimension_confidence, key=CONFIDENCE_ORDER.index)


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


def _dimension_gaps(evaluated: list[dict[str, Any]]) -> list[str]:
    """Benchmark or low-confidence value lines keep a claim out of green."""
    benefits = [d for d in evaluated if not d.get("is_cost") and d["value_usd"] > 0]
    unobserved = [d["dimension"] for d in benefits if d["evidence_basis"] != "observed"]
    weak = [d["dimension"] for d in benefits if d["confidence"] in {"unverified", "low"}]
    defaulted = [d["dimension"] for d in benefits if d.get("applied_defaults")]
    gaps = []
    if unobserved:
        note = f" (benchmark defaults applied: {', '.join(defaulted)})" if defaulted else ""
        gaps.append(
            f"{len(unobserved)} value dimension(s) rest on estimates or benchmarks, "
            f"not observation: {', '.join(unobserved)}{note}"
        )
    if weak:
        gaps.append(
            f"{len(weak)} value dimension(s) have confidence below medium: {', '.join(weak)}"
        )
    return gaps


def _rating(
    claim: dict[str, Any],
    evaluated: list[dict[str, Any]] | None = None,
    confidence: str | None = None,
) -> tuple[str, list[str]]:
    gaps: list[str] = []
    method = claim["counterfactual"]["method"]
    confidence = confidence or claim["evidence"]["confidence"]
    status = claim_status(claim)
    state = claim["evidence"].get("validation_state", "unstated")
    if status == "excluded":
        gaps.append(f"claim is {state}: excluded from every total")
    elif status == "directional":
        gaps.append(
            f"claim is not accepted as value-eligible (state: {state}): directional only, "
            "not counted in totals"
        )
    cost = claim["realization_cost"]
    if cost is None:
        gaps.append("realization cost is unknown")
    elif _number(cost) == 0:
        gaps.append("realization cost is zero: no claim is green until its cost is recorded")
    detail = claim.get("realization_cost_detail")
    if isinstance(detail, dict) and detail.get("fully_loaded") is False:
        gaps.append("realization cost is not fully loaded")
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
    gaps.extend(_dimension_gaps(evaluated or []))
    if (
        not gaps
        and METHOD_STRENGTH[method] >= METHOD_STRENGTH["matched_control"]
        and confidence == "high"
    ):
        return "green", gaps
    # ADR 0002: an unknown cost blocks amber on its own, whatever else the claim shows.
    blocked = status == "excluded" or cost is None or confidence == "unverified"
    if not blocked and len(gaps) <= AMBER_MAX_GAPS:
        return "amber", gaps
    return "red", gaps


def evaluate_claim(claim: dict[str, Any]) -> dict[str, Any]:
    """Calculate value layers for one validated claim.

    With value dimensions, each line is confidence-adjusted at the lower of the
    claim's confidence and its own. Cost dimensions (human cost of ownership) are
    costs: they are neither attributed nor confidence-discounted, and they are
    subtracted alongside realization cost.
    """
    errors = validate_claim(claim)
    if errors:
        raise ValueError("; ".join(errors))
    financial = claim["financial_model"]
    gross = Decimal(str(financial["gross_value"]))
    share = Decimal(str(claim["attribution"]["product_share"]))
    claim_confidence, confidence_cap = applied_confidence(claim)
    attributable = gross * share
    raw_cost = claim["realization_cost"]
    cost = None if raw_cost is None else Decimal(str(raw_cost))
    effort_cost = engineering_effort_cost(claim)

    dims_raw = financial.get("value_dimensions")
    period = financial.get("period_days")
    dims_evaluated = evaluate_dimensions(dims_raw, period) if dims_raw else None
    if dims_evaluated:
        for dim in dims_evaluated:
            if not dim.get("is_cost"):
                effective = _effective_confidence(claim_confidence, dim["confidence"])
                dim["effective_confidence"] = effective
                dim["confidence_adjusted_value_usd"] = float(
                    Decimal(str(dim["value_usd"])) * share * CONFIDENCE_FACTORS[effective]
                )
        adjusted = sum(
            (
                Decimal(str(d["confidence_adjusted_value_usd"]))
                for d in dims_evaluated
                if not d.get("is_cost")
            ),
            Decimal(0),
        )
        dimension_cost = _cost_total(dims_evaluated)
    else:
        adjusted = attributable * CONFIDENCE_FACTORS[claim_confidence]
        dimension_cost = Decimal(0)
    total_cost = None if cost is None else cost + dimension_cost
    rating, gaps = _rating(claim, dims_evaluated, claim_confidence)
    baseline = claim["measurement"].get("baseline_route_ledger") or {}
    product = next(
        (claim["measurement"][n] for n in PRODUCT_LEDGER_NAMES if n in claim["measurement"]), {}
    )

    result: dict[str, Any] = {
        "id": claim["id"],
        "product": claim["product"],
        "outcome_id": claim["outcome_id"],
        "currency": financial.get("currency", "USD"),
        "period_days": period,
        "status": claim_status(claim),
        "validation_state": claim["evidence"].get("validation_state"),
        "value_eligible": claim["evidence"].get("value_eligible") is True,
        "stated_confidence": claim["evidence"]["confidence"],
        "applied_confidence": claim_confidence,
        "confidence_cap": confidence_cap,
        "gross_value": float(gross),
        "attributable_value": float(attributable),
        "confidence_adjusted_value": float(adjusted),
        "realization_cost": None if cost is None else float(cost),
        "engineering_effort_cost": None if effort_cost is None else float(effort_cost),
        "dimension_cost": float(dimension_cost),
        "net_value": None if total_cost is None else float(adjusted - total_cost),
        "value_leverage": float(adjusted / total_cost) if total_cost else None,
        "rating": rating,
        "gaps": gaps,
        "ai_usage": {
            "baseline_eligible_signals": baseline.get("ai_eligible_signals"),
            "baseline_ai_calls": baseline.get("actual_ai_calls"),
            "product_eligible_signals": product.get("ai_eligible_signals"),
            "product_ai_calls": product.get("actual_ai_calls"),
            # Deprecated aliases of the two product_* fields, kept for 0.2 consumers.
            "cascade_eligible_signals": product.get("ai_eligible_signals"),
            "cascade_ai_calls": product.get("actual_ai_calls"),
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


def normalize_outcome_id(outcome_id: str) -> str:
    """Canonical form for comparing outcome IDs: case, spacing and separators ignored."""
    return re.sub(r"[\s_\-]+", "-", outcome_id.strip().casefold()).strip("-")


def _peak_share(
    claims: list[tuple[dict[str, Any], Decimal, tuple[datetime, datetime] | None]],
) -> tuple[Decimal, list[str]]:
    """The highest total product share claimed for one outcome at any moment.

    Windows are half-open, so back-to-back periods do not overlap. A claim without a
    window could cover any time, so it overlaps every other claim for the outcome.
    """
    unbounded = [(c, share) for c, share, window in claims if window is None]
    base = sum((share for _, share in unbounded), Decimal(0))
    bounded = [(c, share, window) for c, share, window in claims if window is not None]
    peak, peak_ids = base, sorted(str(c["id"]) for c, _ in unbounded)
    # The total can only peak where some window starts.
    for _, _, (moment, _) in bounded:
        active = [(c, share) for c, share, (s, e) in bounded if s <= moment < e]
        total = base + sum((share for _, share in active), Decimal(0))
        if total > peak:
            peak = total
            peak_ids = sorted(str(c["id"]) for c, _ in [*unbounded, *active])
    return peak, peak_ids


def portfolio_errors(claims: list[dict[str, Any]]) -> list[str]:
    """Checks across claims: duplicate claim IDs and over-attributed outcomes.

    Outcome IDs are compared after normalization, so "Incident-Reduction" and
    "incident_reduction" are the same outcome. The product shares for one outcome may not
    exceed 100% at any moment: claims for the same outcome over different measured
    windows (``measurement.period_start``/``period_end``) do not add up, but overlapping
    windows do, and a claim without a window overlaps them all. Expired and rejected
    claims are left out so a superseded claim does not block its replacement.
    """
    errors: list[str] = []
    seen: dict[str, int] = defaultdict(int)
    for claim in claims:
        seen[str(claim["id"]).strip()] += 1
    duplicates = sorted(claim_id for claim_id, count in seen.items() if count > 1)
    if duplicates:
        errors.append(f"duplicate claim id(s): {', '.join(duplicates)}")
    by_outcome: dict[str, list] = defaultdict(list)
    spellings: dict[str, set[str]] = defaultdict(set)
    for claim in claims:
        if claim_status(claim) == "excluded":
            continue
        key = normalize_outcome_id(claim["outcome_id"])
        share = Decimal(str(claim["attribution"]["product_share"]))
        by_outcome[key].append((claim, share, claim_window(claim)))
        spellings[key].add(claim["outcome_id"])
    for key, items in sorted(by_outcome.items()):
        peak, ids = _peak_share(items)
        if peak > 1:
            names = ", ".join(sorted(spellings[key]))
            windowed = any(window is not None for _, _, window in items)
            overlap = " in overlapping periods" if windowed else ""
            errors.append(
                f"outcome attribution exceeds 100%{overlap}: {key}={float(peak):.2f} "
                f"({names}; claims {', '.join(ids)})"
            )
    return errors


def evaluate_portfolio(claims: list[dict[str, Any]]) -> dict[str, Any]:
    results = [evaluate_claim(claim) for claim in claims]
    errors = portfolio_errors(claims)
    if errors:
        raise ValueError("; ".join(errors))
    counted = [item for item in results if item["status"] == "counted"]
    directional = [item for item in results if item["status"] == "directional"]
    counted_groups = _grouped(counted)
    directional_groups = _grouped(directional)
    return {
        "claims": results,
        # Only accepted, value-eligible claims are totalled. Directional claims are
        # summarized separately so they can never be mistaken for decision-grade value.
        # Claims in different currencies or periods are never added together: when
        # they are mixed, the headline totals are unknown and only the groups are summed.
        "totals": _headline(counted_groups),
        "totals_by_group": counted_groups,
        "directional_totals": _headline(directional_groups),
        "directional_totals_by_group": directional_groups,
        "counts": {
            "counted": len(counted),
            "directional": len(directional),
            "excluded": len(results) - len(counted) - len(directional),
        },
    }


def _grouped(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[tuple[str, Any], list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        groups[(item["currency"], item["period_days"])].append(item)
    ordered = sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] is not None, kv[0][1] or 0))
    return [
        {"currency": currency, "period_days": period, "claims": len(group), **_totals(group)}
        for (currency, period), group in ordered
    ]


def _headline(groups: list[dict[str, Any]]) -> dict[str, Any]:
    if len(groups) == 1:
        return {**groups[0], "mixed": False}
    if not groups:
        return {"currency": None, "period_days": None, "claims": 0, **_totals([]), "mixed": False}
    return {
        "currency": None,
        "period_days": None,
        "claims": sum(g["claims"] for g in groups),
        **{key: None for key in TOTAL_KEYS},
        "unknown_cost_claims": sum(g["unknown_cost_claims"] for g in groups),
        "mixed": True,
    }


TOTAL_KEYS = (
    "gross_value",
    "attributable_value",
    "confidence_adjusted_value",
    "realization_cost",
    "dimension_cost",
    "net_value",
)


def _totals(items: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum the value layers. A cost or net value that is unknown anywhere is unknown."""
    totals: dict[str, Any] = {}
    for key in TOTAL_KEYS:
        values = [item[key] for item in items]
        totals[key] = None if any(v is None for v in values) else sum(values)
    totals["unknown_cost_claims"] = sum(1 for item in items if item["realization_cost"] is None)
    return totals
