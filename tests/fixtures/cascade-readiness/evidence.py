"""Synthetic structural mirror; contains no deployment or customer evidence."""


def route_ledger_record(ledger, baseline, effort, observed_at, period):
    """Shape of a cascade-style route ledger export; values here are placeholders."""
    return {
        "schema_version": "vef.claim.v1alpha2",
        "value_evidence": True,
        "outcome_id": "synthetic",
        "period": period,
        "timestamp": observed_at,
        "source": "synthetic",
        "status": "unknown",
        "baseline": {
            "workload_digest": baseline["workload_digest"],
            "total_signals": baseline["total_signals"],
        },
        "total_signals": ledger["total_signals"],
        "actual_ai_calls": ledger["actual_ai_calls"],
        "input_tokens": ledger["input_tokens"],
        "inference_cost_usd": ledger["inference_cost_usd"],
        "engineering_effort": [
            {"lifecycle": "recurring", "loaded_rate_usd": effort["loaded_rate_usd"]}
        ],
        "false_negative": ledger["false_negative"],
        "dropped": ledger["dropped"],
        "reproducible": True,
        "product_share": 1.0,
        "dangerous_misses": ledger["dangerous_misses"],
        "value_eligible": False,
    }


PERSISTED_MEMORY_FIELDS = ["memory_id", "signal_type", "content"]
