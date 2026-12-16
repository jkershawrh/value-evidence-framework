from __future__ import annotations

from typing import Any

_DIMENSION_LABELS = {
    "inference_cost_avoided": "Inference cost avoided",
    "infrastructure_cost_avoided": "Infrastructure cost avoided",
    "human_operational_cost_avoided": "Human operational cost avoided",
    "incident_response_value": "Incident response value",
    "downstream_business_impact": "Downstream business impact",
    "organizational_knowledge_value": "Organizational knowledge value (OKV)",
    "human_cost_of_ownership": "Human cost of ownership (HCO)",
}


def _render_dimensions(dims: list[dict[str, Any]], audience: str) -> list[str]:
    """Render value dimension breakdown lines."""
    value_dims = [d for d in dims if not d.get("is_cost")]
    cost_dims = [d for d in dims if d.get("is_cost")]

    lines = ["", "Value dimensions:"]
    for dim in value_dims:
        label = _DIMENSION_LABELS.get(dim["dimension"], dim["dimension"])
        basis = dim.get("evidence_basis", "unknown")
        conf = dim.get("confidence", "unknown")
        value = dim.get("value_usd", 0)
        line = f"- {label}: **${value:,.2f}**"
        if audience == "red-hat":
            effective = dim.get("effective_confidence", conf)
            stated = dim.get("stated_evidence_basis", basis)
            shown_basis = basis if stated == basis else f"{basis} (stated: {stated})"
            line += (
                f" (confidence: {conf}, applied: {effective}, basis: {shown_basis}, "
                f"period: {dim.get('period_basis', '—')}, source: {dim.get('source', '—')})"
            )
        else:
            line += f" ({basis})"
        lines.append(line)
        lines += _render_defaults(dim, audience)

    if cost_dims:
        lines.append("")
        lines.append("Cost dimensions (subtracted in full; never attributed or discounted):")
        for dim in cost_dims:
            label = _DIMENSION_LABELS.get(dim["dimension"], dim["dimension"])
            basis = dim.get("evidence_basis", "unknown")
            conf = dim.get("confidence", "unknown")
            value = dim.get("value_usd", 0)
            line = f"- {label}: **−${value:,.2f}**"
            if audience == "red-hat":
                line += (
                    f" (confidence: {conf}, basis: {basis}, "
                    f"period: {dim.get('period_basis', '—')}, source: {dim.get('source', '—')})"
                )
            else:
                line += f" ({basis})"
            lines.append(line)
            lines += _render_defaults(dim, audience)
            ratio = dim.get("displacement_ratio")
            if ratio is not None:
                pct = ratio * 100
                lines.append(f"  - Displacement ratio: **{pct:.1f}%** of function headcount")
            pathway = dim.get("reskilling_pathway")
            if pathway:
                lines.append("  - Reskilling pathway:")
                for entry in pathway:
                    from_role = entry.get("from", "—")
                    to_role = entry.get("to", "—")
                    status = entry.get("status", "planned")
                    lines.append(f"    - {from_role} → {to_role} ({status})")

    return lines


_STATUS_LABELS = {
    "counted": "counted",
    "directional": "directional, not counted",
    "excluded": "excluded from totals",
}


def _render_defaults(dim: dict[str, Any], audience: str) -> list[str]:
    applied = dim.get("applied_defaults") or {}
    if not applied:
        return []
    if audience != "red-hat":
        return [f"  - {len(applied)} input(s) use industry benchmark defaults"]
    return ["  - Benchmark defaults applied:"] + [
        f"    - {key} = {entry['value']:g} ({entry['source']})" for key, entry in applied.items()
    ]


def _money(value: float | None, currency: str | None = "USD") -> str:
    if value is None:
        return "unknown"
    if currency in (None, "USD"):
        return f"${value:,.2f}"
    return f"{currency} {value:,.2f}"


def _count(value: Any) -> str:
    return "unknown" if value is None else f"{value:,}"


def _cost_line(claim: dict[str, Any]) -> str:
    cost = claim["realization_cost"]
    if cost is None:
        return "Cost to realize: **unknown**; net value cannot be calculated."
    if cost == 0:
        return f"Cost to realize: **{_money(0, claim.get('currency'))} (no cost recorded)**."
    return f"Cost to realize: **{_money(cost, claim.get('currency'))}**."


def _group_label(group: dict[str, Any]) -> str:
    period = group.get("period_days")
    window = f"{period:g}-day" if period else "unstated-period"
    return f"{group.get('currency')}, {window} claims ({group.get('claims', 0)})"


def _total_lines(total: dict[str, Any], indent: str = "") -> list[str]:
    currency = total.get("currency")
    lines = [
        (
            f"{indent}- Confidence-adjusted value: "
            f"{_money(total['confidence_adjusted_value'], currency)}"
        ),
        f"{indent}- Cost to realize: {_money(total['realization_cost'], currency)}",
    ]
    if total.get("unknown_cost_claims"):
        lines.append(
            f"{indent}  - {total['unknown_cost_claims']} counted claim(s) have no realization cost"
        )
    if total.get("dimension_cost"):
        lines.append(
            f"{indent}- Human cost of ownership: {_money(total['dimension_cost'], currency)}"
        )
    lines.append(f"{indent}- Net confidence-adjusted value: {_money(total['net_value'], currency)}")
    return lines


def render_markdown(portfolio: dict[str, Any], audience: str) -> str:
    title = "Customer Value Scorecard" if audience == "customer" else "Red Hat Product Scorecard"
    total = portfolio["totals"]
    counts = portfolio.get("counts", {})
    claim_count = len(portfolio["claims"])
    lines = [
        f"# {title}",
        "",
        "## Portfolio summary",
        "",
        (
            f"Totals count only accepted, value-eligible claims: "
            f"{counts.get('counted', claim_count)} of {claim_count}."
        ),
        "",
    ]
    if total.get("mixed"):
        groups = portfolio.get("totals_by_group", [])
        lines += [
            (
                f"Counted claims span {len(groups)} currencies or claim periods, which are "
                "never added together. Each group is totalled separately:"
            ),
            "",
        ]
        for group in groups:
            lines += [f"- **{_group_label(group)}**", *_total_lines(group, "  ")]
        lines.append("")
    else:
        lines += [*_total_lines(total), ""]
    directional = portfolio.get("directional_totals_by_group") or []
    if counts.get("directional") and directional:
        values = "; ".join(
            f"{_money(g['confidence_adjusted_value'], g['currency'])}"
            + (f" ({_group_label(g)})" if len(directional) > 1 else "")
            for g in directional
        )
        lines += [
            (
                f"Directional, not counted ({counts['directional']} claim(s) not yet accepted): "
                f"confidence-adjusted {values}."
            ),
            "",
        ]
    if counts.get("excluded"):
        lines += [f"Excluded (expired or rejected): {counts['excluded']} claim(s).", ""]
    if audience == "red-hat":
        costs = (total["realization_cost"], total.get("dimension_cost", 0))
        total_cost = None if None in costs else sum(costs)
        adjusted = total["confidence_adjusted_value"]
        leverage = adjusted / total_cost if total_cost and adjusted is not None else None
        if total.get("mixed"):
            leverage_line = (
                "- Portfolio value leverage: not measurable across currencies or periods"
            )
        elif not counts.get("counted", claim_count):
            leverage_line = "- Portfolio value leverage: not measurable (no counted claims)"
        elif leverage is None:
            leverage_line = "- Portfolio value leverage: not measurable (realization cost missing)"
        else:
            leverage_line = f"- Portfolio value leverage: {leverage:.2f}x"
        lines += [leverage_line, ""]
    lines += ["## Claims", ""]
    for claim in portfolio["claims"]:
        status = claim.get("status", "counted")
        state = claim.get("validation_state") or "unstated"
        lines += [
            (
                f"### {claim['product']}: {claim['id']} — {claim['rating'].upper()} "
                f"({state}; {_STATUS_LABELS.get(status, status)})"
            ),
            "",
            *(
                [f"Claim period: {claim['period_days']:g} day(s).", ""]
                if claim.get("period_days")
                else []
            ),
            (
                f"Attributable value: "
                f"**{_money(claim['attributable_value'], claim.get('currency'))}**; "
                f"confidence-adjusted: "
                f"**{_money(claim['confidence_adjusted_value'], claim.get('currency'))}**."
            ),
            _cost_line(claim),
        ]
        if audience == "red-hat" and claim.get("confidence_cap"):
            lines.append(
                f"Confidence: stated {claim['stated_confidence']}, "
                f"applied {claim['applied_confidence']} ({claim['confidence_cap']})."
            )
        if audience == "red-hat":
            leverage = claim["value_leverage"]
            lines.append(
                f"Value leverage: **{leverage:.2f}x**."
                if leverage is not None
                else "Value leverage cannot be calculated until realization cost is supplied."
            )
        dims = claim.get("value_dimensions")
        if dims:
            lines += _render_dimensions(dims, audience)
        usage = claim.get("ai_usage", {})
        if usage.get("baseline_eligible_signals") is not None:
            lines += [
                "",
                (
                    f"AI-eligible baseline population: "
                    f"**{_count(usage.get('baseline_eligible_signals'))}**; "
                    f"baseline AI calls: **{_count(usage.get('baseline_ai_calls'))}**; "
                    f"AI calls with {claim['product']}: "
                    f"**{_count(usage.get('product_ai_calls'))}**."
                ),
            ]
        engineering = claim.get("engineering_cost", {})
        if engineering.get("initial") or engineering.get("recurring"):
            lines.append(
                f"Engineering cost — initial: **${engineering['initial']:,.2f}**; "
                f"recurring: **${engineering['recurring']:,.2f}**."
            )
        if claim.get("engineering_effort_cost"):
            lines.append(
                f"Engineering effort included in realization cost: "
                f"**${claim['engineering_effort_cost']:,.2f}**."
            )
        if claim["gaps"]:
            lines += ["", "Evidence gaps:"] + [f"- {gap}" for gap in claim["gaps"]]
        lines.append("")
    lines += [
        "---",
        "This scorecard reports modeled evidence, not a guarantee of causation or savings.",
    ]
    return "\n".join(lines) + "\n"
