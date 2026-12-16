"""Read-only, deterministic repository evidence-readiness inspection.

Rubric calibration (vef.readiness.v1alpha2): a term counts only where the code uses it as
structure, never merely mentions it. Python dict keys, subscripts, ``.get()`` keys, keyword
arguments, typed class fields, attributes and parameters are fields; JSON object keys are
fields. Bare variable names, string lists and comments are not. Each rule must be satisfied by
one production file (a single contract), and rules that need tests require a test that imports
that module or exercises the same fields. TDD terms must appear in test function names.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "vef.readiness.v1alpha2"
CLAIM_VERSION = re.compile(r"\bvef\.claim\.v\d+(?:alpha|beta)?\d*\b")
CONTRACT_SUFFIXES = {".py", ".json", ".yaml", ".yml"}
MAX_FILE_BYTES = 1_000_000
GENERATED_PARTS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "dist",
    "build",
    "local-evidence",
    "__pycache__",
}


FIELD = "field"
VALUE = "value"
DECLARED = "declared"
CALL = "call"
IMPORT = "import"
TEST_NAME = "test_name"


@dataclass(frozen=True)
class Rule:
    id: str
    category: str
    points: int
    terms: tuple[str, ...]
    missing: str
    falsification: str
    needs_test: bool = False
    kinds: tuple[str, ...] = (FIELD,)


@dataclass
class FileIndex:
    path: str
    is_test: bool
    modules: frozenset[str]
    tokens: dict[str, dict[str, int]]  # kind -> token -> first line
    imports: frozenset[str]
    strings: frozenset[str] = frozenset()  # test files only: string constants, for path links

    def has(self, term: str, kinds: tuple[str, ...]) -> bool:
        return any(term in self.tokens.get(kind, {}) for kind in kinds)

    def line(self, term: str, kinds: tuple[str, ...]) -> int:
        return min(self.tokens[k][term] for k in kinds if term in self.tokens.get(k, {}))


RULES = (
    Rule(
        "BDD-001",
        "BDD",
        10,
        ("outcome_id", "period", "total_signals"),
        "Define a bounded, customer-observable outcome and measured population.",
        "No executable contract binds the outcome, period, and population.",
    ),
    Rule(
        "EDD-001",
        "EDD",
        10,
        ("timestamp", "source", "unknown"),
        "Capture timestamped provenance and preserve unknown measurements.",
        "Evidence records cannot distinguish observed, missing, and asserted values.",
        kinds=(FIELD, VALUE),
    ),
    Rule(
        "EDD-002",
        "EDD",
        10,
        ("false_negative", "dropped", "reproducible"),
        "Record quality failures, dropped work, and reproducibility metadata.",
        "Safety or collection failures are absent from validated evidence.",
    ),
    Rule(
        "CDD-001",
        "CDD",
        10,
        ("schema_version", "validate", "value_evidence"),
        "Add a versioned, validated VEF export contract.",
        "The exporter and its compatibility contract are not tested together.",
        True,
        (FIELD, CALL, IMPORT),
    ),
    Rule(
        "CBT-001",
        "CBT",
        10,
        ("baseline", "workload_digest", "total_signals"),
        "Add an independently observed baseline matched to the measured population.",
        "Baseline and treatment populations cannot be reconciled.",
        True,
    ),
    Rule(
        "CBT-002",
        "CBT",
        10,
        ("counterfactual", "competing_factors", "method"),
        "Record the comparison method and competing explanations.",
        "The no-product world or alternative explanations are not represented.",
    ),
    Rule(
        "SAFE-001",
        "Safety",
        10,
        ("product_share", "dangerous_misses", "value_eligible"),
        "Fail financial claims closed on safety failures and constrain attribution.",
        "Unsafe outcomes or shared value can still produce an uncapped claim.",
        True,
    ),
    Rule(
        "ECON-001",
        "Economics",
        10,
        ("actual_ai_calls", "input_tokens", "inference_cost_usd"),
        "Measure actual AI participation, tokens, and inference cost.",
        "Compression is used without measured AI consumption.",
    ),
    Rule(
        "ECON-002",
        "Economics",
        10,
        ("engineering_effort", "recurring", "loaded_rate_usd"),
        "Capture initial and recurring ruleset/engineering effort at loaded rates.",
        "Realization cost omits bounded engineering effort.",
        kinds=(FIELD, VALUE),
    ),
    Rule(
        "TDD-001",
        "TDD",
        10,
        ("negative", "replay", "deterministic"),
        "Test negative value, deterministic replay, and reproducible reporting.",
        "The calculation can only demonstrate favorable or non-reproducible results.",
        True,
        (TEST_NAME,),
    ),
)

CATEGORY_MAX = {
    "BDD": 10,
    "EDD": 20,
    "CDD": 10,
    "CBT": 20,
    "Safety": 10,
    "Economics": 20,
    "TDD": 10,
}


def load_policy(path: str) -> dict[str, Any]:
    """Load the deliberately small, non-scoring inspect policy format."""
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"inspection policy not found: {source}")
    text = source.read_text()
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = _simple_yaml(text)
    if not isinstance(value, dict):
        raise TypeError("inspection policy must be a mapping")
    allowed = {"exporters", "evidence_schemas", "test_commands", "ignore_paths"}
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"unknown inspection policy keys: {', '.join(sorted(unknown))}")
    for key, item in value.items():
        if not isinstance(item, list) or not all(isinstance(v, str) for v in item):
            raise ValueError(f"inspection policy {key} must be a list of strings")
        if key != "test_commands" and any(
            Path(v).is_absolute() or ".." in Path(v).parts for v in item
        ):
            raise ValueError(f"inspection policy {key} paths must stay within the repository")
    return value


def _simple_yaml(text: str) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    current: str | None = None
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line.startswith((" ", "-")) and line.endswith(":"):
            current = line[:-1].strip()
            result[current] = []
        elif current and line.lstrip().startswith("- "):
            result[current].append(line.lstrip()[2:].strip().strip("'\""))
        else:
            raise ValueError(f"invalid inspection policy YAML at line {number}")
    return result


def _tracked_files(repo: Path, ignored: set[str]) -> list[Path]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "ls-files", "-z"], check=True, capture_output=True
        )
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise ValueError(f"not a readable git repository: {repo}") from exc
    paths = []
    for raw in proc.stdout.split(b"\0"):
        if not raw:
            continue
        rel = Path(raw.decode("utf-8", errors="surrogateescape"))
        if any(part in GENERATED_PARTS for part in rel.parts):
            continue
        if any(rel == Path(item) or Path(item) in rel.parents for item in ignored):
            continue
        full = repo / rel
        if full.is_symlink() or not full.is_file() or full.stat().st_size > MAX_FILE_BYTES:
            continue
        paths.append(rel)
    return sorted(paths, key=lambda p: p.as_posix())


def _read_text(path: Path) -> str | None:
    try:
        raw = path.read_bytes()
        if b"\0" in raw:
            return None
        return raw.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _add(found: dict[str, dict[str, int]], kind: str, value: str, line: int) -> None:
    bucket = found.setdefault(kind, {})
    for token in _tokens(value):
        bucket[token] = min(bucket.get(token, line), line)


def _str_const(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _add_import(found: dict[str, dict[str, int]], module: str, line: int) -> None:
    """Index a dotted import and each component, so value_evidence.model is value_evidence."""
    _add(found, IMPORT, module, line)
    for part in module.split("."):
        _add(found, IMPORT, part, line)


def _python_tokens(tree: ast.AST) -> tuple[dict[str, dict[str, int]], set[str]]:
    """Index structural uses only. Bare names, string lists and comments are not fields."""
    found: dict[str, dict[str, int]] = {}
    imports: set[str] = set()
    for node in ast.walk(tree):
        line = getattr(node, "lineno", 1)
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if (name := _str_const(key)) is not None:
                    _add(found, FIELD, name, getattr(key, "lineno", line))
            for value in node.values:
                if (text := _str_const(value)) is not None:
                    _add(found, VALUE, text, getattr(value, "lineno", line))
        elif isinstance(node, ast.Compare):
            for comparator in (node.left, *node.comparators):
                elements = (
                    comparator.elts
                    if isinstance(comparator, (ast.List, ast.Tuple, ast.Set))
                    else [comparator]
                )
                for element in elements:
                    if (text := _str_const(element)) is not None:
                        _add(found, VALUE, text, line)
        elif isinstance(node, ast.Subscript):
            if (name := _str_const(node.slice)) is not None:
                _add(found, FIELD, name, line)
        elif isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called:
                _add(found, CALL, called, line)
            if (
                isinstance(func, ast.Attribute)
                and func.attr in {"get", "pop", "setdefault"}
                and node.args
                and (name := _str_const(node.args[0])) is not None
            ):
                _add(found, FIELD, name, line)
            for keyword in node.keywords:
                if keyword.arg:
                    _add(found, FIELD, keyword.arg, line)
                if (text := _str_const(keyword.value)) is not None:
                    _add(found, VALUE, text, line)
        elif isinstance(node, ast.Attribute):
            _add(found, FIELD, node.attr, line)
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                    _add(found, FIELD, item.target.id, item.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _add(found, TEST_NAME, node.name, line)
            arguments = node.args
            for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
                if arg.arg not in {"self", "cls"}:
                    _add(found, FIELD, arg.arg, arg.lineno)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            # A named list/tuple of strings declares a record layout (privacy checks only).
            if isinstance(node.value, (ast.List, ast.Tuple)):
                for element in node.value.elts:
                    if (name := _str_const(element)) is not None:
                        _add(found, DECLARED, name, getattr(element, "lineno", line))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
                _add_import(found, alias.name, line)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            _add_import(found, node.module, line)
            for alias in node.names:
                imports.add(f"{node.module}.{alias.name}")
    for token, first in found.get(FIELD, {}).items():
        declared = found.setdefault(DECLARED, {})
        declared[token] = min(declared.get(token, first), first)
    return found, imports


def _json_tokens(value: Any) -> dict[str, dict[str, int]]:
    found: dict[str, dict[str, int]] = {}

    def walk(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                _add(found, FIELD, str(key), 1)
                _add(found, DECLARED, str(key), 1)
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)
        elif isinstance(item, str) and len(item) <= 200:
            _add(found, VALUE, item, 1)

    walk(value)
    return found


def _module_names(rel: Path) -> frozenset[str]:
    """Every dotted suffix a test might import this file as (``src/a/b.py`` -> a.b, b)."""
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return frozenset(".".join(parts[i:]) for i in range(len(parts)) if parts[i:])


def _index_file(repo: Path, rel: Path) -> FileIndex | None:
    if rel.suffix not in {".py", ".json"}:
        return None
    text = _read_text(repo / rel)
    if text is None:
        return None
    imports: set[str] = set()
    if rel.suffix == ".py":
        try:
            tokens, imports = _python_tokens(ast.parse(text))
        except SyntaxError:
            return None
    else:
        try:
            tokens = _json_tokens(json.loads(text))
        except json.JSONDecodeError:
            return None
    is_test = any(part in {"test", "tests"} or part.startswith("test_") for part in rel.parts)
    modules = _module_names(rel)
    # A module is its own contract name: value_evidence.py counts as importing value_evidence.
    for module in modules:
        _add(tokens, IMPORT, module, 1)
    strings: frozenset[str] = frozenset()
    if is_test and rel.suffix == ".py":
        strings = frozenset(
            node.value
            for node in ast.walk(ast.parse(text))
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and len(node.value) < 300
        )
    return FileIndex(rel.as_posix(), is_test, modules, tokens, frozenset(imports), strings)


def _tokens(value: str) -> set[str]:
    normalized = "".join(ch.lower() if ch.isalnum() else "_" for ch in value)
    pieces = {p for p in normalized.split("_") if len(p) > 2}
    pieces.update((normalized, f"exact:{normalized}"))
    return pieces


def _revision(repo: Path) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], check=False, capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise ValueError(f"repository has no commits to inspect: {repo}")
    return proc.stdout.strip()


def inspect_repository(path: str | Path, policy: dict[str, Any] | None = None) -> dict[str, Any]:
    repo = Path(path).resolve()
    if not repo.is_dir():
        raise ValueError(f"repository not found: {repo}")
    policy = policy or {}
    ignored = set(policy.get("ignore_paths", []))
    files = _tracked_files(repo, ignored)
    indexes = [index for rel in files if (index := _index_file(repo, rel)) is not None]
    production = [index for index in indexes if not index.is_test]
    tests = [index for index in indexes if index.is_test]

    links = _test_links(production, tests)
    conflicts = _claim_contract_conflicts(repo, files)
    findings = []
    category_scores = {name: 0 for name in CATEGORY_MAX}
    for rule in RULES:
        status, refs = _evaluate_rule(rule, production, tests, links)
        extra: dict[str, Any] = {}
        if rule.id == "CDD-001" and conflicts:
            # A contract that names an unpublished version, or claims that fail the
            # published contract, is not a working contract however well it is structured.
            if status == "met":
                status = "partial"
            refs = sorted(
                {(r["path"], r["line"]): r for r in [*refs, *conflicts]}.values(), key=_ref_key
            )
            refs = [{"path": r["path"], "line": r["line"], "kind": "structural"} for r in refs]
            extra = {"contract_conflicts": conflicts}
        passed = status == "met"
        awarded = rule.points if passed else 0
        category_scores[rule.category] += awarded
        findings.append(
            {
                "id": rule.id,
                "category": rule.category,
                "criterion": rule.id,
                "status": status,
                "severity": "info" if passed else "high",
                "points_awarded": awarded,
                "points_available": rule.points,
                "evidence": refs,
                "missing_capability": None
                if passed
                else (
                    f"{rule.missing} {conflicts[0]['issue']}."
                    if extra and conflicts
                    else rule.missing
                ),
                "falsification_condition": rule.falsification,
                **extra,
            }
        )

    safety_warnings = _safety_warnings(production)
    raw_score = sum(category_scores.values())
    caps: list[tuple[int, str]] = []
    if not any(f["id"].startswith("CBT") and f["status"] == "met" for f in findings):
        caps.append((49, "no counterfactual structure"))
    if next(f for f in findings if f["id"] == "SAFE-001")["status"] != "met":
        caps.append((49, "no validated safety/failure structure"))
    if next(f for f in findings if f["id"] == "ECON-002")["status"] != "met":
        caps.append((69, "no realization-cost structure"))
    if safety_warnings:
        caps.append((49, "sensitive payload fields in evidence/report structures"))
    score = min([raw_score, *(cap for cap, _ in caps)])
    rating = "green" if score >= 80 else "amber" if score >= 50 else "red"
    proof_state = _proof_state(findings, safety_warnings)
    cost_plus = _cost_plus_state(production)
    categories = [
        {"id": name, "score": category_scores[name], "max_score": maximum}
        for name, maximum in CATEGORY_MAX.items()
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "repository": {"name": repo.name, "revision": _revision(repo)},
        "grade": {
            "score": score,
            "rating": rating,
            "raw_score": raw_score,
            "caps": [{"maximum": cap, "reason": reason} for cap, reason in sorted(caps)],
        },
        "proof_state": proof_state,
        "cost_plus_state": cost_plus,
        "categories": categories,
        "findings": findings,
        "implementation_options": _implementation_options(findings, safety_warnings),
        "safety_warnings": safety_warnings,
        "disclaimer": "Repository structure indicates readiness; it is not proof of realized value.",
    }


def _published_claim_version() -> str:
    from .contract import CLAIM_SCHEMA, load_schema

    return load_schema(CLAIM_SCHEMA)["properties"]["schema_version"]["const"]


def _claim_documents(data: Any) -> list[dict[str, Any]]:
    """VEF claims in a parsed JSON document: one claim, a list, or a {"claims": [...]} file."""
    if isinstance(data, dict) and isinstance(data.get("claims"), list):
        items = data["claims"]
    elif isinstance(data, list):
        items = data
    else:
        items = [data]
    return [
        item
        for item in items
        if isinstance(item, dict) and str(item.get("schema_version", "")).startswith("vef.claim.")
    ]


def _claim_contract_conflicts(repo: Path, files: list[Path]) -> list[dict[str, Any]]:
    """Where production code or data contradicts the published VEF claim contract.

    Static only: no repository code runs. Two signals count:

    - a ``vef.claim.*`` version that VEF does not publish, declared in code, a contract
      schema or configuration (an exporter written against an unpublished draft);
    - a tracked claim document that fails ``validate_claim_contract``.

    Tests and prose are not checked: they may hold deliberate negative examples and
    migration notes.
    """
    from .contract import validate_claim_contract

    published = _published_claim_version()
    conflicts: dict[tuple[str, str], dict[str, Any]] = {}
    for rel in files:
        is_test = any(part in {"test", "tests"} or part.startswith("test_") for part in rel.parts)
        if is_test or rel.suffix not in CONTRACT_SUFFIXES:
            continue
        text = _read_text(repo / rel)
        if text is None:
            continue
        path = rel.as_posix()
        for match in CLAIM_VERSION.finditer(text):
            if match.group(0) != published:
                issue = (
                    f"{path} declares {match.group(0)}, which VEF does not publish "
                    f"(current: {published})"
                )
                line = text.count("\n", 0, match.start()) + 1
                conflicts.setdefault((path, issue), {"path": path, "line": line, "issue": issue})
        if rel.suffix != ".json":
            continue
        try:
            claims = _claim_documents(json.loads(text))
        except json.JSONDecodeError:
            continue
        for claim in claims:
            if claim.get("schema_version") != published:
                continue  # already reported as an unpublished version
            errors = validate_claim_contract(claim)
            if errors:
                issue = (
                    f"{path} holds claim {claim.get('id', '?')} that fails the {published} "
                    f"contract ({len(errors)} error(s), first: {errors[0]})"
                )
                conflicts.setdefault((path, issue), {"path": path, "line": 1, "issue": issue})
    return sorted(conflicts.values(), key=lambda c: (c["path"], c["line"], c["issue"]))


def _ref(path: str, line: int) -> dict[str, Any]:
    return {"path": path, "line": line, "kind": "structural"}


def _test_links(production: list[FileIndex], tests: list[FileIndex]) -> dict[str, set[str]]:
    """Map each test path to the production files it imports or loads by file name."""
    by_module: dict[str, set[str]] = {}
    by_name: dict[str, set[str]] = {}
    for index in production:
        for module in index.modules:
            by_module.setdefault(module, set()).add(index.path)
        by_name.setdefault(Path(index.path).name, set()).add(index.path)
    links: dict[str, set[str]] = {}
    for test in tests:
        linked: set[str] = set()
        for name in test.imports:
            linked |= by_module.get(name, set())
        for text in test.strings:
            linked |= by_name.get(Path(text).name, set()) if text else set()
        links[test.path] = linked
    return links


def _evaluate_rule(
    rule: Rule,
    production: list[FileIndex],
    tests: list[FileIndex],
    links: dict[str, set[str]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Return (met|partial|missing, structural references) for one rubric rule."""
    links = _test_links(production, tests) if links is None else links
    if rule.kinds == (TEST_NAME,):
        refs = []
        for term in rule.terms:
            owner = next((t for t in tests if t.has(term, rule.kinds)), None)
            if owner:
                refs.append(_ref(owner.path, owner.line(term, rule.kinds)))
        status = "met" if len(refs) == len(rule.terms) else "partial" if refs else "missing"
        return status, sorted({(r["path"], r["line"]): r for r in refs}.values(), key=_ref_key)

    def coverage(index: FileIndex) -> int:
        return sum(index.has(term, rule.kinds) for term in rule.terms)

    def contract_ref(index: FileIndex) -> dict[str, Any]:
        lines = [index.line(t, rule.kinds) for t in rule.terms if index.has(t, rule.kinds)]
        return _ref(index.path, min(lines))

    ranked = sorted((f for f in production if coverage(f)), key=lambda f: (-coverage(f), f.path))
    for contract in ranked:
        complete = coverage(contract) == len(rule.terms)
        if not rule.needs_test:
            if complete:
                return "met", [contract_ref(contract)]
            break
        for test in tests:
            linked = contract.path in links[test.path]
            # A linked test may supply the terms its contract lacks (e.g. the validation of
            # an exporter lives in its test); an unlinked test must exercise every field.
            if (
                linked
                and all(contract.has(t, rule.kinds) or test.has(t, rule.kinds) for t in rule.terms)
            ) or (complete and all(test.has(t, rule.kinds) for t in rule.terms)):
                return "met", [contract_ref(contract), _ref(test.path, 1)]

    refs = []
    for term in rule.terms:
        owner = next((f for f in production if f.has(term, rule.kinds)), None)
        if owner:
            refs.append(_ref(owner.path, owner.line(term, rule.kinds)))
    refs = sorted({(r["path"], r["line"]): r for r in refs}.values(), key=_ref_key)
    return ("partial" if refs else "missing"), refs


def _ref_key(ref: dict[str, Any]) -> tuple[str, int]:
    return ref["path"], ref["line"]


# Sets, not lists: a named list or tuple of field names reads as a record layout.
SENSITIVE_FIELDS = frozenset({"customer_payload", "raw_payload", "secret_value", "signal_content"})
EVIDENCE_PATH_WORDS = ("evidence", "report", "export", "scorecard")
PERSISTENCE_PATH_WORDS = ("memory", "evidence", "report", "export", "ledger", "state")
PERSISTENCE_FIELDS = frozenset({"memory_id", "archive", "persisted", "jsonl"})


def _safety_warnings(production: list[FileIndex]) -> list[dict[str, Any]]:
    """Flag sensitive payload fields that production evidence/report structures declare.

    Only declared record layouts count (fields, JSON keys, and named lists or tuples of
    field names), so code that merely checks for sensitive names does not trip it. Only
    paths and field names influence this; values are never read into the report.
    """
    refs = []
    for index in production:
        if not any(word in index.path.lower() for word in EVIDENCE_PATH_WORDS):
            continue
        declared = index.tokens.get(DECLARED, {})
        refs.extend(
            _ref(index.path, declared[f"exact:{name}"])
            for name in sorted(SENSITIVE_FIELDS)
            if f"exact:{name}" in declared
        )
    if refs:
        return [
            {
                "id": "DATA-001",
                "severity": "critical",
                "message": "Sensitive payload field appears in an evidence/report structure.",
                "evidence": sorted({_ref_key(r): r for r in refs}.values(), key=_ref_key)[:3],
            }
        ]
    # A signal payload persisted in a memory/evidence record is sensitive even when its
    # contract represents the two fields separately.
    raw_refs = []
    for index in production:
        declared = index.tokens.get(DECLARED, {})
        if (
            any(word in index.path.lower() for word in PERSISTENCE_PATH_WORDS)
            and ("exact:signal" in declared or "exact:signal_type" in declared)
            and "exact:content" in declared
            and any(f"exact:{name}" in declared for name in PERSISTENCE_FIELDS)
        ):
            raw_refs.append(_ref(index.path, declared["exact:content"]))
    if raw_refs:
        return [
            {
                "id": "DATA-001",
                "severity": "critical",
                "message": "Raw signal content appears in a persisted evidence/memory structure.",
                "evidence": sorted(raw_refs, key=_ref_key)[:3],
            }
        ]
    return []


def _proof_state(findings: list[dict[str, Any]], safety_warnings: list[dict[str, Any]]) -> str:
    """Structural completeness only: never a statement that value has been proven."""
    met = {f["id"] for f in findings if f["status"] == "met"}
    if not safety_warnings and {"CBT-001", "SAFE-001", "ECON-001", "TDD-001"} <= met:
        return "structurally-complete"
    if met & {"EDD-001", "CDD-001", "CBT-001"}:
        return "directional"
    return "unproven"


def _cost_plus_state(production: list[FileIndex]) -> str:
    # Same reading as ECON-002: lifecycle terms such as "recurring" are usually values.
    fields = set().union(
        *(index.tokens.get(kind, {}) for index in production for kind in (FIELD, VALUE))
    )
    required = {"recurring", "marginal_cost", "automation_rate", "time_to_value", "cohort"}
    if not required <= fields:
        return "unknown"
    risk = {"per_customer_hours", "manual_report"} & fields
    return "risk" if risk else "scalable"


def _implementation_options(
    findings: list[dict[str, Any]], safety_warnings: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    gaps = [f["id"] for f in findings if f["status"] != "met"]
    gaps.extend(warning["id"] for warning in safety_warnings)
    if not gaps:
        return []
    if safety_warnings and not any(f["status"] != "met" for f in findings):
        return [
            {
                "level": "minimum",
                "title": "Minimum privacy structure",
                "addresses": gaps,
                "changes": ["Exclude raw payload fields from ROI exports and document retention."],
            },
            {
                "level": "recommended",
                "title": "Privacy-safe persistence",
                "addresses": gaps,
                "changes": [
                    "Persist hashes and approved aggregates; migrate and expire raw evidence."
                ],
            },
            {
                "level": "advanced",
                "title": "Automated privacy governance",
                "addresses": gaps,
                "changes": [
                    "Enforce field allowlists, retention controls, and privacy contract tests."
                ],
            },
        ]
    return [
        {
            "level": "minimum",
            "title": "Minimum evidence structure",
            "addresses": gaps,
            "changes": ["Add versioned aggregate evidence fields and validation tests."],
        },
        {
            "level": "recommended",
            "title": "Pilot-ready structure",
            "addresses": gaps,
            "changes": [
                "Add a bounded usage ledger, independent baseline, safety gates, and effort ledger."
            ],
        },
        {
            "level": "advanced",
            "title": "Automated portfolio structure",
            "addresses": gaps,
            "changes": [
                "Automate sanitized evidence receipts, cohort economics, and portfolio exports."
            ],
        },
    ]


def render_inspection_markdown(report: dict[str, Any]) -> str:
    grade = report["grade"]
    lines = [
        f"# ROI Evidence Readiness — {report['repository']['name']}",
        "",
        f"**{grade['rating'].upper()} — {grade['score']}/100**",
        f"Proof state: **{report['proof_state']}**  ",
        f"Cost-plus state: **{report['cost_plus_state']}**",
        "",
        report["disclaimer"],
        "",
        "## Category scores",
        "",
    ]
    for category in report["categories"]:
        lines.append(f"- {category['id']}: {category['score']}/{category['max_score']}")
    lines += ["", "## Evidence gaps", ""]
    gaps = [f for f in report["findings"] if f["status"] != "met"]
    if gaps:
        lines.extend(f"- **{f['id']} ({f['status']}):** {f['missing_capability']}" for f in gaps)
    else:
        lines.append("- None in the structural rubric.")
    if report["safety_warnings"]:
        lines += ["", "## Safety warnings", ""]
        lines.extend(f"- **{w['id']}:** {w['message']}" for w in report["safety_warnings"])
    lines += ["", "## Implementation options", ""]
    for option in report["implementation_options"]:
        lines.append(f"- **{option['title']}:** {option['changes'][0]}")
    return "\n".join(lines) + "\n"
