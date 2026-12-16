# Changelog

## 0.5.0 — 2026-12-16

### Changed

- **Outcome attribution is checked over time.** Claims may state their measured window as
  `measurement.period_start` and `measurement.period_end` (end exclusive). The product shares
  for one outcome may not exceed 100% at any moment, so one outcome claimed over back-to-back
  periods is now allowed, and the same outcome claimed over overlapping periods is rejected.
  Claims without a window are compared with every other claim for their outcome, exactly as
  before, so no existing portfolio changes result.
- The window must be an ISO 8601 date or a timezone-aware date-time, `period_end` must follow
  `period_start`, and the window must agree with `financial_model.period_days` within one hour.
- `scripts/soak-to-claim.py` emits a stable `outcome_id` (`cascade-soak`) and the soak's
  window, instead of an outcome ID that embedded the period.

### Migration

- Producers that put the period in the outcome ID (for example
  `inference-cost:<workload>:<period>`) should move to a stable ID plus a window, so VEF can
  catch overlapping claims.

### Documentation

- Bring the README, methodology, claim contract, integration and inspector docs in line with
  0.2.1–0.4.0: the README uses the `vef` command throughout and links the decision records and
  data policy; the claim contract describes value-line and route-ledger validation; the
  methodology describes the confidence factors and defaults as ADR 0002 records them; the
  value-dimensions schema no longer attributes defaults to sources that could not be confirmed.

## 0.4.0 — 2026-12-16

### Changed

- **Two benchmark defaults corrected to their sources** ([ADR 0002](docs/decisions/0002-calibration.md),
  amended). `cost_per_kwh` is now 0.134 (EIA 2025 commercial average, 13.4¢/kWh; was 0.10) and
  `pue_factor` is now 1.56 (Uptime Institute 2024 global average; was 1.2). The power part of
  on-prem infrastructure value computed from these defaults rises by about 74% (1.34 × 1.30);
  hardware amortization is unchanged. Lines using defaults are never green, so only directional
  values change.
  **Migration:** a claim whose infrastructure line relies on these defaults and states
  `gross_value` must recompute it, or `vef validate` reports a gross-value mismatch. Supplying
  `cost_per_kwh` and `pue_factor` explicitly keeps a claim independent of future default changes.
- **Seven defaults relabelled as VEF assumptions** after their citations were checked: triage
  time, human touch rate, onboarding weeks, departure rate, reskilling cost, attrition risk and
  replacement cost. Each label says what the check found. Values are unchanged.

## 0.3.0 — 2026-12-15

### Changed

- **An unknown realization cost forces red.** A claim with `realization_cost: null` was one gap
  among many and could rate amber; it is now red whatever else it shows
  ([ADR 0002](docs/decisions/0002-calibration.md)). Claims that rated amber with an unknown cost
  now rate red.
- **Untraceable benchmark defaults are labelled as assumptions.** Eight defaults whose citation
  names no report or year (for example the 15-minute investigation time and the $85 hourly rate)
  now record their source as "VEF assumption (unverified citation: …)". Values are unchanged.

### Added

- [ADR 0002: Calibration of VEF's numbers](docs/decisions/0002-calibration.md), accepted: the
  basis for every confidence factor, cap, rating rule and default, and the process for
  changing them.
- `.github/CODEOWNERS` for the calculator, schemas and decision records.

## 0.2.1 — 2026-12-15

### Changed

- **Value dimensions are validated against their published schema.** `vef validate` now checks
  `financial_model.value_dimensions` against `schemas/value-dimensions.v1alpha1.json`. The schema
  selects each line's inputs by `dimension`, allows `_`-prefixed notes, and requires the same
  inputs as the kernel (for example one impact pair for downstream impact). Claims with
  malformed value lines that previously passed are now rejected.
- **Booleans are not numbers.** Value-line inputs reject `true`/`false` and non-finite numbers.
- **The readiness inspector checks contract conformance.** CDD-001 is partial when production
  code declares an unpublished `vef.claim.*` version or a tracked claim fails the contract; the
  finding lists `contract_conflicts`.

### Added

- `measurement.product_route_ledger`, a product-neutral name for the product arm's route
  ledger (`cascade_route_ledger` is still accepted), and `ai_usage.product_ai_calls` /
  `product_eligible_signals` in score output (the `cascade_*` fields remain as aliases).

### Fixed

- The scorecard no longer labels every product's AI calls "Cascade", and no longer crashes
  when a claim has a baseline route ledger but no product ledger.

## 0.2.0 — 2026-12-15

This release makes `vef` enforce the honesty rules it documents. A product-court review of
0.1.0 found that validated claims could reach green, or show full dollar value, on self-declared
fields, silent benchmark defaults, a missing cost or a weak counterfactual. 0.2.0 closes those
paths. Expect existing claims to score lower: that is the intended effect.

### Breaking changes

- **The claim contract is enforced.** `vef validate` and `vef score` check claims against
  [`vef.claim.v1alpha2`](schemas/claim.v1alpha2.json); `vef score` refuses invalid claims.
  `validation_state` and `value_eligible` are required.
- **Only accepted, value-eligible claims are counted.** Portfolio totals include only claims that
  are `value_eligible: true` and `validation_state: accepted`; only those can be green. Other
  claims are directional and reported in `directional_totals`. Expired and rejected claims are
  red and excluded from every total.
- **No observed counterfactual, no confidence-adjusted value.** A claim whose counterfactual is
  weaker than a historical baseline (assertion, expert estimate, modeled baseline) has its
  confidence capped at `unverified`, so its confidence-adjusted value is 0.
- **Sources cap claim confidence.** Accepted sources lend their own confidence, candidate or
  reviewed sources at most `low`, rejected or expired sources none. An eligible claim needs at
  least one accepted source at medium or high confidence.
- **Benchmark defaults are recorded and downgrade the basis.** A value line computed with any
  default is reported as `industry_benchmark` whatever basis was stated, and lists the defaults
  in `applied_defaults`. Downstream business impact is always at most `estimated`.
- **Realization cost.** It may be `null` (unknown), which fails closed: no net value, never
  green, and not allowed on eligible claims. It must be at least the total of the claim's
  `engineering_effort` rows. A zero cost, or `realization_cost_detail.fully_loaded: false`,
  keeps a claim out of green.
- **Portfolio checks.** Outcome IDs are compared case- and separator-insensitively, so
  `Incident-Reduction` and `incident_reduction` share one 100% attribution budget. Duplicate
  claim IDs are rejected. `vef validate` reports both under `<portfolio>`.
- **Currencies and periods are never added together.** When counted claims span more than one
  currency or claim period, the headline totals are `null` (`totals.mixed: true`) and
  `totals_by_group` holds one total per currency and period.
- **Value dimensions are scaled to the claim period** (`financial_model.period_days`), gross
  value must equal the sum of the benefit dimensions, each line is discounted at the lower of
  its own and the claim's confidence, and human cost of ownership is never discounted.
- **Readiness reports are `vef.readiness.v1alpha2`.** The inspector matches structure, not
  vocabulary; scores are lower for repositories that only named the rubric's fields.
- **Examples are synthetic.** The production cascade claims were removed from the repository.

### Added

- `vef` reads a single claim document as well as a list or a `{"claims": [...]}` file.
- Score output fields: `status`, `validation_state`, `value_eligible`, `stated_confidence`,
  `applied_confidence`, `confidence_cap`, `engineering_effort_cost`, per-line
  `applied_defaults` and `stated_evidence_basis`, `totals_by_group`, `directional_totals`,
  `directional_totals_by_group` and `counts`.
- Packaged schemas, so an installed `vef` works without a source checkout.
- `tests/test_data_policy.py`, which enforces the public-repository data policy in CI.
- `scripts/soak-to-claim.py` emits contract-valid drafts that never mark themselves eligible.

## Migrating to 0.2.0

### Producers (product exporters)

1. Set `schema_version` to `vef.claim.v1alpha2`. VEF never published a `v1alpha1` claim
   schema; exporters that wrote that string were following an unpublished draft.
2. Add `evidence.validation_state`: `hypothesis` or `candidate` for anything a machine produced.
3. Set `evidence.value_eligible: false`. A producer never certifies its own claim; a reviewer
   accepts it (`validation_state: accepted`), replaces string sources with structured ones, and
   only then sets `value_eligible: true`.
4. Make `realization_cost` at least the sum of `engineering_effort` rows, or `null` when it is
   not known yet. Do not write 0 for "unknown".
5. Set `financial_model.period_days` when the claim has value dimensions with annual or daily
   rates, and make `gross_value` the sum of the benefit dimensions for that period.
6. Keep `outcome_id` stable across runs of the same outcome. Put run identity (digests, dates)
   in `measurement`, not in the outcome ID, or the double-counting check cannot see it.

Check a claim with `vef validate claim.json`.

### Consumers (scorecards, reports, CI)

1. Pin `value-evidence-framework` to the 0.2.0 commit, not an older SHA: earlier inspectors
   scored bare field-name lists at 100.
2. Read `totals` as counted value only. Read `directional_totals` for unaccepted claims and
   `totals_by_group` when `totals.mixed` is true.
3. Treat `null` in `realization_cost`, `net_value` and the totals as unknown, never as 0.
