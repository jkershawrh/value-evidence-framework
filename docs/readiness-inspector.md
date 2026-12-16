# ROI evidence readiness inspector

`vef inspect <repo>` statically examines Git-tracked Python and JSON structures. It does not run
target code, read ignored or untracked files, inspect environment variables, contact deployments,
or collect evidence. Reports contain structural references rather than source or telemetry values.

The 100-point rubric is BDD 10, EDD 20, CDD 10, CBT 20, attribution/safety 10, economics and
cost-plus 20, and TDD/reproducibility 10. Green is 80–100, amber 50–79, and red 0–49. Missing
counterfactual or validated safety structures cap the score at 49; missing realization-cost
structure caps it at 69; sensitive payload fields in evidence stores cap it at 49.

## What counts as structure

A rubric term counts only where the code uses it as structure, never where it is merely
mentioned:

- **Fields:** Python dict keys, subscripts (`record["outcome_id"]`), `.get()`/`.pop()` keys,
  keyword arguments, typed class fields (dataclasses, TypedDicts, models), attributes and
  function parameters; JSON object keys.
- **Values:** for the two rules whose terms are values (`unknown` in EDD-001, `recurring` in
  ECON-002), string dict values, comparisons and JSON string values also count.
- **Contracts and tests:** CDD-001 also accepts calls and imports (a module's own name counts,
  so `value_evidence.py` is a `value_evidence` contract). TDD-001 terms must appear in test
  function names.
- **Contract conformance:** CDD-001 is downgraded to partial, with `contract_conflicts` listing
  why, when production code, contract schemas or configuration declare a `vef.claim.*` version
  that VEF does not publish, or when a tracked claim document fails the published contract.
  Tests and prose are not checked, so negative examples and migration notes are safe.

Bare variable names, lists of field-name strings, comments, docstrings and file names do not
count. Each rule must be satisfied by one production file, so its terms form a single contract.
Rules that need tests are met only when a test imports that file (or loads it by file name) and,
together with it, covers every term, or when a test exercises every field itself. A file of
rubric vocabulary therefore scores zero.

The privacy check (DATA-001) is deliberately broader: in evidence, report, export, scorecard and
persistence paths it also reads named lists or tuples of field names, because those declare record
layouts. Sets and membership tests are how code checks for sensitive names, so they never warn.

Readiness, proof state, and cost-plus state are separate. A green-ready repository can have
unproven ROI. The highest proof state, `structurally-complete`, means only that counterfactual,
safety, AI-usage and test structures exist with no privacy warning; it is never proof of value.
Missing inputs remain unknown and are never interpreted as zero.

The inspector does not decide whether the product has an economically meaningful outcome, whether
the proposed telemetry represents that outcome, or whether a control group is semantically valid.
Those questions require the project-owner intake and review described in
[project-intake.md](project-intake.md). Use the inspector and intake together: the intake defines
what should be true; inspection determines whether the repository contains structures capable of
testing it.

## Required handoff from a project owner

Before interpreting a report, obtain:

- a completed `vef.project-intake.v1alpha1` document;
- the primary outcome and falsification condition;
- the proposed counterfactual and matching variables;
- evidence, finance, privacy, product-semantic, and customer-validation owners; and
- explicit unknowns with an owner and resolution plan.

Do not accept self-declared maturity, filenames, comments, benchmark scores, or a favorable
financial estimate as substitutes for the structures and tests in the rubric.

## Optional policy

`.vef/inspect.yaml` may list repository-relative `exporters`, `evidence_schemas`, `test_commands`,
and `ignore_paths`. These mappings document integration points and narrow inspection, but cannot
award points. The initial CI mode is report-only.

```yaml
exporters:
  - src/product/value_export.py
evidence_schemas:
  - contracts/value-evidence.json
test_commands:
  - pytest tests/test_value_export.py
ignore_paths:
  - vendor
```

The JSON output implements `vef.readiness.v1alpha2`. Scoring or compatibility changes require a
new schema version or an explicitly documented rubric calibration revision, recorded under
[ADR 0002](decisions/0002-calibration.md) with the rest of VEF's calibrated numbers. The CDD-001
contract-conformance check above is one such revision, documented in the 0.2.1 changelog.

v1alpha2 recalibrated matching (structure, single-contract rules and linked tests above) and
renamed the proof state `decision-grade` to `structurally-complete`. Under v1alpha1, a file listing
the rubric's field names as bare variables scored 100. `vef.readiness.v1alpha1` reports remain
readable against [the v1alpha1 schema](../schemas/readiness-report.v1alpha1.json), but their scores
are not comparable with v1alpha2.
