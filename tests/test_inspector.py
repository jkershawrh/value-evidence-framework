import json
import subprocess
from pathlib import Path

import jsonschema

from value_evidence.inspector import (
    _implementation_options,
    inspect_repository,
    load_policy,
    render_inspection_markdown,
)


def repo(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "product"
    root.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.name=VEF",
            "-c",
            "user.email=vef@example.invalid",
            "commit",
            "-qm",
            "fixture",
        ],
        check=True,
    )
    return root


def test_empty_repository_is_red_and_unproven(tmp_path):
    result = inspect_repository(repo(tmp_path, {"README.md": "baseline tokens safety"}))
    assert result["grade"]["score"] == 0
    assert result["grade"]["rating"] == "red"
    assert result["proof_state"] == "unproven"


def test_comments_and_filenames_do_not_award_points(tmp_path):
    root = repo(
        tmp_path,
        {
            "baseline_counterfactual.py": "# baseline workload_digest total_signals\n# dangerous_miss product_share financial\n"
        },
    )
    result = inspect_repository(root)
    assert result["grade"]["raw_score"] == 0


EXPORTER = """
from dataclasses import dataclass


@dataclass
class RouteLedger:
    total_signals: int
    actual_ai_calls: int
    input_tokens: int
    inference_cost_usd: float


def validate(record):
    return record["schema_version"] == "vef.claim.v1alpha2"


def export_claim(ledger, baseline, period, observed_at, source):
    record = {
        "schema_version": "vef.claim.v1alpha2",
        "outcome_id": "synthetic",
        "period": period,
        "timestamp": observed_at,
        "source": source,
        "status": "unknown",
        "total_signals": ledger.total_signals,
        "baseline": {"workload_digest": baseline["workload_digest"]},
        "counterfactual": {"method": "matched_control", "competing_factors": []},
        "product_share": 1.0,
        "dangerous_misses": 0,
        "value_eligible": False,
        "false_negative": 0,
        "dropped": 0,
        "reproducible": True,
        "marginal_cost": 0,
        "automation_rate": 1,
        "time_to_value": 1,
        "cohort": "synthetic",
        ECONOMICS
    }
    validate(record)
    return record
"""
ECONOMICS = '"engineering_effort": [{"lifecycle": "recurring", "loaded_rate_usd": 1}],'
LINKED_TESTS = """
from product.value_evidence import export_claim


def test_negative_value_is_reported():
    assert export_claim


def test_replay_is_deterministic():
    assert export_claim
"""
STUFFED = """
outcome_id = period = total_signals = timestamp = source = unknown = None
false_negative = dropped = reproducible = schema_version = validate = value_evidence = None
baseline = workload_digest = counterfactual = competing_factors = method = None
product_share = dangerous_misses = value_eligible = actual_ai_calls = input_tokens = None
inference_cost_usd = engineering_effort = recurring = loaded_rate_usd = None
negative = replay = deterministic = marginal_cost = automation_rate = time_to_value = None
FIELDS = ["outcome_id", "period", "total_signals", "baseline", "workload_digest"]
"""


def exporter(economics=ECONOMICS):
    return EXPORTER.replace("ECONOMICS", economics)


def statuses(result):
    return {finding["id"]: finding["status"] for finding in result["findings"]}


def test_pilot_ready_structure_is_green(tmp_path):
    result = inspect_repository(
        repo(
            tmp_path,
            {"product/value_evidence.py": exporter(), "tests/test_value_evidence.py": LINKED_TESTS},
        )
    )
    assert result["grade"]["score"] == 100
    assert result["grade"]["rating"] == "green"
    assert result["proof_state"] == "structurally-complete"
    assert result["cost_plus_state"] == "scalable"


def test_keyword_stuffing_earns_nothing(tmp_path):
    result = inspect_repository(
        repo(tmp_path, {"keywords.py": STUFFED, "tests/test_keywords.py": STUFFED})
    )
    assert result["grade"]["raw_score"] == 0
    assert result["proof_state"] == "unproven"
    assert result["cost_plus_state"] == "unknown"


def test_contract_without_a_linked_test_is_partial(tmp_path):
    unrelated = "def test_negative_replay_deterministic():\n    assert True\n"
    result = inspect_repository(
        repo(tmp_path, {"product/value_evidence.py": exporter(), "tests/test_other.py": unrelated})
    )
    found = statuses(result)
    assert found["BDD-001"] == "met"
    assert {found[rule] for rule in ("CDD-001", "CBT-001", "SAFE-001")} == {"partial"}
    assert result["proof_state"] != "structurally-complete"


def test_test_loading_a_script_by_file_name_is_linked(tmp_path):
    by_path = (
        "import importlib.util\n"
        "SPEC = importlib.util.spec_from_file_location('x', 'scripts/value_evidence.py')\n"
        "def test_negative_replay_deterministic():\n    assert SPEC\n"
    )
    result = inspect_repository(
        repo(tmp_path, {"scripts/value_evidence.py": exporter(), "tests/test_export.py": by_path})
    )
    assert {statuses(result)[rule] for rule in ("CDD-001", "CBT-001", "SAFE-001")} == {"met"}


def test_rule_terms_must_share_one_contract(tmp_path):
    split = {
        "a.py": "def f(r):\n    return r['outcome_id']\n",
        "b.py": "def g(r):\n    return r['period'], r['total_signals']\n",
    }
    assert statuses(inspect_repository(repo(tmp_path, split)))["BDD-001"] == "partial"


def test_unknown_is_not_zero_and_realization_cost_caps_grade(tmp_path):
    result = inspect_repository(
        repo(
            tmp_path,
            {
                "product/value_evidence.py": exporter(economics=""),
                "tests/test_value_evidence.py": LINKED_TESTS,
            },
        )
    )
    assert statuses(result)["ECON-002"] != "met"
    assert result["cost_plus_state"] == "unknown"
    assert result["grade"]["score"] <= 69


def test_sensitive_report_field_warns_without_copying_value(tmp_path):
    secret = "do-not-copy-this-customer-value"
    result = inspect_repository(
        repo(tmp_path, {"evidence/export.py": f"FIELDS = ['signal_content']\nVALUE = '{secret}'\n"})
    )
    serialized = json.dumps(result)
    assert result["safety_warnings"][0]["severity"] == "critical"
    assert secret not in serialized
    assert result["grade"]["score"] <= 49


def test_in_memory_collector_content_is_not_misclassified_as_persistence(tmp_path):
    root = repo(
        tmp_path, {"collectors/jira.py": "FIELDS = ['signal_type', 'content', 'archive']\n"}
    )
    assert inspect_repository(root)["safety_warnings"] == []


def test_raw_synthetic_test_record_does_not_create_production_warning(tmp_path):
    root = repo(
        tmp_path,
        {"tests/test_memory.py": "FIELDS = ['memory_id', 'signal_type', 'content', 'archive']\n"},
    )
    assert inspect_repository(root)["safety_warnings"] == []


def test_cascade_shaped_fixture_flags_persisted_content_and_economic_gaps(tmp_path):
    fixture = Path(__file__).parent / "fixtures/cascade-readiness/evidence.py"
    tests = "def test_contract():\n    baseline = workload_digest = total_signals = validate = value_evidence = True\n"
    root = repo(
        tmp_path, {"cascade/evidence.py": fixture.read_text(), "tests/test_contract.py": tests}
    )
    result = inspect_repository(root)
    assert result["safety_warnings"][0]["id"] == "DATA-001"
    assert next(f for f in result["findings"] if f["id"] == "ECON-001")["status"] == "met"
    assert result["cost_plus_state"] == "unknown"
    assert result["proof_state"] != "structurally-complete"
    assert "DATA-001" in result["implementation_options"][1]["addresses"]


def test_sensitive_fields_produce_one_warning(tmp_path):
    fields = "RECORD = ['signal_content', 'raw_payload', 'customer_payload']\n"
    warnings = inspect_repository(repo(tmp_path, {"evidence/export.py": fields}))["safety_warnings"]
    assert len(warnings) == 1
    assert len(warnings[0]["evidence"]) == 1


def test_code_that_checks_for_sensitive_names_does_not_warn(tmp_path):
    checker = (
        "SENSITIVE = {'signal_content', 'raw_payload'}\n\ndef f(k):\n    return k in SENSITIVE\n"
    )
    assert (
        inspect_repository(repo(tmp_path, {"evidence/checks.py": checker}))["safety_warnings"] == []
    )


def test_framework_does_not_flag_its_own_inspector():
    root = Path(__file__).parents[1]
    assert inspect_repository(root)["safety_warnings"] == []


def test_repository_without_commits_is_reported(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    try:
        inspect_repository(root)
        assert False, "expected ValueError"
    except ValueError as exc:
        assert "no commits" in str(exc)


def test_privacy_only_gap_gets_privacy_specific_options():
    findings = [{"status": "met"}]
    warnings = [{"id": "DATA-001"}]
    options = _implementation_options(findings, warnings)
    assert options[1]["title"] == "Privacy-safe persistence"


def test_ignored_and_untracked_files_are_not_inspected(tmp_path):
    root = repo(tmp_path, {"README.md": "safe"})
    (root / "untracked.py").write_text("signal_content = 'private'")
    result = inspect_repository(root)
    assert result["safety_warnings"] == []


def test_policy_is_non_scoring_and_markdown_has_disclaimer(tmp_path):
    policy = tmp_path / "inspect.yaml"
    policy.write_text("exporters:\n  - src/export.py\nignore_paths:\n  - vendor\n")
    assert load_policy(str(policy))["exporters"] == ["src/export.py"]
    result = inspect_repository(
        repo(tmp_path / "r", {"src/export.py": "FIELDS=[]"}), policy=load_policy(str(policy))
    )
    assert "not proof of realized value" in render_inspection_markdown(result)


def test_report_matches_public_schema(tmp_path):
    result = inspect_repository(repo(tmp_path, {"model.py": "FIELDS=[]"}))
    schema = json.loads(
        (Path(__file__).parents[1] / "schemas/readiness-report.v1alpha2.json").read_text()
    )
    jsonschema.validate(result, schema)


def test_agent_skill_preserves_authoritative_grade_and_is_read_only():
    skill = (Path(__file__).parents[1] / "skills/roi-evidence-readiness/SKILL.md").read_text()
    assert "Preserve the CLI's score" in skill
    assert "Work read-only" in skill
    assert "must not implement changes" in skill


def cdd(result):
    return next(f for f in result["findings"] if f["id"] == "CDD-001")


def test_unpublished_claim_version_downgrades_the_contract(tmp_path):
    """Court C9: an exporter declaring vef.claim.v1alpha1 earned CDD-001 in full."""
    stale = exporter().replace('"vef.claim.v1alpha2"', '"vef.claim.v1alpha1"')
    result = inspect_repository(
        repo(tmp_path, {"product/value_evidence.py": stale, "tests/test_value.py": LINKED_TESTS})
    )
    finding = cdd(result)
    assert finding["status"] == "partial"
    assert finding["points_awarded"] == 0
    assert "vef.claim.v1alpha1" in finding["contract_conflicts"][0]["issue"]
    assert "does not publish" in finding["missing_capability"]


def test_tracked_claim_that_fails_the_contract_downgrades_the_contract(tmp_path):
    broken = json.dumps({"claims": [{"schema_version": "vef.claim.v1alpha2", "id": "x"}]})
    result = inspect_repository(
        repo(
            tmp_path,
            {
                "product/value_evidence.py": exporter(),
                "tests/test_value.py": LINKED_TESTS,
                "examples/claim.json": broken,
            },
        )
    )
    finding = cdd(result)
    assert finding["status"] == "partial"
    assert (
        "claim x that fails the vef.claim.v1alpha2 contract"
        in finding["contract_conflicts"][0]["issue"]
    )


def test_conforming_exporter_keeps_the_contract_and_tests_are_not_checked(tmp_path):
    negative = LINKED_TESTS + '\nOLD = "vef.claim.v1alpha1"\n'
    result = inspect_repository(
        repo(tmp_path, {"product/value_evidence.py": exporter(), "tests/test_value.py": negative})
    )
    finding = cdd(result)
    assert finding["status"] == "met"
    assert "contract_conflicts" not in finding
