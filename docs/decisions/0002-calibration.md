# ADR 0002: Calibration of VEF's numbers

Status: **proposed** (draft for the maintainer to review; not yet accepted)

## Context

VEF turns evidence into money and ratings through a small set of fixed numbers: confidence
factors, rating rules, evidence caps, benchmark defaults and the readiness inspector's points.
These numbers decide what a claim is worth and whether it can be green. They have been in the
code since the first release (`f87feb8`, 2026-08-31) without a record of where they came from,
who may change them or how a change reaches users.

The product court reviewing VEF (2026-12) gave VEF as a standard for other teams a RED verdict.
A main reason was that its numbers are VEF's own judgement presented as method. A producer or
reviewer cannot tell which numbers are measured, which are cited, and which are assumed.

This record lists every calibrated number, says what kind of basis each one has today, and sets
the rule for changing them. It does not change any number.

## Kinds of basis

Every number below is one of:

- **Policy:** a deliberate rule about evidence that VEF chooses, not a measurement. It is
  justified by argument, not data, and is stated as such.
- **Cited:** taken from a named external benchmark. The citation is recorded in the code; it
  has **not yet been checked** against the source for this record (see open question 3).
- **Assumption:** a VEF estimate with no external source. It must be labelled as an assumption
  wherever it is shown.
- **Unrecorded:** in use with no stated basis. Each must become one of the three above or be
  removed.

## 1. Confidence factors (`model.py`, `CONFIDENCE_FACTORS`)

Attributable value is multiplied by a factor for the claim's applied confidence.

| Confidence | Factor | Basis |
| --- | --- | --- |
| unverified | 0 | Policy: unverified evidence earns no value. |
| low | 0.25 | **Unrecorded** |
| medium | 0.60 | **Unrecorded** |
| high | 0.85 | **Unrecorded** |

These factors move money more than any other number in VEF, and none of the three non-zero
values has a basis. Proposed reading, to be confirmed or replaced (open question 1):
they are a **policy haircut**, not probabilities. They mean "how much of a stated value VEF is
willing to report at this level of evidence". In particular, `high` stays below 1 so that no
single claim is reported at face value. They are not estimates that the value is real with
probability 0.25, 0.60 or 0.85, and documents must not describe them that way.

## 2. Evidence caps on confidence (`model.py`, `applied_confidence`)

Applied confidence is the lowest of the stated confidence and these caps. All are **policy**.

| Rule | Effect | Rationale |
| --- | --- | --- |
| Counterfactual weaker than `historical_baseline` (assertion, expert estimate, modeled baseline) | capped at unverified (factor 0) | No observed comparison means no measured effect. |
| Source `accepted` | lends its own confidence | A reviewed and accepted source is the strongest VEF evidence. |
| Source `candidate` or `reviewed` | lends at most low | Not yet accepted; may guide, cannot carry money. |
| Source `rejected` or `expired` | lends unverified | Withdrawn evidence counts for nothing. |
| Value line confidence | the lower of the claim's and the line's | A claim cannot be surer than its weakest value line. |

The ordering of counterfactual methods (`METHOD_STRENGTH`: assertion < expert estimate <
modeled baseline < historical baseline < interrupted time series < difference-in-differences <
matched control < randomized or phased) is **policy**, following the usual evidence hierarchy
for causal inference. The cut at `historical_baseline` is the line between observed and
non-observed comparisons.

## 3. Rating rules (`model.py`, `_rating`)

All **policy**.

- **Green** needs: no gaps at all, a counterfactual of `matched_control` or stronger, high
  applied confidence, and an accepted, value-eligible claim.
- **Amber** allows at most **2 gaps**, with confidence above unverified, for a claim that is not
  excluded. The limit of 2 is **unrecorded**: it has no stated rationale (open question 2).
- **Red** is everything else, and always applies to expired or rejected claims.

The gaps counted are: claim not accepted and value-eligible; realization cost unknown, zero or
not fully loaded; counterfactual not observed; confidence below medium; financial assumptions not
customer-validated; not reproducible; no competing explanations recorded; value lines resting on
estimates, benchmarks or defaults; value lines below medium confidence.

## 4. Tolerances (`model.py`)

| Number | Value | Basis |
| --- | --- | --- |
| `GROSS_TOLERANCE` | $0.01 | Policy: value lines are rounded to cents, so a stated gross value may differ from their sum by one cent of rounding. |
| `COST_TOLERANCE` | $0.01 | Policy: same rounding allowance when checking realization cost covers engineering effort. |

## 5. Benchmark defaults (`dimensions.py`, `DIMENSION_DEFAULTS`)

Defaults fill value-line inputs a producer did not supply. Any default changes the line's
evidence basis to `industry_benchmark` and keeps the claim out of green, so defaults can only
ever produce directional value. They are still shown to buyers in scorecards, so their basis
matters.

| Dimension | Input | Value | Basis as recorded |
| --- | --- | --- | --- |
| Infrastructure | `cost_per_kwh` | $0.10 | Cited: US EIA commercial average 2025 |
| Infrastructure | `pue_factor` | 1.2 | Cited: Uptime Institute global average 2024 |
| Infrastructure | `amortization_years` | 3 | Assumption: "typical server refresh cycle" |
| Human operations | `avg_triage_minutes_per_signal` | 3.0 | Cited: PagerDuty State of Digital Operations 2024 |
| Human operations | `avg_investigation_minutes_per_signal` | 15.0 | Cited: "Gartner IT operations benchmark" (no report named) |
| Human operations | `loaded_hourly_rate_usd` | $85 | Cited: "blended SRE/platform-eng rate, Gartner 2024" (no report named) |
| Human operations | `human_touch_rate` | 0.30 | Cited, derived: PagerDuty 2024 "~70% of alerts are noise/auto-resolved" |
| Incident response | `baseline_mttr_minutes` | 60 | Cited: DORA State of DevOps median MTTR (no year) |
| Knowledge (OKV) | `loaded_hourly_rate_usd` | $85 | Same as human operations |
| Knowledge (OKV) | `avg_decision_time_saved_minutes` | 15 | Cited: McKinsey knowledge worker productivity (no report named) |
| Knowledge (OKV) | `onboarding_weeks_baseline` | 12 | Cited: SHRM 2024 |
| Knowledge (OKV) | `onboarding_weeks_reduction_fraction` | 0.25 | Assumption |
| Knowledge (OKV) | `new_hire_loaded_cost_per_week_usd` | $3,400 | Assumption: $85 × 40 hours |
| Knowledge (OKV) | `knowledge_loss_per_departure_usd` | $50,000 | Cited: Deloitte human capital (no report named) |
| Knowledge (OKV) | `annual_departure_rate` | 0.13 | Cited: Bureau of Labor Statistics 2024 |
| Knowledge (OKV) | `knowledge_retention_factor` | 0.50 | Assumption |
| Human cost (HCO) | `reskilling_cost_per_fte_usd` | $24,800 | Cited: SHRM 2024 |
| Human cost (HCO) | `transition_months` | 6 | Cited: McKinsey workforce transition report (no report named) |
| Human cost (HCO) | `productivity_loss_during_transition` | 0.20 | Cited: Gallup workplace disruption research (no report named) |
| Human cost (HCO) | `attrition_risk` | 0.15 | Cited: SHRM 2024 |
| Human cost (HCO) | `replacement_cost_factor` | 0.50 | Cited: SHRM 2024 |
| Human cost (HCO) | `amortization_days` | 365 | Policy: annualized to match a budget cycle |

Several citations name a publisher but no report, year or figure that a reader could find.
Until each is checked, every "Cited" row should be read as "cited, unchecked".

The HCO defaults are costs, so a default that is too low overstates net value. They deserve the
same scrutiny as benefit defaults.

## 6. Readiness inspector (`inspector.py`)

The inspector grades a repository's readiness to produce evidence, not value. All numbers are
**policy** for a heuristic, and its output says so.

| Number | Value |
| --- | --- |
| Rule points | 10 per rule, 10 rules |
| Category maximums | BDD 10, EDD 20, CDD 10, CBT 20, Safety 10, Economics 20, TDD 10 |
| Green / amber | score ≥ 80 / score ≥ 50 |
| Cap: no counterfactual structure | 49 |
| Cap: no validated safety structure | 49 |
| Cap: sensitive payload fields | 49 |
| Cap: no realization-cost structure | 69 |

The caps are set one point below a rating boundary on purpose: each missing capability holds a
repository below amber (49) or below green (69 < 80).

## Decision

1. Every number listed here keeps its current value until reviewed. This record does not
   recalibrate anything.
2. Each **unrecorded** number gets a stated basis or is changed by a later decision record.
3. Every number is labelled with its kind of basis in the methodology docs, and scorecards keep
   naming every default they apply.
4. **Changing a calibrated number** requires:
   - a decision record (a new ADR, or an amendment to this one) stating the old value, the new
     value and the basis;
   - a `CHANGELOG.md` entry;
   - a version bump: minor while VEF is 0.x, since any change moves reported money or ratings;
   - a test that pins the new value, so that it cannot change by accident.
5. The maintainer of this repository approves calibration changes. A `CODEOWNERS` entry for
   `src/value_evidence/model.py`, `src/value_evidence/dimensions.py` and `schemas/` should
   enforce this.

## Consequences

- Producers and reviewers can see which parts of a VEF number are evidence and which are VEF
  policy.
- The confidence factors are presented as a reporting haircut, which is defensible as policy,
  instead of as probabilities, which would need data VEF does not have.
- Recalibration becomes deliberate and visible: a release note shows when the same evidence
  would be reported differently.
- Until the open questions are closed, VEF should not be offered as a standard for other teams
  without stating that its factors and the amber limit are unvalidated policy.

## Open questions for the maintainer

1. **Confidence factors.** Accept them as a policy haircut as described in section 1, or
   replace them? If kept, give each value a one-sentence reason (for example, why medium is
   0.60 rather than 0.50).
2. **Amber limit.** Why at most 2 gaps? Should some gaps (unknown cost, unobserved
   counterfactual) force red on their own, regardless of the count?
3. **Benchmark citations.** Who will check each cited default against its source and record
   the report, year and figure? Defaults that cannot be traced should be relabelled as
   assumptions.
4. **Ownership.** Is the repository owner the sole approver of calibration changes, or should
   an external reviewer sign off before VEF is offered beyond internal use?
