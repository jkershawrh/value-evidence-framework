# VEF claim contract

The canonical portable claim contract is
[`schemas/claim.v1alpha2.json`](../schemas/claim.v1alpha2.json), identified as
`vef.claim.v1alpha2`.

## Ownership

- Product repositories own raw measurements, extraction, privacy, provenance,
  and semantic correctness.
- Delivery systems such as Launchpad own their sanitized input contract and
  the adapter that maps it into this claim contract.
- VEF owns the canonical claim language, validation rules, counterfactual and
  attribution policy, confidence policy, calculations, and scorecard views.
- Presentation and sales systems may consume accepted claims. They do not
  create measurements, upgrade confidence, or mark a claim eligible.

The contract is file based and read only. Conformance does not grant deployment,
certification, promotion, financial approval, or remediation authority.

## Eligibility boundary

Hypothesis and directional claims may retain legacy string source references so
existing discovery work remains inspectable. A claim with
`evidence.value_eligible: true` fails closed unless it:

- declares `schema_version: vef.claim.v1alpha2`;
- uses an observed historical or stronger counterfactual;
- has customer-validated financial inputs;
- is reproducible and accepted at medium or high confidence;
- uses structured evidence sources, at least one of them accepted at medium or high
  confidence; and
- states a numeric realization cost.

`realization_cost: null` records a cost that is not yet known. It is allowed only on
claims that are not value-eligible, and it fails closed: no net value, never green.

## What the calculator enforces

Schema conformance is not enough to be counted. `vef score` applies the boundary itself:

- **Counted:** `value_eligible: true` and `validation_state: accepted`. Only counted claims
  are totalled, and only they can be green.
- **Directional:** every other state. The claim is scored and shown, but its value is
  reported separately and never added to the totals.
- **Excluded:** `expired` or `rejected`. Always red, and left out of every total.

A claim cannot be more confident than its counterfactual or its sources. Below an observed
historical baseline, applied confidence is `unverified`, so the claim adds no
confidence-adjusted value. Each structured source lends its own
confidence once accepted, at most `low` while it is a candidate or reviewed, and nothing
when rejected or expired; the claim's applied confidence is the lower of its stated
confidence and the best its sources lend. Scorecards show both.

Across a portfolio:

- Claim IDs must be unique.
- Outcome IDs are compared after normalization (case, spacing, `-` and `_` ignored), and the
  product shares for one outcome cannot exceed 100% **at any moment**. Expired and rejected
  claims are left out of this check, so a superseded claim does not block its replacement.
- A claim states the window it measured as `measurement.period_start` (inclusive) and
  `measurement.period_end` (exclusive): an ISO 8601 date, meaning midnight UTC, or a date-time
  with a timezone. Claims for one outcome over back-to-back windows do not add up; claims over
  overlapping windows do. A claim **without** a window could cover any time, so it overlaps
  every other claim for its outcome. When `financial_model.period_days` is also set, the window
  must agree with it within one hour.
- Keep outcome IDs stable across runs and put the period in the window, not the ID. An outcome
  ID that embeds its period (`incident-reduction:2026-11`) hides overlapping claims from this
  check.
- Claims in different currencies or claim periods are never added together. When counted
  claims are mixed, the headline totals are `null` and `totals_by_group` totals each currency
  and period separately.

An `industry_benchmark` source additionally records its URL, table or section,
geography, effective date, retrieval timestamp, unit, transformation,
confidence, and validation state. This prevents a benchmark assumption from
silently becoming sales copy.

## Value lines and route ledgers

`vef validate` also checks two optional parts of a claim:

- **Value dimensions.** `financial_model.value_dimensions` must conform to
  [`schemas/value-dimensions.v1alpha1.json`](../schemas/value-dimensions.v1alpha1.json), which
  selects each line's required inputs by its `dimension` type. Fields beginning with `_` are
  allowed as notes. Booleans and non-finite numbers are never numeric inputs, and `gross_value`
  must equal the sum of the benefit lines within one cent. See
  [the methodology](methodology.md#value-dimensions).
- **Route ledgers.** `measurement.baseline_route_ledger` and `measurement.product_route_ledger`
  record AI eligibility and actual calls for each arm. `cascade_route_ledger` is accepted as a
  legacy name for the product ledger; supplying both is an error. Score output reports
  `ai_usage.product_*` fields, with `cascade_*` kept as deprecated aliases.

The numbers the calculator applies (confidence factors, rating rules, defaults) and their basis
are recorded in [ADR 0002](decisions/0002-calibration.md).

## Evaluation-card sources

An `evaluation_card` source references a governed-agent-fabric evaluation
card (`fabric.evaluation-card/v1`, pinned at
[`schemas/fabric.evaluation-card-v1.json`](../schemas/fabric.evaluation-card-v1.json)).
The card must validate against the pinned schema and carry a `card_sha256`
that matches its body. `vef evalcard <card> --uri <uri>` validates the card
and derives the structured source block, including `content_sha256`,
`locator`, and a transformation summary with the best pass-all-k rate.

VEF derives the source confidence from the card and never upgrades it:

- a RED or failed verdict derives `rejected` / `unverified`;
- LIVE evidence with claimable pass-all-k reliability for every system
  derives `candidate` at `medium` at most;
- anything else (rehearsal replay, unclaimable reliability, mixed labels)
  derives `candidate` at `low`.

Cards are machine-derived qualification evidence. They cannot make a claim
`accepted`, cannot supply the `high` confidence tier, and are not current
deployment evidence. Until a reviewer accepts a card source, it lends a claim at
most `low` confidence.

## Adapter conformance

An adapter proves conformance by validating its emitted `claim` object against
the immutable schema revision it declares. The adapter still owns sanitization,
population reconciliation, and evidence collection. VEF validation establishes
contract shape and calculation eligibility; it does not prove source truth or
causation.
