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


def schema_errors(claim: Any) -> list[str]:
    """Return claim-contract (JSON Schema) violations, including value-eligibility rules."""
    validator = Draft202012Validator(load_schema(CLAIM_SCHEMA), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(claim), key=lambda e: (_location(e), e.message))
    return [f"schema: {_location(error)}: {error.message}" for error in errors]


def validate_claim_contract(claim: Any) -> list[str]:
    """Validate a claim against the published contract and the calculation rules.

    Fails closed: a claim is valid only when it conforms to ``vef.claim.v1alpha2``
    (which enforces the ``value_eligible`` boundary) and passes the kernel's own
    semantic checks. Malformed values are reported, never raised.
    """
    if not isinstance(claim, dict):
        return ["claim must be a JSON object"]
    return schema_errors(claim) + validate_claim(claim)
