"""Portable claim contract validation.

The canonical schemas live in the repository's top-level ``schemas/`` directory.
Byte-identical copies ship inside the package (``value_evidence/schemas``) so an
installed ``vef`` can validate without a source checkout; a test keeps the two in
step.
"""

from __future__ import annotations

import json
from functools import cache
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from .model import validate_claim

CLAIM_SCHEMA = "claim.v1alpha2.json"
DIMENSIONS_SCHEMA = "value-dimensions.v1alpha1.json"


@cache
def load_schema(name: str) -> dict[str, Any]:
    """Load a packaged schema by file name, failing loudly if it is missing."""
    resource = files("value_evidence").joinpath("schemas", name)
    if not resource.is_file():
        raise FileNotFoundError(f"packaged schema missing: {name}")
    return json.loads(resource.read_text())


def _location(error: Any) -> str:
    path = ".".join(str(part) for part in error.absolute_path)
    return path or "<root>"


def _errors(schema: str, document: Any, prefix: str = "") -> list[str]:
    """Schema violations, located by path; ``prefix`` places a sub-document in its claim."""
    validator = Draft202012Validator(load_schema(schema), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(document), key=lambda e: (_location(e), e.message))
    results = []
    for error in errors:
        where = _location(error)
        if prefix:
            where = prefix if where == "<root>" else f"{prefix}.{where}"
        results.append(f"schema: {where}: {error.message}")
    return results


def schema_errors(claim: Any) -> list[str]:
    """Return claim-contract (JSON Schema) violations, including value-eligibility rules.

    Value dimensions are also checked against their own published schema.
    """
    errors = _errors(CLAIM_SCHEMA, claim)
    financial = claim.get("financial_model") if isinstance(claim, dict) else None
    dimensions = financial.get("value_dimensions") if isinstance(financial, dict) else None
    if isinstance(dimensions, list):
        errors += _errors(DIMENSIONS_SCHEMA, dimensions, "financial_model.value_dimensions")
    return errors


def validate_claim_contract(claim: Any) -> list[str]:
    """Validate a claim against the published contract and the calculation rules.

    Fails closed: a claim is valid only when it conforms to ``vef.claim.v1alpha2``
    (which enforces the ``value_eligible`` boundary) and passes the kernel's own
    semantic checks. Malformed values are reported, never raised.
    """
    if not isinstance(claim, dict):
        return ["claim must be a JSON object"]
    return schema_errors(claim) + validate_claim(claim)
