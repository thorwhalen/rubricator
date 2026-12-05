# ADR-0016: Criteria are revisable, and the step-4 checkpoint is a gate, not a one-way door

- **Status:** accepted
- **Date:** 2026-08-21
- **Deciders:** Thor Whalen

## Context
ADR-0005 settles the frame before the matrix is populated, which is correct. Read linearly, it also
implies criteria are final at step 4. They are not. Criteria drift is documented: users need
criteria to grade outputs, but grading outputs is how users work out what their criteria are, and
some criteria only become sayable once particular outputs have been seen [1]. This does not
contradict value-focused thinking — which forbids deriving the *structure* of a criteria set from
the alternatives while explicitly endorsing alternatives as *stimuli* [2] — but it does contradict
step 4 read as a one-way door.

Left unhandled, drift produces a matrix whose criteria were scored against different rubrics. That
is the worst-of-both outcome: the analysis is wrong in a way that is completely invisible in the
output, because nothing in the document records which definition a given measure was scored
against.

The force pulling the other way is cost. Scored work is expensive, and a rule that discards it on
any edit at all would make the criteria discussion — the part ADR-0005 exists to protect — the most
expensive thing a user can do.

## Decision

**Criteria sets carry a version, and every measure records the criterion version it was scored
against.** This is the load-bearing half: without the stamp, nothing downstream can tell one rubric
from another, and no later repair can recover the fact.

**A version bump declares whether it is material.** A material bump is a change to a criterion's
`question`, `scale`, `range`, `preference` or `exclusions` that changes what a score *means*. An
editorial bump — a typo, a rephrasing that moves no boundary — re-stamps the affected measures to
the new version, records the edit in the criterion's history, and invalidates nothing. `material`
defaults to true: the caller must claim an edit is editorial, and the claim ships with the analysis.
The declaration is an input to the tool, never a judgement inside it (ADR-0010).

**A material change invalidates every cell scored under the old definition. This is mandatory, not
advisory.** The criteria tool bumps the version and applies the invalidation as a deterministic
field diff; it does not offer retention as an option, and neither does any prompt.

**An invalidated cell becomes `missing` with a contingent reason code of its own —
`superseded-by-revision` — carrying the superseded criterion version as a structured field** rather
than as a free-text note. Under comparanda's parented missingness model the code declares `broader:
not-assessed`, `structural: false`, so it needs no change to comparanda's core set. The reason to
give it its own code is queryability: a resuming session must be able to separate *needs a cheap
re-score against a revised anchor* from *nobody has looked yet*, and a note cannot be counted or
filtered.

**Superseded measures are retained.** comparanda's ADR-0011 keeps every assertion with its author
and timestamp; invalidation changes the cell's *current* state, not the record. Each retained
measure keeps the version it was scored against, so the prior work stays readable and attributable.

**Criteria that rubricator proposes and then removes are recorded with a reason code**
(`merged-into`, `means-objective`, `not-controllable`, `no-discrimination-expected`,
`user-rejected`) and ship with the analysis. This is ADR-0006's discipline applied one level up: a
criteria set with no visible rejects is a criteria set nobody interrogated.

None of this supersedes ADR-0005. The frame is still settled before the matrix is populated. What
changes is that reopening it afterwards is a supported operation with a stated, visible cost, rather
than something users do outside the tool where it goes unrecorded.

## Consequences
Revising a criterion is visibly expensive, which is honest — it *is* expensive — and the materiality
declaration keeps the expense proportionate to the change rather than punishing a typo fix with an
emptied criterion. Users will sometimes watch a scored criterion empty itself, and the reason code,
the superseded version and the retained prior measures are all part of the deliverable.

Two requests to `comparanda` follow, and per ADR-0002 they are requests, never changes this
repository can make:

- **Criteria sets are versioned, and every measure records the criterion version it was scored
  against** — issue #28.
- **Criteria carry provenance, and rejected criteria with reason codes ship with the analysis** —
  issue #29.

Neither can be retrofitted honestly later: once measures exist with no version stamp, no subsequent
pass can say which rubric produced them, and a rejected criterion nobody wrote down is gone.

Downstream statistics gain the ability to filter by criterion version, and the coverage metrics of
ADR-0008 count an invalidated cell as outstanding, which is correct — work genuinely remains.

## Alternatives considered
- *Freeze criteria at step 4.* Contradicts observed practice [1] and pushes revision outside the
  tool, where it goes unrecorded.
- *Keep old scores after a material definition change.* Silently mixes rubrics; invisible in the
  output.
- *Invalidate on any field change, with no materiality test.* Mechanically destroys a scored
  criterion on an editorial edit, in a pipeline whose whole premise is that the criteria discussion
  is the valuable part.
- *Let the tool decide materiality by inspecting the edit.* That is a judgement, and ADR-0010
  forbids a tool that needs a model to reach one.
- *Record the invalidation reason in a free-text note against `not-assessed`.* Reuses a code whose
  meaning is "nobody has looked yet" for a cell that was assessed, and puts the distinguishing fact
  somewhere no query can reach.

## Evidence
Question row 6 of [`docs/research/findings-method.md`](../research/findings-method.md) § 1, and its
ADR-0016 entry under "Recommended ADR actions"; the elicitation working notes in
[`docs/research/sections/r1-criteria-elicitation.md`](../research/sections/r1-criteria-elicitation.md)
§ 7 ("VFT versus criteria drift") carry the invalidation rule as first drafted, and § 5 the
reject-reason vocabulary.

The materiality clause, the dedicated reason code and the retention sentence were added when this
ADR was settled, on findings from the adversarial review in `comparanda: docs/research/phase0-review.md`
("Partly real" — *mandatory cell invalidation … has no material-change test*, and *rubricator writes
invalidated cells as `not-assessed` …*). The inclusion of `range` in the trigger list follows the
same review's note that comparanda's ADR-0018 makes a declared range required on every ordinal
criterion, so changing it changes what every stored score means.

1. [Who Validates the Validators? Aligning LLM-Assisted Evaluation of LLM Outputs with Human Preferences — Shankar, Zamfirescu-Pereira, Hartmann, Parameswaran & Arawjo (2024), UIST '24](https://arxiv.org/abs/2404.12272)
2. [Value-Focused Thinking: A Path to Creative Decisionmaking — Keeney (1992)](https://www.hup.harvard.edu/books/9780674931985)

## Amendments

### 2026-08-21 — the material-bump trigger list, in the field names the corpus uses

- **Deciders:** Thor Whalen

**What this replaces.** The Decision above triggers a material bump on a change to a criterion's
`question`, `scale`, `range`, `preference` or `exclusions`. There is no field named `scale`. The
required criterion-definition fields are settled by ADR-0009's adoption of the tool surface in
`docs/research/findings-method.md` § "Proposed MCP tool surface" (tool 7, `criteria_set`):
`objective`, `question`, `level`, `preference`, `attribute_type`, anchors at 1/3/5 for ordinal,
`evidence_rule`, `missing_rule`, `exclusions`. `comparanda` spells the same thing
`measurement.level`. The trigger list pointed at a field an implementer cannot find.

**The trigger list is:** `question`, **`level`** (the level of measurement, which is what "scale"
meant), `range`, `preference`, `exclusions`, and **`anchors`**. Anchors are added rather than
assumed: ADR-0012 makes an anchor an evidence condition that defines what a level *means*, so an
anchor edit that moves a boundary changes what every stored score under it asserts, by exactly the
argument that puts `question` on the list. An anchor edit that moves no boundary is editorial, like
any other, and the caller declares it.

**`superseded-by-revision` declares `terminal: false`.** The Decision names only `broader:
not-assessed, structural: false`. `comparanda`'s ADR-0009 amendment requires `terminal` on every
reason code, and this ADR's own Consequences settle its value — "the coverage metrics of ADR-0008
count an invalidated cell as outstanding, which is correct — work genuinely remains". Outstanding
work is precisely `terminal: false`. It was previously assumed rather than decided; it is decided
now, and it agrees with the default the flag would inherit from `broader: not-assessed`.

### 2026-10-12 — the definition as comparanda v1 shipped it, and what is required of it

- **Status:** accepted; the refuse-or-report question was decided on 2026-10-12 (report), recorded in the amendment of 2026-12-05 below
- **Date:** 2026-10-12

[#27](https://github.com/thorwhalen/rubricator/issues/27) asked the companion for a structured definition. thorwhalen/comparanda#158 shipped it as `criteria[].definition = {objective?, question?, evidenceRule?, missingRules?: [{when, code}], exclusions?}`. Every field is optional there. The ten fields of the amendment above map as follows:

| field (this ADR) | where it lives in v1 | required here? |
|---|---|---|
| `objective`, `question`, `evidence_rule`, `exclusions` | `definition.objective`, `.question`, `.evidenceRule`, `.exclusions` | expected; reported in `criteria_set`'s `definitionGaps` when absent |
| `missing_rule` | `definition.missingRules: [{when, code}]` | expected, as above; **a rule's code must resolve** (core, or declared on the analysis or the criterion), or authoring raises. This mirrors the honesty rule `missing-rule-code-defined` |
| `level`, `preference` | `defaultMeasurement.level`, `.preference` | **always present**: the scale preset supplies both, and the companion requires `preference` on every measurement |
| anchors | `defaultMeasurement.anchors` (not the definition; `CriterionDefinition.anchors` was removed) | **required at the preset's levels for ordinal scales only**; an anchor on a level the scale cannot take is refused |
| `attribute_type` | **no slot**: the v1 shape is closed | not emitted (decided 2026-10-12: dropped from the required list, no slot requested; see the amendment of 2026-12-05) |

**Why anchors are required for ordinal criteria only.** An ordinal level is a rank with no meaning of its own, so "3" means whatever the rater thinks it means unless an anchor writes down the evidence condition (ADR-0012). A nominal level is its own label, and an interval or ratio value is a number in a declared unit and range. Both already say what they mean, and an anchor on them would be a second, competing definition.

**Refuse or report.** The amendment above says a missing required field is *rejected*. ADR-0024, written later, puts incompleteness in the family that informs. `criteria_set` reports the gaps and refuses only what is malformed or dishonest; the amendment of 2026-12-05 below reconciles the record with that.

### 2026-10-12 — invalidation is derived from `definedInVersion`, not written as blanks

- **Status:** accepted; confirmed on 2026-10-12, recorded in the amendment of 2026-12-05 below
- **Date:** 2026-10-12

[#28](https://github.com/thorwhalen/rubricator/issues/28) asked the companion for the version fields. thorwhalen/comparanda#159 shipped them with semantics that differ from the Decision above in two places. This package follows the companion, because the companion's write path refuses what the Decision describes.

**The fields.** `criteriaVersion` on the analysis is a dotted-integer string; an absent version reads as `"1"`. `definedInVersion` is set on a criterion, and `criteriaVersion` on each assertion. An assertion is **superseded** when its `criteriaVersion` is strictly earlier than its criterion's `definedInVersion`. A criterion with no `definedInVersion` has never changed meaning.

**What `criteria_set` does.** The first call sets `"1"`. A later call that changes any meaning field (`label`, `definition`, `measurements`, `defaultMeasurement`, `acceptability`, `missingCodes`) moves the set version forward. Each changed criterion's `definedInVersion` moves with it unless the caller names it in `editorial`. **Material stays the default**, as decided above. Dropping a criterion that any cell refers to is refused, and a criterion introduced into an existing set gets `definedInVersion` at the current version, so a stray older score on its id reads as superseded. `measures_write` refuses criterion ids the frame doesn't declare, stamps the frame's version on every assertion (the model never supplies it), and refuses a write whose `expected_criteria_version` is stale. `criteria_set` and `report_completeness` both return `supersededCells`: strictly older, unorderable, and unversioned, as the companion's `supersededCells` reports them.

**Where this departs from the Decision, and why.**
- *An editorial bump does not re-stamp stored measures.* The companion's `scoreHistoryProblems` refuses relabelling a stored assertion with a later version, because a stored score is immutable. Editorial instead means `definedInVersion` does not move, so nothing is superseded, and the set version still records that an edit happened.
- *An invalidated cell is not overwritten with a `superseded-by-revision` blank.* Invalidation is **derived**: `supersededCells` is a deterministic function of the document, so it is still mandatory and still queryable. A resuming session separates *re-score against a revised definition* from *nobody has looked yet* by asking it, not by counting a code. Writing a tool-authored blank into every invalidated cell would put a second live assertion beside each score, which `independence-recorded` refuses, unless the blank supersedes the score. It can't do that here, because merge namespaces `supersededBy` per contributor, so no contributor can supersede another's assertion. It would also attribute a claim to an author who made none. The `superseded-by-revision` code is therefore unused, not withdrawn.

`report_completeness` reports superseded cells beside its rates and does not fold them into `outstanding`, so the rates keep the companion's meaning. It was decided on 2026-10-12 that they do not (amendment of 2026-12-05 below).

### 2026-12-05 — the refuse-or-report and invalidation questions are decided (#138)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** adopted as recommended on 2026-10-12 by a worker session under the owner's delegation, with the owner free to overrule in #138; confirmed as recommended by the owner on 2026-12-04 ("For the decisions: use recommended")

Four questions were left open in the two 2026-10-12 amendments above. They are decided, each as recommended, and the code already behaves this way:

1. **Report, don't refuse.** `criteria_set` returns `definitionGaps` (`{criterionId, fields}` per criterion) naming the definition fields a criterion lacks (`objective`, `question`, `evidenceRule`, `missingRules`, `exclusions`), and refuses what is malformed or dishonest, for example an undefined missing-rule code, an unknown key, an unknown scale, a preference or target the scale cannot take, a floor off the scale, an anchor off the scale, dropping a criterion that cells refer to, and, on purpose, an ordinal criterion with no anchor at a level its preset requires (the 2026-10-12 table above already requires them: without an anchor an ordinal level means whatever the rater thinks). This is ADR-0024's rule (incompleteness informs, only honesty rejects), and it keeps the elicitation loop (ADR-0005) from being blocked by the definitions the conversation is still producing. The 2026-08-21 amendment's "rejected" is superseded on this point. **Later:** refusal of an under-defined criterion belongs to the `strict-publication` ruleset, once #61 lands, not to authoring time.
2. **`attribute_type` is dropped** from the required fields. The v1 shape is closed and has no slot; a slot can still be added by a later schema version, so this is the reversible direction. No request is filed with the companion.
3. **Invalidation is derived**, not written. A revision makes a stored assertion superseded when its `criteriaVersion` is older than its criterion's `definedInVersion`; `supersededCells` reports it. Material is the default and editorial is declared by the caller. The `superseded-by-revision` missingness code therefore stays unused by the tools.
4. **A superseded cell does not count as outstanding**, in `report_completeness` or in `analysis_get`'s `outstanding` rows and `counts.outstanding`: it is reported beside the rates, as `supersededCells` and `counts.superseded`, so the rates keep the companion's meaning (and they still hold the stage at 5, since work genuinely remains there). The Consequences above, which fold superseded cells into `outstanding`, are superseded on this point; it is a one-line change should the companion ever count them. The `terminal: false` of `superseded-by-revision` in the 2026-08-21 amendment now stands as a vocabulary fact only, since the tools never write that code. "Superseded" is strict: an assertion whose `criteriaVersion` is strictly older than its criterion's `definedInVersion`; an unversioned or unorderable one is reported separately (`unversioned`, `undetermined`), not counted as superseded.

Tests: `tests/test_criterion_definition.py` holds report-not-refuse and the gap list; point 4 rests on the code's own comment in `report_completeness` and the superseded-cells tests of `analysis_get`.
