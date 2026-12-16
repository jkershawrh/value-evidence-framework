# Methodology

## Claim chain

`capability → product event → operational outcome → business outcome → financial value`

Every arrow is an assumption until supported. VEF stores the links instead of hiding them in a
dashboard formula.

## Counterfactual ladder

Strongest to weakest: randomized/phased rollout, matched control, difference-in-differences,
interrupted time series, historical baseline, modeled baseline, expert estimate, assertion.
A weak method can guide discovery but cannot produce a green claim. Below an observed historical
baseline (assertion, expert estimate, modeled baseline) there is no observed comparison, so the
claim's applied confidence is `unverified` and its confidence-adjusted value is 0.

## Value layers

- **Gross value:** financial conversion before attribution.
- **Attributable value:** gross value × product contribution.
- **Confidence-adjusted value:** attributable value × evidence factor.
- **Net value:** confidence-adjusted value − fully loaded realization cost − cost dimensions
  (human cost of ownership).

Costs are never attributed or confidence-discounted: weak evidence about value must not make
the cost of realizing it look smaller.

Confidence factors (0, 0.25, 0.60 and 0.85 for unverified, low, medium and high) are a stated
reporting haircut, not probabilities. They are visible in code, never negotiated per deal, and to
be recalibrated by back-testing accepted claims against realized outcomes
([ADR 0002](decisions/0002-calibration.md)).

## TDD / EDD / CDD / BDD / CBT

- **TDD:** executable tests establish calculation behavior before implementation.
- **EDD (evidence-driven development):** every claim starts with the evidence needed to falsify it.
- **CDD (contract-driven development):** product adapters emit versioned, validated claim records.
- **BDD:** scenarios describe the customer-observable outcome and honesty boundaries.
- **CBT (counterfactual-based testing):** each claim is challenged against alternate explanations,
  sensitivity ranges, and a world in which the product was not used.

## Red / amber / green rubric

A green claim requires high-confidence evidence, a matched or stronger counterfactual,
customer-validated financial inputs, reproducibility, and recorded competing factors. Amber is
directional with at most two gaps. Red means the value hypothesis is useful but not
decision-grade. An unknown realization cost, an excluded claim or unverified applied confidence
forces red whatever else the claim shows.

The confidence factors, rating limits, evidence caps and benchmark defaults behind this rubric,
and the basis for each, are listed in
[ADR 0002: Calibration of VEF's numbers](decisions/0002-calibration.md).

Only an accepted, value-eligible claim is decision-grade. It alone can be green and it alone is
counted in portfolio totals; other claims are directional and reported separately, and expired
or rejected claims are always red and excluded. A claim also stays out of green while its
realization cost is unknown, zero, or marked not fully loaded
(`realization_cost_detail.fully_loaded: false`).

## Cost-plus test

The internal scorecard compares confidence-adjusted value with fully loaded realization cost.
That is necessary but insufficient. The readiness inspector separately checks for marginal delivery
cost, customer-specific engineering, time-to-value, evidence automation, and cohort repeatability.
Its cost-plus state is `unknown`, `risk`, or `scalable`; it is not derived from the readiness grade.
High value that depends on proportional services labor is still a cost-plus warning.

## Value dimensions

The claim chain begins at a product capability and ends at financial value, but the path between
them crosses several independent cost domains. A single gross_value number obscures where value
comes from and which inputs are observed versus assumed. Value dimensions make each contribution
a separate, typed, auditable line item.

A claim's `financial_model` may include an optional `value_dimensions` array. Each dimension is
an independent value contribution with its own inputs, evidence basis, confidence, and source.
When present, `gross_value` must equal the sum of the value (benefit) dimensions for the claim
period, within one cent of rounding; validation fails otherwise. Cost dimensions are not netted
into gross value. Claims without dimensions continue to work exactly as before.

### Claim period

Dimensions are summed, so they must share one time basis. Some are counted over the claim window
(inference, human operational cost, incidents, downstream impact, OKV decisions); others are
rates (on-premises infrastructure is an annual amortized cost; OKV onboarding and retention and
HCO are daily). A claim whose dimensions include a rate must set `financial_model.period_days`;
VEF scales each rate to that period (capped at the rate's amortization horizon) and records how
it did so in each evaluated dimension's `period_basis`. Without `period_days` such a claim fails
validation instead of silently adding an annual figure to a 24-hour window.

### Dimension types

**Inference cost avoided.** Model calls that did not happen because the product handled them
differently. Accepts either an observed cost difference or a call count with unit cost. This is
the original VEF value path, now available as an explicit dimension.

**Infrastructure cost avoided.** Hardware, power, or cloud API costs for serving inference that
was not needed. Supports on-premises (capex + power + amortization) and cloud (token-based)
modes. When inputs are not provided, defaults apply: the EIA 2025 commercial electricity price
and the Uptime Institute 2024 average PUE (both checked against their sources), and a VEF
assumption of 3-year hardware amortization.

Defaults support hypothesis exploration and sensitivity analysis only. They remain
distinguishable from observed and customer-validated inputs and cannot make a claim decision-grade:
a line computed with any default is reported as `industry_benchmark`, whatever basis was stated.

**Human operational cost avoided.** Engineer time not spent triaging, investigating, and acting
on signals. This is often the largest real-world cost for operational products. Defaults to
VEF assumptions for triage time (3 min), investigation time (15 min), and blended SRE
hourly rate ($85/hr).

**Incident response value.** Value of faster incident detection and response. Captures MTTR
improvement multiplied by incident count and cost per minute of downtime. The baseline MTTR
defaults to 60 minutes, a VEF assumption (its DORA citation could not be traced); cost per minute
has no default because it is too context-specific.

**Downstream business impact.** SLA penalties avoided, user productivity preserved, support
tickets prevented. Requires at least one impact pair (SLA, productivity, or support). Has no
defaults — these require customer-specific inputs and automatically receive an estimated
evidence basis.

**Organizational knowledge value (OKV).** Value of institutional knowledge captured, retained,
and made accessible across the organization — not just the ops team. Three independent value
paths, each calculated separately:

*Decision acceleration.* Time saved when anyone — SRE, sales engineer, support, product,
leadership — can recall institutional context instead of re-investigating or asking the one
person who knows. Measured in decisions informed per period × time saved × blended rate.

*Onboarding acceleration.* New hires across all functions reach productivity faster because
the knowledge system has answers that used to take months to absorb. Calculated from annual
hires × weeks saved × weekly loaded cost, amortized daily.

*Knowledge retention.* When people leave, the knowledge doesn't leave with them. Calculated
from knowledge consumers × departure rate × knowledge loss per departure × retention factor.
The retention factor (0–1) represents how much of the departing person's institutional
knowledge the system actually captures — operational patterns yes, relationships and judgment
no. This path directly connects to HCO: higher knowledge retention reduces the attrition
risk cost in the human cost of ownership dimension.

OKV also carries portfolio indicators (memories formed, causal links discovered, knowledge
domains) that are not directly costed but provide context for the value claim.

**Human cost of ownership (HCO).** The human price of automation. This is a *cost* dimension —
it is subtracted in full from net value, alongside realization cost, and is never attributed or
confidence-discounted. When a product displaces human work,
there is a real transition cost: reskilling the affected people, productivity lost during role
transition, and the risk that displaced workers leave before knowledge transfers. HCO forces
this conversation to happen at claim time, not after the fact.

Inputs: fractional FTE displaced, loaded annual cost per FTE. Defaults, all VEF assumptions
whose cited sources could not be confirmed (see ADR 0002), cover reskilling cost ($24,800/FTE),
transition duration (6 months), productivity loss during transition (20%), attrition risk (15%),
and replacement cost (50% of annual salary, the entry-level end of SHRM's range, so it may
understate cost for senior staff). The total transition investment is amortized over 365 days (by default) and
scaled to the claim period so it is comparable to the value dimensions.

HCO is not a moral judgment — it is an economic externality that most ROI frameworks ignore.
A product that creates $1,000/day of value but displaces $200/day of human transition cost
has $800/day before realization cost, and the $200 is not shrunk by attribution or by weak
evidence about the $1,000. The framework makes this visible, auditable, and
impossible to hide.

### Evidence basis and confidence

Each dimension carries its own `evidence_basis` (observed, estimated, or industry_benchmark) and
`confidence` (unverified, low, medium, high). A dimension's value is confidence-adjusted at the
lower of its own confidence and the claim's, so a dimension can lower confidence but never raise
it; an `unverified` dimension contributes nothing to confidence-adjusted value. Any value
dimension with a non-zero value that is not `observed`, or whose confidence is below medium, is
recorded as an evidence gap and keeps the claim out of green. The scorecard renders each
dimension's stated and applied confidence so reviewers can see which parts of the value are
grounded in measurement versus assumption.

### Auditable defaults

Every default value records its basis: a citation checked against its source (e.g. the EIA
2025 commercial electricity price) or a label beginning "VEF assumption" that says what is known
about the figure (e.g. the 15-minute investigation time, whose Gartner citation names no
report). See [ADR 0002](decisions/0002-calibration.md). When a product omits an optional input and the framework
applies a default, the value and its source are recorded in the line's `applied_defaults`, the
stated basis is kept as `stated_evidence_basis`, and the Red Hat scorecard lists every default.
No default is silent.

Defaults must never replace a missing product-specific counterfactual, actual AI participation,
customer financial input, or realization cost. Those omissions remain `unknown` and fail financial
claims closed; an unknown realization cost is recorded as `realization_cost: null`.

### Schema

`vef validate` checks the `value_dimensions` array against
[schemas/value-dimensions.v1alpha1.json](../schemas/value-dimensions.v1alpha1.json), which selects
each line's input rules by its `dimension` type, and against the kernel's own input checks.
Fields beginning with `_` (such as `_notes`) are allowed and ignored. Booleans and non-finite
numbers are never accepted as numeric inputs.

## Shared route and effort evidence

Compression is not an economic measure. Products may publish a route ledger that partitions the
observed population into terminal outcomes and identifies AI eligibility, actual calls, tokens,
runtime, and cost. An `unknown` route is valid and must not be silently counted as avoided AI.
Ledgers go in `measurement.baseline_route_ledger` and `measurement.product_route_ledger`;
`cascade_route_ledger` is accepted as a legacy name for the product ledger.

Products may also publish initial and recurring engineering effort by activity, role category,
hours, loaded rate, and source. Realization cost must include those costs: a claim whose
realization cost is less than the total of its effort rows is rejected. The scorecards show the
effort total. Raw time records stay with the product or customer; the portable claim contains
only the auditable aggregates needed for value analysis.
