# ADR 0002: Calibration of VEF's numbers

Status: **accepted** (2026-12-15, by the repository maintainer). Released in 0.3.0;
amended 2026-12-16 in 0.4.0 after the benchmark citations were checked (section 5).

## Context

VEF turns evidence into money and ratings through a small set of fixed numbers: confidence
factors, rating rules, evidence caps, benchmark defaults and the readiness inspector's points.
These numbers decide what a claim is worth and whether it can be green. They have been in the
code since the first release (`f87feb8`, 2026-08-31) without a record of where they came from,
who may change them or how a change reaches users.

The product court reviewing VEF (2026-12) gave VEF as a standard for other teams a RED verdict.
A main reason was that its numbers are VEF's own judgement presented as method. A producer or
reviewer cannot tell which numbers are measured, which are cited, and which are assumed.

This record lists every calibrated number, states the basis for each, and sets the rule for
changing them. It changes one rule (an unknown cost now forces red, section 3) and relabels the
benchmark defaults whose citations cannot be traced (section 5). No factor or default value
changes.

## Kinds of basis

Every number below is one of:

- **Policy:** a deliberate rule about evidence that VEF chooses, not a measurement. It is
  justified by argument, not data, and is stated as such.
- **Cited:** taken from a named external benchmark and checked against the source: the
  publisher, report, year and figure are recorded.
- **Assumption:** a VEF estimate with no external source. It must be labelled as an assumption
  wherever it is shown.
- **Unrecorded:** in use with no stated basis. As of this record, no number is unrecorded.

## 1. Confidence factors (`model.py`, `CONFIDENCE_FACTORS`)

Attributable value is multiplied by a factor for the claim's applied confidence.

| Confidence | Factor | Basis |
| --- | --- | --- |
| unverified | 0 | Policy: unverified evidence earns no value. |
| low | 0.25 | Policy: directional evidence; a token amount is reported. |
| medium | 0.60 | Policy: most of the value is credited, with a clear discount. |
| high | 0.85 | Policy: stays below 1 for error the evidence cannot see (attribution drift, effects that do not persist). |

The factors are a **policy haircut**, not probabilities. They mean "how much of a stated value
VEF is willing to report at this level of evidence". They are not estimates that the value is
real with probability 0.25, 0.60 or 0.85, and documents must not describe them that way.

No data supports other values, so they are kept rather than changed for no gain in accuracy.
They are to be **recalibrated once about 10 accepted claims have had their value checked
against what actually happened** (back-testing), by a new decision record.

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
- **Amber** allows at most **2 gaps** (`AMBER_MAX_GAPS`). Policy: a claim that needs more than
  two fixes is not close to decision-grade.
- **Blockers** force red whatever the gap count: an excluded (expired or rejected) claim, an
  **unknown realization cost** (new in 0.3.0; before, it was one gap among many and could be
  amber), and unverified applied confidence. An unobserved counterfactual is a blocker in effect,
  because it caps applied confidence at unverified (section 2).
- **Red** is everything else.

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
| Infrastructure | `cost_per_kwh` | $0.134 | Cited: US EIA, 2025 average retail price, commercial sector, 13.4¢/kWh (was $0.10) |
| Infrastructure | `pue_factor` | 1.56 | Cited: Uptime Institute Global Data Center Survey 2024, global average 1.56, n=526 (was 1.2) |
| Infrastructure | `amortization_years` | 3 | Assumption: "typical server refresh cycle" |
| Human operations | `avg_triage_minutes_per_signal` | 3.0 | Assumption: cited as PagerDuty 2024; figure not found in the report |
| Human operations | `avg_investigation_minutes_per_signal` | 15.0 | Assumption (unverified citation: Gartner IT operations benchmark) |
| Human operations | `loaded_hourly_rate_usd` | $85 | Assumption (unverified citation: Gartner 2024, no report named) |
| Human operations | `human_touch_rate` | 0.30 | Assumption: the cited PagerDuty 2024 "~70% noise" figure was not found |
| Incident response | `baseline_mttr_minutes` | 60 | Assumption (unverified citation: DORA State of DevOps, no year) |
| Knowledge (OKV) | `loaded_hourly_rate_usd` | $85 | Assumption, same as human operations |
| Knowledge (OKV) | `avg_decision_time_saved_minutes` | 15 | Assumption (unverified citation: McKinsey, no report named) |
| Knowledge (OKV) | `onboarding_weeks_baseline` | 12 | Assumption: cited as SHRM 2024; not found. Other sources give 6–12 months for technical roles, so 12 weeks is conservative |
| Knowledge (OKV) | `onboarding_weeks_reduction_fraction` | 0.25 | Assumption |
| Knowledge (OKV) | `new_hire_loaded_cost_per_week_usd` | $3,400 | Assumption: $85 × 40 hours |
| Knowledge (OKV) | `knowledge_loss_per_departure_usd` | $50,000 | Assumption (unverified citation: Deloitte, no report named) |
| Knowledge (OKV) | `annual_departure_rate` | 0.13 | Assumption: cited as BLS 2024; BLS quits rates are monthly (2.1–2.4% in 2024, roughly 25–29% a year), so 0.13 is conservative |
| Knowledge (OKV) | `knowledge_retention_factor` | 0.50 | Assumption |
| Human cost (HCO) | `reskilling_cost_per_fte_usd` | $24,800 | Assumption: cited as SHRM 2024; it is a World Economic Forum reskilling average including degree tuition, found only second-hand. SHRM's own figures are about $3,000 or less |
| Human cost (HCO) | `transition_months` | 6 | Assumption (unverified citation: McKinsey, no report named) |
| Human cost (HCO) | `productivity_loss_during_transition` | 0.20 | Assumption (unverified citation: Gallup, no report named) |
| Human cost (HCO) | `attrition_risk` | 0.15 | Assumption: cited as SHRM 2024; not found. Closest is a 2018 Mercer general voluntary turnover rate of 15.5% |
| Human cost (HCO) | `replacement_cost_factor` | 0.50 | Assumption: the entry-level end of SHRM's 50–200% of salary range; may understate cost for senior technical staff |
| Human cost (HCO) | `amortization_days` | 365 | Policy: annualized to match a budget cycle |

Every default other than the two cited rows is labelled in code as a "VEF assumption", with
what is known about its citation, so scorecards show it as an assumption.

**Citation check (2026-12-16, amendment in 0.4.0).** The nine defaults then marked "Cited" were
checked against their sources. None matched as recorded:

- Two sources exist but give different figures: EIA's 2025 commercial electricity price is
  13.4¢/kWh, not 10¢, and Uptime's 2024 global average PUE is 1.56, not 1.2. Both values were
  corrected to their sources. This raises the infrastructure value computed from defaults.
- One was credited to the wrong organisation: the $24,800 reskilling cost is a World Economic
  Forum figure, not SHRM's.
- One does not match: BLS publishes monthly quits rates, which imply far more than 13% a year.
- One is the low end of a range: SHRM's replacement cost is 50–200% of salary by seniority.
- Four could not be found in the cited source.

Except for the two corrected values, the checked defaults keep their values and are relabelled
as assumptions. Most of these assumptions are conservative: they understate value or overstate
human cost. The exception is `replacement_cost_factor`, a cost set at the low end of its range,
which can overstate net value. The maintainer chose to keep it at 0.50 for now.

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

1. Every factor and default keeps its current value. The confidence factors are a policy
   haircut, with the reasons in section 1, to be recalibrated by back-testing.
2. An unknown realization cost forces red (section 3).
3. Defaults whose citation cannot be traced are labelled as VEF assumptions (section 5).
4. **Changing a calibrated number** requires:
   - a decision record (a new ADR, or an amendment to this one) stating the old value, the new
     value and the basis;
   - a `CHANGELOG.md` entry;
   - a version bump: minor while VEF is 0.x, since any change moves reported money or ratings;
   - a test that pins the new value, so that it cannot change by accident.
5. The repository maintainer is the sole approver of calibration changes while VEF is used
   internally. `.github/CODEOWNERS` records this. Changes are committed directly to `main`, where
   CODEOWNERS enforces nothing, so the process in point 4 is the actual control.
6. Before VEF is offered to teams outside the project, a reviewer independent of it must sign
   off on the calibration in a decision record.

## Consequences

- Producers and reviewers can see which parts of a VEF number are evidence and which are VEF
  policy.
- The confidence factors are presented as a reporting haircut, which is defensible as policy,
  instead of as probabilities, which would need data VEF does not have.
- Recalibration becomes deliberate and visible: a release note shows when the same evidence
  would be reported differently.
- Most defaults are now plainly VEF assumptions. Products should supply their own inputs rather
  than rely on them.
- Until an independent reviewer has signed off, VEF should not be offered as a standard for
  other teams.

## Resolutions

The draft of this record left four questions open. The maintainer resolved them on 2026-12-15:

1. **Confidence factors:** kept as a policy haircut with stated reasons; recalibrate after about
   10 back-tested accepted claims.
2. **Amber limit:** at most 2 gaps, as policy, with hard blockers; an unknown cost is now one.
3. **Benchmark citations:** untraceable citations relabelled as assumptions now. Each remaining
   citation is to be researched for its report, year and figure, and the result approved by the
   maintainer; anything that cannot be traced becomes an assumption. **Done 2026-12-16** (section
   5): two values corrected to their sources, seven relabelled as assumptions.
4. **Ownership:** the maintainer approves for internal use; an independent reviewer signs off
   before external use.
