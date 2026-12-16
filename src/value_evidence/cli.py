from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .contract import validate_claim_contract
from .evalcard import derive_source, validate_card
from .inspector import inspect_repository, load_policy, render_inspection_markdown
from .model import evaluate_portfolio, portfolio_errors
from .scorecard import render_markdown


def _claims(path: str) -> list:
    data = json.loads(Path(path).read_text())
    if isinstance(data, dict) and "claims" not in data and "id" in data:
        return [data]  # a single claim document, as product exporters write them
    claims = data.get("claims") if isinstance(data, dict) else data
    if not isinstance(claims, list):
        raise TypeError(
            "claims file must be one claim, a list of claims, or an object with a 'claims' list"
        )
    return claims


def _claim_errors(claims: list) -> dict[str, list[str]]:
    failures: dict[str, list[str]] = {}
    for index, claim in enumerate(claims):
        errors = validate_claim_contract(claim)
        if errors:
            key = claim.get("id") if isinstance(claim, dict) else None
            failures[str(key) if key else f"claims[{index}]"] = errors
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(prog="vef")
    sub = parser.add_subparsers(dest="command", required=True)
    validate = sub.add_parser("validate")
    validate.add_argument("file")
    score = sub.add_parser("score")
    score.add_argument("file")
    score.add_argument("--audience", choices=("customer", "red-hat"), default="customer")
    score.add_argument("--format", choices=("markdown", "json"), default="markdown")
    inspect = sub.add_parser("inspect")
    inspect.add_argument("repo")
    inspect.add_argument("--format", choices=("markdown", "json"), default="markdown")
    inspect.add_argument("--output")
    inspect.add_argument("--config")
    evalcard = sub.add_parser("evalcard")
    evalcard.add_argument("card")
    evalcard.add_argument("--uri", required=True)
    evalcard.add_argument("--retrieved-at")
    args = parser.parse_args()
    if args.command == "inspect":
        try:
            default_policy = Path(args.repo) / ".vef" / "inspect.yaml"
            policy_path = args.config or (str(default_policy) if default_policy.is_file() else None)
            policy = load_policy(policy_path) if policy_path else None
            report = inspect_repository(args.repo, policy=policy)
        except (OSError, TypeError, ValueError) as exc:
            parser.error(str(exc))
        rendered = (
            json.dumps(report, indent=2, sort_keys=True) + "\n"
            if args.format == "json"
            else render_inspection_markdown(report)
        )
        if args.output:
            Path(args.output).write_text(rendered)
        else:
            print(rendered, end="")
        return 0
    if args.command == "evalcard":
        try:
            card = json.loads(Path(args.card).read_text())
        except (OSError, ValueError) as exc:
            parser.error(f"cannot read card from {args.card}: {exc}")
        errors = validate_card(card)
        if errors:
            print(json.dumps({"valid": False, "errors": errors}, indent=2))
            return 1
        source = derive_source(card, args.uri, retrieved_at=args.retrieved_at)
        print(json.dumps({"valid": True, "source": source}, indent=2))
        return 0
    try:
        claims = _claims(args.file)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(f"cannot read claims from {args.file}: {exc}")
    failures = _claim_errors(claims)
    if not failures:
        cross = portfolio_errors(claims)
        if cross:
            failures["<portfolio>"] = cross
    if args.command == "validate":
        print(json.dumps({"valid": not failures, "errors": failures}, indent=2))
        return 1 if failures else 0
    if failures:
        print(json.dumps({"valid": False, "errors": failures}, indent=2), file=sys.stderr)
        print("vef score: refusing to score claims that fail validation", file=sys.stderr)
        return 1
    try:
        portfolio = evaluate_portfolio(claims)
    except ValueError as exc:
        print(f"vef score: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(portfolio, indent=2)
        if args.format == "json"
        else render_markdown(portfolio, args.audience),
        end="",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
