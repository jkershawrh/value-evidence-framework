"""Product-agnostic value dimensions for the VEF claim chain.

Each dimension captures an independent, typed value contribution with its own
evidence basis. Products populate dimension inputs when exporting claims;
the framework validates, calculates, and renders them without product-specific
knowledge.

Dimension types:
  - inference_cost_avoided
  - infrastructure_cost_avoided
  - human_operational_cost_avoided
  - incident_response_value
  - downstream_business_impact
  - organizational_knowledge_value
  - human_cost_of_ownership (a cost)

Time basis: some calculations are naturally per claim window (counts observed in
the window), others are annual or daily rates. ``calculate`` returns each
dimension's natural basis; ``evaluate_dimensions`` scales every dimension to the
claim period (``financial_model.period_days``) so lines can be summed safely.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import Any

VALID_EVIDENCE_BASES = {"observed", "estimated", "industry_benchmark"}
VALID_CONFIDENCES = {"unverified", "low", "medium", "high"}
VALID_DIMENSION_TYPES = frozenset(
    {
        "inference_cost_avoided",
        "infrastructure_cost_avoided",
        "human_operational_cost_avoided",
        "incident_response_value",
        "downstream_business_impact",
        "human_cost_of_ownership",
        "organizational_knowledge_value",
    }
)

DIMENSION_DEFAULTS: dict[str, dict[str, Any]] = {
    "infrastructure_cost_avoided": {
        "cost_per_kwh": {
            "value": 0.134,
            "source": "US EIA, 2025 average retail price of electricity, commercial sector "
            "(13.4 cents/kWh)",
        },
        "pue_factor": {
            "value": 1.56,
            "source": "Uptime Institute Global Data Center Survey 2024, global average "
            "annual PUE (1.56, n=526)",
        },
        "amortization_years": {"value": 3, "source": "typical server refresh cycle"},
    },
    "human_operational_cost_avoided": {
        "avg_triage_minutes_per_signal": {
            "value": 3.0,
            "source": "VEF assumption (cited as PagerDuty State of Digital Operations 2024; "
            "figure not found in the report)",
        },
        "avg_investigation_minutes_per_signal": {
            "value": 15.0,
            "source": "VEF assumption (unverified citation: Gartner IT operations benchmark)",
        },
        "loaded_hourly_rate_usd": {
            "value": 85.0,
            "source": "VEF assumption (unverified citation: blended SRE/platform-eng rate, Gartner 2024)",
        },
        "human_touch_rate": {
            "value": 0.30,
            "source": "VEF assumption — fraction of alerts that reach a human after existing "
            "automation (grouping, silence rules, runbooks); the cited PagerDuty 2024 "
            "'~70% noise' figure was not found in the report",
        },
    },
    "incident_response_value": {
        "baseline_mttr_minutes": {
            "value": 60.0,
            "source": "VEF assumption (unverified citation: DORA State of DevOps median MTTR)",
        },
    },
    "organizational_knowledge_value": {
        "loaded_hourly_rate_usd": {
            "value": 85.0,
            "source": "VEF assumption, same as human operations "
            "(unverified citation: blended SRE/platform-eng rate, Gartner 2024)",
        },
        "avg_decision_time_saved_minutes": {
            "value": 15.0,
            "source": "VEF assumption (unverified citation: McKinsey knowledge worker productivity — avg time to find "
            "relevant institutional context for a decision)",
        },
        "onboarding_weeks_baseline": {
            "value": 12.0,
            "source": "VEF assumption (cited as SHRM 2024; figure not found, and other "
            "sources give 6-12 months for technical roles, so this is conservative)",
        },
        "onboarding_weeks_reduction_fraction": {
            "value": 0.25,
            "source": "VEF assumption — onboarding shortened by 25% of the baseline weeks",
        },
        "new_hire_loaded_cost_per_week_usd": {
            "value": 3400.0,
            "source": "VEF assumption — $85/hour blended rate x 40 hours",
        },
        "knowledge_loss_per_departure_usd": {
            "value": 50000.0,
            "source": "VEF assumption (unverified citation: Deloitte human capital — estimated cost of institutional "
            "knowledge loss per departing technical employee)",
        },
        "annual_departure_rate": {
            "value": 0.13,
            "source": "VEF assumption (cited as BLS 2024; BLS JOLTS quits rates are monthly, "
            "2.1-2.4% in 2024, roughly 25-29% a year, so this is conservative)",
        },
        "knowledge_retention_factor": {
            "value": 0.50,
            "source": "VEF assumption — half of a departing person's institutional "
            "knowledge is captured",
        },
    },
    "human_cost_of_ownership": {
        "reskilling_cost_per_fte_usd": {
            "value": 24800.0,
            "source": "VEF assumption (cited as SHRM 2024; the figure is a World Economic "
            "Forum reskilling average including degree tuition, found only second-hand)",
        },
        "transition_months": {
            "value": 6.0,
            "source": "VEF assumption (unverified citation: McKinsey workforce transition report — "
            "median reskilling horizon)",
        },
        "productivity_loss_during_transition": {
            "value": 0.20,
            "source": "VEF assumption (unverified citation: Gallup workplace disruption research — 20% productivity dip "
            "during role transition)",
        },
        "attrition_risk": {
            "value": 0.15,
            "source": "VEF assumption (cited as SHRM 2024; not found; closest is a 2018 Mercer "
            "general voluntary turnover rate of 15.5%)",
        },
        "replacement_cost_factor": {
            "value": 0.50,
            "source": "VEF assumption — the entry-level end of SHRM's 50-200% of salary "
            "replacement-cost range; may understate cost for senior technical staff",
        },
        "amortization_days": {
            "value": 365,
            "source": "annualized default — matches typical budget cycle",
        },
    },
}


class ValueDimension(ABC):
    """Base class for a single value dimension in a VEF claim."""

    dimension: str
    is_cost: bool = False

    @staticmethod
    def validate_common(data: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        dim_type = data.get("dimension")
        if dim_type not in VALID_DIMENSION_TYPES:
            errors.append(f"unknown dimension type: {dim_type}")
        if "inputs" not in data or not isinstance(data.get("inputs"), dict):
            errors.append("dimension requires an 'inputs' dict")
        basis = data.get("evidence_basis")
        if basis not in VALID_EVIDENCE_BASES:
            errors.append(f"evidence_basis must be one of {sorted(VALID_EVIDENCE_BASES)}")
        conf = data.get("confidence")
        if conf not in VALID_CONFIDENCES:
            errors.append(f"confidence must be one of {sorted(VALID_CONFIDENCES)}")
        source = data.get("source")
        if not source or not isinstance(source, str):
            errors.append("dimension requires a non-empty 'source' string")
        return errors

    @staticmethod
    @abstractmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]: ...

    @staticmethod
    @abstractmethod
    def calculate(inputs: dict[str, Any]) -> float: ...

    @classmethod
    def needs_period(cls, inputs: dict[str, Any]) -> bool:
        """Whether this dimension's value is a rate that must be scaled to the claim period."""
        return False

    @classmethod
    def defaults_applied(cls, inputs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """Return the benchmark defaults this calculation used in place of missing inputs."""
        return _missing(DIMENSION_DEFAULTS.get(cls.dimension, {}), inputs)

    @classmethod
    def calculate_for_period(
        cls, inputs: dict[str, Any], period_days: float | None
    ) -> tuple[float, str]:
        """Return (value for the claim period, how the period was applied)."""
        return cls.calculate(inputs), "counted over the claim window"


def _missing(
    defaults: dict[str, dict[str, Any]], inputs: dict[str, Any], keys: Any = None
) -> dict[str, dict[str, Any]]:
    """Defaults (value and source) for the given keys that the inputs do not supply."""
    wanted = defaults if keys is None else keys
    return {
        key: {"value": defaults[key]["value"], "source": defaults[key]["source"]}
        for key in wanted
        if key not in inputs
    }


def _is_number(value: Any) -> bool:
    """A finite JSON number. Booleans are not numbers, although Python treats them as ints."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _require_non_negative(inputs: dict, key: str, errors: list[str]) -> None:
    val = inputs.get(key)
    if val is None:
        errors.append(f"inputs.{key} is required")
    elif not _is_number(val) or val < 0:
        errors.append(f"inputs.{key} must be a non-negative number")


class InferenceCostAvoided(ValueDimension):
    """Model inference calls that did not happen."""

    dimension = "inference_cost_avoided"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        if "observed_cost_difference_usd" in inputs:
            _require_non_negative(inputs, "observed_cost_difference_usd", errors)
        else:
            _require_non_negative(inputs, "calls_avoided", errors)
            _require_non_negative(inputs, "cost_per_call_usd", errors)
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        if "observed_cost_difference_usd" in inputs:
            return round(float(inputs["observed_cost_difference_usd"]), 2)
        return round(
            float(inputs.get("calls_avoided", 0)) * float(inputs.get("cost_per_call_usd", 0)),
            2,
        )


class InfrastructureCostAvoided(ValueDimension):
    """Hardware, power, or cloud API costs for inference that was not needed."""

    dimension = "infrastructure_cost_avoided"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        mode = inputs.get("mode", "on_prem")
        if mode == "cloud":
            _require_non_negative(inputs, "tokens_avoided", errors)
            _require_non_negative(inputs, "cloud_cost_per_1k_input_tokens_usd", errors)
        elif mode == "on_prem":
            _require_non_negative(inputs, "units_avoided", errors)
            _require_non_negative(inputs, "hardware_cost_per_unit_usd", errors)
            _require_non_negative(inputs, "power_watts", errors)
        else:
            errors.append("inputs.mode must be 'on_prem' or 'cloud'")
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        mode = inputs.get("mode", "on_prem")

        if mode == "cloud":
            tokens = float(inputs.get("tokens_avoided", 0))
            rate = float(inputs.get("cloud_cost_per_1k_input_tokens_usd", 0))
            return round(tokens * rate / 1000, 2)

        return round(InfrastructureCostAvoided._annual(inputs), 2)

    @staticmethod
    def _annual(inputs: dict[str, Any]) -> float:
        """On-prem amortized cost per year (capex over the amortization horizon plus power)."""
        defaults = DIMENSION_DEFAULTS["infrastructure_cost_avoided"]
        units = float(inputs.get("units_avoided", 0))
        hw_cost = float(inputs.get("hardware_cost_per_unit_usd", 0))
        power_w = float(inputs.get("power_watts", 0))
        pue = float(inputs.get("pue_factor", defaults["pue_factor"]["value"]))
        kwh_cost = float(inputs.get("cost_per_kwh", defaults["cost_per_kwh"]["value"]))
        years = float(
            inputs.get(
                "amortization_years",
                defaults["amortization_years"]["value"],
            )
        )

        capex = units * hw_cost
        annual_power = units * power_w * 8760 * kwh_cost * pue / 1000
        total = capex + annual_power * years
        return total / years if years else 0.0

    @classmethod
    def needs_period(cls, inputs: dict[str, Any]) -> bool:
        return inputs.get("mode", "on_prem") == "on_prem"

    @classmethod
    def defaults_applied(cls, inputs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        if not cls.needs_period(inputs):
            return {}
        return super().defaults_applied(inputs)

    @classmethod
    def calculate_for_period(
        cls, inputs: dict[str, Any], period_days: float | None
    ) -> tuple[float, str]:
        if not cls.needs_period(inputs):
            return cls.calculate(inputs), "tokens avoided over the claim window"
        defaults = DIMENSION_DEFAULTS["infrastructure_cost_avoided"]
        years = float(inputs.get("amortization_years", defaults["amortization_years"]["value"]))
        days = min(float(period_days), years * 365)
        value = cls._annual(inputs) * days / 365
        return round(value, 2), f"annual amortized cost x {days:g}/365 days"


class HumanOperationalCostAvoided(ValueDimension):
    """Engineer time not spent triaging and investigating signals."""

    dimension = "human_operational_cost_avoided"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        _require_non_negative(inputs, "signals_not_requiring_human_review", errors)
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        defaults = DIMENSION_DEFAULTS["human_operational_cost_avoided"]
        signals = float(inputs.get("signals_not_requiring_human_review", 0))
        touch_rate = float(
            inputs.get(
                "human_touch_rate",
                defaults["human_touch_rate"]["value"],
            )
        )
        triage_min = float(
            inputs.get(
                "avg_triage_minutes_per_signal",
                defaults["avg_triage_minutes_per_signal"]["value"],
            )
        )
        investigation_min = float(
            inputs.get(
                "avg_investigation_minutes_per_signal",
                defaults["avg_investigation_minutes_per_signal"]["value"],
            )
        )
        rate = float(
            inputs.get(
                "loaded_hourly_rate_usd",
                defaults["loaded_hourly_rate_usd"]["value"],
            )
        )
        effective_signals = signals * min(max(touch_rate, 0.0), 1.0)
        total_minutes = effective_signals * (triage_min + investigation_min)
        return round(total_minutes * rate / 60, 2)


class IncidentResponseValue(ValueDimension):
    """Value of faster incident detection and response."""

    dimension = "incident_response_value"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        _require_non_negative(inputs, "incident_count", errors)
        _require_non_negative(inputs, "improved_mttr_minutes", errors)
        _require_non_negative(inputs, "cost_per_minute_of_incident_usd", errors)
        baseline = inputs.get("baseline_mttr_minutes")
        improved = inputs.get("improved_mttr_minutes")
        if _is_number(baseline) and _is_number(improved) and improved > baseline:
            errors.append("improved_mttr_minutes must be <= baseline_mttr_minutes")
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        defaults = DIMENSION_DEFAULTS["incident_response_value"]
        baseline = float(
            inputs.get(
                "baseline_mttr_minutes",
                defaults["baseline_mttr_minutes"]["value"],
            )
        )
        improved = float(inputs.get("improved_mttr_minutes", 0))
        count = float(inputs.get("incident_count", 0))
        cost_per_min = float(inputs.get("cost_per_minute_of_incident_usd", 0))
        saved_min = max(0.0, baseline - improved)
        return round(saved_min * count * cost_per_min, 2)


class DownstreamBusinessImpact(ValueDimension):
    """SLA penalties avoided, user productivity preserved, support tickets prevented."""

    dimension = "downstream_business_impact"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        has_any = False
        for pair in (
            ("sla_penalty_per_breach_usd", "breaches_avoided"),
            ("user_productivity_cost_per_hour_usd", "hours_preserved"),
            ("support_ticket_cost_usd", "tickets_avoided"),
        ):
            if any(k in inputs for k in pair):
                has_any = True
                for k in pair:
                    if k in inputs:
                        _require_non_negative(inputs, k, errors)
        if not has_any:
            errors.append(
                "downstream_business_impact requires at least one impact pair "
                "(sla, productivity, or support)"
            )
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        total = 0.0
        total += float(inputs.get("sla_penalty_per_breach_usd", 0)) * float(
            inputs.get("breaches_avoided", 0)
        )
        total += float(inputs.get("user_productivity_cost_per_hour_usd", 0)) * float(
            inputs.get("hours_preserved", 0)
        )
        total += float(inputs.get("support_ticket_cost_usd", 0)) * float(
            inputs.get("tickets_avoided", 0)
        )
        return round(total, 2)


class OrganizationalKnowledgeValue(ValueDimension):
    """OKV — value of institutional knowledge that would otherwise live only
    in people's heads.

    Three value paths:
      1. Decision acceleration — time saved when anyone in the org can recall
         institutional context instead of re-investigating or asking the one
         person who knows.
      2. Onboarding acceleration — new hires reach productivity faster because
         the knowledge system has answers that used to take months to absorb.
      3. Knowledge retention — when people leave, the knowledge doesn't leave
         with them. Reduces the real cost of attrition.

    Inputs can supply any combination of the three paths. The dimension
    calculates each independently and sums them.
    """

    dimension = "organizational_knowledge_value"

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        has_any = False
        for key in (
            "decisions_informed_per_period",
            "new_hires_per_year",
            "knowledge_consumers",
        ):
            if key in inputs:
                has_any = True
                _require_non_negative(inputs, key, errors)
        if not has_any:
            errors.append(
                "organizational_knowledge_value requires at least one of: "
                "decisions_informed_per_period, new_hires_per_year, "
                "knowledge_consumers"
            )
        for optional in (
            "avg_decision_time_saved_minutes",
            "loaded_hourly_rate_usd",
            "onboarding_weeks_reduction",
            "new_hire_loaded_cost_per_week_usd",
            "knowledge_consumers",
            "annual_departure_rate",
            "knowledge_loss_per_departure_usd",
            "knowledge_retention_factor",
        ):
            if optional in inputs:
                _require_non_negative(inputs, optional, errors)
        kr = inputs.get("knowledge_retention_factor")
        if kr is not None and (not _is_number(kr) or not 0 <= kr <= 1):
            errors.append("inputs.knowledge_retention_factor must be between 0 and 1")
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        window, daily = OrganizationalKnowledgeValue._paths(inputs)
        return round(window + daily, 2)

    @classmethod
    def needs_period(cls, inputs: dict[str, Any]) -> bool:
        return bool(inputs.get("new_hires_per_year") or inputs.get("knowledge_consumers"))

    @classmethod
    def defaults_applied(cls, inputs: dict[str, Any]) -> dict[str, dict[str, Any]]:
        defaults = DIMENSION_DEFAULTS[cls.dimension]
        applied: dict[str, dict[str, Any]] = {}
        if inputs.get("decisions_informed_per_period"):
            applied |= _missing(
                defaults, inputs, ("avg_decision_time_saved_minutes", "loaded_hourly_rate_usd")
            )
        if inputs.get("new_hires_per_year"):
            applied |= _missing(
                defaults, inputs, ("onboarding_weeks_baseline", "new_hire_loaded_cost_per_week_usd")
            )
            if "onboarding_weeks_reduction" not in inputs:
                applied |= _missing(defaults, inputs, ("onboarding_weeks_reduction_fraction",))
        if inputs.get("knowledge_consumers"):
            applied |= _missing(
                defaults,
                inputs,
                (
                    "annual_departure_rate",
                    "knowledge_loss_per_departure_usd",
                    "knowledge_retention_factor",
                ),
            )
        return applied

    @classmethod
    def calculate_for_period(
        cls, inputs: dict[str, Any], period_days: float | None
    ) -> tuple[float, str]:
        window, daily = cls._paths(inputs)
        if not cls.needs_period(inputs):
            return round(window, 2), "decisions counted over the claim window"
        days = float(period_days)
        return (
            round(window + daily * days, 2),
            f"decisions over the claim window; onboarding and retention daily x {days:g} days",
        )

    @staticmethod
    def _paths(inputs: dict[str, Any]) -> tuple[float, float]:
        """Return (decision value for the window, onboarding + retention value per day)."""
        defaults = DIMENSION_DEFAULTS["organizational_knowledge_value"]
        total = 0.0
        daily = 0.0

        decisions = float(inputs.get("decisions_informed_per_period", 0))
        if decisions:
            time_saved = float(
                inputs.get(
                    "avg_decision_time_saved_minutes",
                    defaults["avg_decision_time_saved_minutes"]["value"],
                )
            )
            rate = float(
                inputs.get("loaded_hourly_rate_usd", defaults["loaded_hourly_rate_usd"]["value"])
            )
            total += decisions * time_saved * rate / 60

        new_hires = float(inputs.get("new_hires_per_year", 0))
        if new_hires:
            baseline_weeks = float(
                inputs.get(
                    "onboarding_weeks_baseline",
                    defaults["onboarding_weeks_baseline"]["value"],
                )
            )
            fraction = defaults["onboarding_weeks_reduction_fraction"]["value"]
            reduction = float(inputs.get("onboarding_weeks_reduction", baseline_weeks * fraction))
            weekly_cost = float(
                inputs.get(
                    "new_hire_loaded_cost_per_week_usd",
                    defaults["new_hire_loaded_cost_per_week_usd"]["value"],
                )
            )
            daily += new_hires * reduction * weekly_cost / 365

        consumers = float(inputs.get("knowledge_consumers", 0))
        if consumers:
            departure_rate = float(
                inputs.get(
                    "annual_departure_rate",
                    defaults["annual_departure_rate"]["value"],
                )
            )
            loss_per_departure = float(
                inputs.get(
                    "knowledge_loss_per_departure_usd",
                    defaults["knowledge_loss_per_departure_usd"]["value"],
                )
            )
            retention = float(
                inputs.get(
                    "knowledge_retention_factor",
                    defaults["knowledge_retention_factor"]["value"],
                )
            )
            departures_per_day = consumers * departure_rate / 365
            daily += departures_per_day * loss_per_departure * retention

        return total, daily


class HumanCostOfOwnership(ValueDimension):
    """HCO — the human price of automation.

    Captures the reskilling investment, productivity loss during role
    transition, and expected attrition-driven replacement cost. The result
    is amortized to a per-day figure so it can be compared directly with
    the value dimensions in the same claim period.

    This is a *cost* dimension — it subtracts from gross value.
    """

    dimension = "human_cost_of_ownership"
    is_cost = True

    @staticmethod
    def validate_inputs(inputs: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        _require_non_negative(inputs, "fte_displaced", errors)
        _require_non_negative(inputs, "annual_loaded_cost_per_fte_usd", errors)
        headcount = inputs.get("current_headcount_in_function")
        if headcount is not None:
            if not _is_number(headcount) or headcount < 1:
                errors.append("inputs.current_headcount_in_function must be >= 1")
            fte = inputs.get("fte_displaced")
            if _is_number(fte) and _is_number(headcount) and fte > headcount:
                errors.append("inputs.fte_displaced cannot exceed current_headcount_in_function")
        tr = inputs.get("attrition_risk")
        if tr is not None and (not _is_number(tr) or not 0 <= tr <= 1):
            errors.append("inputs.attrition_risk must be between 0 and 1")
        pl = inputs.get("productivity_loss_during_transition")
        if pl is not None and (not _is_number(pl) or not 0 <= pl <= 1):
            errors.append("inputs.productivity_loss_during_transition must be between 0 and 1")
        pathway = inputs.get("reskilling_pathway")
        if pathway is not None and not isinstance(pathway, list):
            errors.append("inputs.reskilling_pathway must be a list of pathway entries")
        return errors

    @staticmethod
    def calculate(inputs: dict[str, Any]) -> float:
        return round(HumanCostOfOwnership._daily(inputs)[0], 2)

    @classmethod
    def needs_period(cls, inputs: dict[str, Any]) -> bool:
        return True

    @classmethod
    def calculate_for_period(
        cls, inputs: dict[str, Any], period_days: float | None
    ) -> tuple[float, str]:
        daily, amort_days = cls._daily(inputs)
        days = min(float(period_days), amort_days) if amort_days else 0.0
        note = f"transition cost amortized over {amort_days:g} days x {days:g} days"
        return round(daily * days, 2), note

    @staticmethod
    def _daily(inputs: dict[str, Any]) -> tuple[float, float]:
        """Return (amortized transition cost per day, amortization days)."""
        defaults = DIMENSION_DEFAULTS["human_cost_of_ownership"]
        fte = float(inputs.get("fte_displaced", 0))
        annual_cost = float(inputs.get("annual_loaded_cost_per_fte_usd", 0))
        reskill = float(
            inputs.get(
                "reskilling_cost_per_fte_usd",
                defaults["reskilling_cost_per_fte_usd"]["value"],
            )
        )
        months = float(
            inputs.get(
                "transition_months",
                defaults["transition_months"]["value"],
            )
        )
        prod_loss = float(
            inputs.get(
                "productivity_loss_during_transition",
                defaults["productivity_loss_during_transition"]["value"],
            )
        )
        attrition = float(
            inputs.get(
                "attrition_risk",
                defaults["attrition_risk"]["value"],
            )
        )
        replace_factor = float(
            inputs.get(
                "replacement_cost_factor",
                defaults["replacement_cost_factor"]["value"],
            )
        )
        amort_days = float(
            inputs.get(
                "amortization_days",
                defaults["amortization_days"]["value"],
            )
        )

        reskilling_total = fte * reskill
        productivity_loss_total = fte * (annual_cost / 12) * months * prod_loss
        attrition_total = fte * attrition * annual_cost * replace_factor

        total_transition = reskilling_total + productivity_loss_total + attrition_total
        daily = total_transition / amort_days if amort_days else 0.0
        return daily, amort_days

    @staticmethod
    def displacement_ratio(inputs: dict[str, Any]) -> float | None:
        """Fraction of the function's workforce affected by displacement."""
        headcount = inputs.get("current_headcount_in_function")
        fte = inputs.get("fte_displaced")
        if headcount and fte and _is_number(headcount):
            return round(float(fte) / float(headcount), 4)
        return None


DIMENSION_REGISTRY: dict[str, type[ValueDimension]] = {
    "inference_cost_avoided": InferenceCostAvoided,
    "infrastructure_cost_avoided": InfrastructureCostAvoided,
    "human_operational_cost_avoided": HumanOperationalCostAvoided,
    "incident_response_value": IncidentResponseValue,
    "downstream_business_impact": DownstreamBusinessImpact,
    "organizational_knowledge_value": OrganizationalKnowledgeValue,
    "human_cost_of_ownership": HumanCostOfOwnership,
}


def validate_dimension(data: dict[str, Any]) -> list[str]:
    """Validate a single value dimension dict."""
    errors = ValueDimension.validate_common(data)
    dim_type = data.get("dimension")
    cls = DIMENSION_REGISTRY.get(dim_type)  # type: ignore[arg-type]
    if cls and isinstance(data.get("inputs"), dict):
        errors.extend(cls.validate_inputs(data["inputs"]))
    return errors


def calculate_dimension(data: dict[str, Any]) -> float:
    """Calculate the USD value for a validated dimension dict."""
    cls = DIMENSION_REGISTRY[data["dimension"]]
    return cls.calculate(data["inputs"])


def valid_period_days(value: Any) -> bool:
    """A claim period is a positive, finite number of days."""
    return _is_number(value) and value > 0


def validate_dimensions(dimensions: list[dict[str, Any]], period_days: Any = None) -> list[str]:
    """Validate an entire value_dimensions array.

    Dimensions whose value is an annual or daily rate need ``period_days`` (the
    claim period) so they are not summed with window counts on a different basis.
    """
    errors: list[str] = []
    if not isinstance(dimensions, list):
        return ["value_dimensions must be a list"]
    if period_days is not None and not valid_period_days(period_days):
        errors.append("financial_model.period_days must be a positive number of days")
    for i, dim in enumerate(dimensions):
        if not isinstance(dim, dict):
            errors.append(f"value_dimensions[{i}]: dimension must be an object")
            continue
        dim_errors = validate_dimension(dim)
        cls = DIMENSION_REGISTRY.get(dim.get("dimension"))  # type: ignore[arg-type]
        if (
            not dim_errors
            and cls is not None
            and period_days is None
            and cls.needs_period(dim["inputs"])
        ):
            dim_errors.append(
                f"{dim['dimension']} is an annual or daily rate; set "
                "financial_model.period_days to scale it to the claim period"
            )
        errors.extend(f"value_dimensions[{i}]: {err}" for err in dim_errors)
    return errors


def is_cost_dimension(dim_type: str) -> bool:
    """Return True if the dimension type is a cost (subtracts from value)."""
    cls = DIMENSION_REGISTRY.get(dim_type)
    return cls.is_cost if cls else False


def applied_evidence_basis(dimension: str, stated: str, applied_defaults: dict[str, Any]) -> str:
    """The basis a line has earned, which may be weaker than the one stated.

    A line computed with any benchmark default is ``industry_benchmark`` whatever the
    producer said; downstream business impact has no measured form in this contract
    and is always at most ``estimated``.
    """
    if stated != "observed":
        return stated
    if applied_defaults:
        return "industry_benchmark"
    if dimension == "downstream_business_impact":
        return "estimated"
    return stated


def evaluate_dimensions(
    dimensions: list[dict[str, Any]], period_days: float | None = None
) -> list[dict[str, Any]]:
    """Calculate each dimension's value for the claim period and return enriched dicts."""
    results: list[dict[str, Any]] = []
    for dim in dimensions:
        cls = DIMENSION_REGISTRY[dim["dimension"]]
        if cls.needs_period(dim["inputs"]) and not valid_period_days(period_days):
            raise ValueError(
                f"{dim['dimension']} needs a positive period_days to scale it to the claim period"
            )
        value, period_basis = cls.calculate_for_period(dim["inputs"], period_days)
        applied = cls.defaults_applied(dim["inputs"])
        entry: dict[str, Any] = {
            "dimension": dim["dimension"],
            "value_usd": value,
            "period_basis": period_basis,
            "inputs": dim["inputs"],
            "source": dim["source"],
            "confidence": dim["confidence"],
            "stated_evidence_basis": dim["evidence_basis"],
            "evidence_basis": applied_evidence_basis(
                dim["dimension"], dim["evidence_basis"], applied
            ),
            "applied_defaults": applied,
        }
        if is_cost_dimension(dim["dimension"]):
            entry["is_cost"] = True
        if dim["dimension"] == "human_cost_of_ownership":
            ratio = HumanCostOfOwnership.displacement_ratio(dim.get("inputs", {}))
            if ratio is not None:
                entry["displacement_ratio"] = ratio
            pathway = dim.get("inputs", {}).get("reskilling_pathway")
            if pathway:
                entry["reskilling_pathway"] = pathway
        results.append(entry)
    return results
