import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from value_evidence.contract import load_schema, validate_claim_contract

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = sorted((ROOT / "examples").glob("*.json"))
PACKAGED = ROOT / "src" / "value_evidence" / "schemas"


def vef(*args):
    return subprocess.run(
        [sys.executable, "-m", "value_evidence.cli", *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )


def hypothesis_claim(**overrides):
    value = {
        "schema_version": "vef.claim.v1alpha2",
        "id": "p.hypothesis",
        "product": "product",
        "outcome_id": "outcome-1",
        "value_type": "cost_avoidance",
        "measurement": {"observed": 10, "unit": "hours"},
        "counterfactual": {"method": "expert_estimate", "expected_without_product": 30},
        "attribution": {"product_share": 0.5, "competing_factors": ["training"]},
        "financial_model": {"gross_value": 100, "currency": "USD", "customer_validated": False},
        "evidence": {
            "confidence": "low",
            "sources": ["research-backlog"],
            "reproducible": False,
            "validation_state": "hypothesis",
            "value_eligible": False,
        },
        "realization_cost": 10,
    }
    value.update(overrides)
    return value


def test_packaged_schemas_match_canonical_copies():
    canonical = sorted(p.name for p in (ROOT / "schemas").glob("*.json"))
    assert canonical == sorted(p.name for p in PACKAGED.glob("*.json"))
    for name in canonical:
        assert (PACKAGED / name).read_bytes() == (ROOT / "schemas" / name).read_bytes(), name


def test_packaged_schema_loads():
    assert load_schema("claim.v1alpha2.json")["title"].startswith("Value Evidence Framework")


def test_hypothesis_claim_conforms():
    assert validate_claim_contract(hypothesis_claim()) == []


def test_value_eligible_claim_with_string_sources_fails_closed():
    claim = hypothesis_claim()
    claim["evidence"]["value_eligible"] = True
    errors = " | ".join(validate_claim_contract(claim))
    assert "is not of type 'object'" in errors
    assert "customer_validated" in errors
    assert "counterfactual.method" in errors


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("realization_cost", {"fully_loaded": False}, "realization_cost must be a number"),
        ("realization_cost", "NaN", "realization_cost must be a number"),
        ("financial_model", "oops", "financial_model must be an object"),
    ],
)
def test_malformed_values_are_reported_not_raised(field, value, expected):
    errors = validate_claim_contract(hypothesis_claim(**{field: value}))
    assert any(expected in error for error in errors), errors


def test_unknown_gross_value_and_share_are_reported():
    claim = hypothesis_claim()
    claim["financial_model"]["gross_value"] = "UNKNOWN"
    claim["attribution"]["product_share"] = None
    errors = validate_claim_contract(claim)
    assert "financial_model.gross_value must be a number (got 'UNKNOWN')" in errors
    assert "attribution.product_share must be a number between 0 and 1" in errors


def test_non_object_claim_is_reported():
    assert validate_claim_contract(["not", "a", "claim"]) == ["claim must be a JSON object"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.name)
def test_every_example_validates_and_scores(example):
    assert vef("validate", str(example)).returncode == 0
    for audience in ("customer", "red-hat"):
        result = vef("score", str(example), "--audience", audience)
        assert result.returncode == 0, result.stderr


def test_cli_validate_reports_errors_without_traceback(tmp_path):
    path = tmp_path / "claims.json"
    path.write_text(json.dumps({"claims": [hypothesis_claim(realization_cost={"x": 1})]}))
    result = vef("validate", str(path))
    assert result.returncode == 1
    assert "Traceback" not in result.stderr
    assert json.loads(result.stdout)["valid"] is False


def test_cli_score_refuses_invalid_claims(tmp_path):
    path = tmp_path / "claims.json"
    claim = hypothesis_claim()
    claim["evidence"]["value_eligible"] = True
    path.write_text(json.dumps([claim]))
    result = vef("score", str(path))
    assert result.returncode == 1
    assert result.stdout == ""
    assert "refusing to score" in result.stderr


def test_cli_reports_unreadable_file():
    result = vef("validate", "does-not-exist.json")
    assert result.returncode == 2
    assert "Traceback" not in result.stderr


def test_cli_reads_a_single_claim_document(tmp_path):
    """Product exporters write one claim per file, not a {"claims": [...]} wrapper."""
    path = tmp_path / "claim.json"
    path.write_text(json.dumps(hypothesis_claim()))
    assert vef("validate", str(path)).returncode == 0
    assert vef("score", str(path)).returncode == 0


def test_cli_validate_reports_portfolio_errors(tmp_path):
    path = tmp_path / "claims.json"
    first = hypothesis_claim(id="a", outcome_id="Shared-Outcome")
    second = hypothesis_claim(id="b", outcome_id="shared_outcome")
    first["attribution"]["product_share"] = second["attribution"]["product_share"] = 0.6
    path.write_text(json.dumps([first, second]))
    result = vef("validate", str(path))
    assert result.returncode == 1
    assert "exceeds 100%" in json.loads(result.stdout)["errors"]["<portfolio>"][0]
