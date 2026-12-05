# ADR-0018: Variance-mitigation policy per runtime, and the independence ladder

- **Status:** accepted
- **Date:** 2026-08-21
- **Deciders:** Thor Whalen

## Context
ADR-0011 fixes the scoring protocol. It does not fix the *budget*, and the two runtimes have opposite
constraints. The deployed agent can spend calls and wait. The connector has one shared transcript, no
temperature knob, no sampling seed, and a human watching the cursor blink. One policy cannot serve
both: it either bankrupts the connector or wastes the deployed agent.

This is also where the honest disclosure lives. Repeating a judgement produces numbers that *look*
like rater agreement, and calling them that would be exactly the manufactured rigour ADR-0006 exists
to prevent. The reasoning — including the admission that no literature covers the connector's case —
is in `docs/research/findings-method.md` § 4.3 [1]; the repeat-count simulation is in
`docs/research/sections/r4-variance-mitigation.md` § 2.3 [3].

## Decision

**Deployed default: cell-wise traversal, a seeded permutation per repeat, `k = 5` with adaptive early
stopping** — halt at 3 when the draws agree, escalate to 9 only for cells the review step flags —
**lower-median reduction, and a full stability report.**

`k = 5` is the knee on a simulation of a 5-level ordinal cell run for the research **(reasoning, not
evidence)** [3]. That simulation centres the mode, so its recovery table is the *best* case for
replication, not the typical one. The literature supports the *shape* of the diminishing return, not
this number [4][5]. Adaptive early stopping is separately evidenced: it cuts the sample budget by up
to 7.9× at under 0.1% accuracy cost [4], and by 34–84% at comparable accuracy [6]. It is what makes
`k = 9` affordable on contested cells by making `k = 3` sufficient on unanimous ones.

**Connector default: cell-wise, seeded permutation, `k = 1`**, then review → value-of-information
budget allocation over pivotal cells → re-score with the prior withheld → render the disclosure. A
fresh-session pass over the top pivotal cells is offered as an explicit **optional upgrade** whose
independence rung is recorded.

**Both runtimes: never a mean; never a point reduction over a polarised cell; never a reliability
coefficient over in-session assertions labelled as inter-rater agreement.**

**Every assertion carries its rung on the independence ladder:**
`in-session < fresh-session < distinct-model < distinct-human`. Each rung removes a class of shared
cause; none removes them all except the last. **A statistic over rung-1 assertions is test–retest
reliability, not inter-rater reliability, and the report must say so.** More generally, an agreement
statistic is **labelled by the lowest independence rung present in the assertion set it was computed
over** — the same rule `comparanda` states for the presenting side, so the two repos say one thing. At
`in-session` the label is agent self-consistency, never "agreement".

**Every analysis carries a `procedure` record** — traversal, `k`, seeds, prompt versions, model id,
and whether re-scoring withheld the prior — **and a rendered disclosure.** The connector's isolation
is labelled **in-session isolation**: attenuation, not elimination, because the transcript is shared.
The disclosure text is content, not code (ADR-0003), so a reviewer edits the wording without a
release.

**The headline stability statistic is the weight-free dominance survival rate** — the fraction of
repeated matrices in which an alternative remains non-dominated — plus Pareto-set churn.
"Non-dominated" means **not *necessarily* dominated under `comparanda`'s ADR-0019 interval
semantics**, over a single whole-analysis scope unless alternatives groups are declared, with the
comparison basis named in the result. It is not the naive pairwise rule. Because a contingently
missing cell widens to the criterion's declared range, a single blank in a row makes that alternative
both undominatable and unable to dominate — so **blank density inflates the survival rate**, and the
stability report returns blank density alongside the compression fraction as its discrimination
counter-metric. Kendall's tau-b and top-1 churn are the **secondary** report, computed only when the
user has declared weights.

## Consequences
The two runtimes produce differently-qualified output from the same protocol, and the difference is
stated rather than hidden.

The connector's flagship mitigation has **unknown magnitude** until the ADR-0008 harness runs. Prior
judgements stay in the transcript, so how much of cell-wise isolation survives a shared session is
measurable and is not yet measured. It is the highest-value open question in the project and it costs
a few dollars.

Demoting Kendall's τ replaces the owner's own headline statistic [2] and the decision rule keyed to
τ ≥ 0.9 / 0.7 that came with it. That rule is not lost — it becomes the secondary report, live the
moment weights exist.

## Alternatives considered
- *One policy for both runtimes.* Either bankrupts the connector or wastes the deployed agent.
- *Self-reported confidence as a stability proxy.* Verbalised self-confidence is systematically
  overconfident [7], and sampled agreement correlates only weakly with correctness [8].
- *Kendall's τ over the induced ranking as the headline* [2] § 8. It needs a weighted total, which the
  companion tool refuses to compute by default. A stability report whose headline number requires the
  thing `comparanda` declines to produce is architecturally wrong.
- *Larger `k` on contested cells.* More repeats make a polarised cell's point reduction monotonically
  more misleading (ADR-0011). Sampling reveals bimodality; it cannot resolve it.

## Amendments

### 2026-08-22 — the headline stands, and all three reports ship behind one seam

- **Deciders:** Thor Whalen

**The override is granted.** The Decision above replaces the owner's own headline statistic, and this
ADR was marked `decision-needed` on the grounds that a human should agree before it landed. He agreed.
The **weight-free dominance survival rate** is the headline, with Pareto-set churn beside it and blank
density as its discrimination counter-metric; **Kendall's tau-b and top-1 churn remain secondary,
computed only when the user has declared weights.** The reasoning that carried it is the one the
*Alternatives considered* section already gives: a stability report whose headline number requires the
weighted total `comparanda` declines to produce is architecturally wrong, and a number that quietly
invents the weights the user never gave is a confident guess wearing a statistic's clothes.

**And then the same generalisation the scale took.** Asked to choose one, the owner asked for all
three:

> "All three should be possible. Again, this should be a parameter/strategy-pattern. By default I'll
> go with your recommendation."

So the stability report is computed by a **selectable strategy with the dominance survival rate as its
default**, and three implementations ship:

| report | needs declared weights | availability |
|---|---|---|
| **dominance survival rate** + Pareto churn + blank density | no | **default** |
| Kendall's tau-b, top-1 churn | yes | live the moment weights exist |
| **per-cell wobble** | no | always |

**Per-cell wobble is promoted to a peer, not kept as a debugging view**, and it earns that on this
ADR's own evidence. The Decision records that a contingently missing cell widens to the criterion's
declared range, so a single blank in a row makes that alternative both undominatable and unable to
dominate — **blank density inflates the survival rate**. That is why the headline ships with a
counter-metric. Per-cell wobble has no such failure: it aggregates nothing, so nothing can be inflated
away, and it answers a question the headline cannot — *which specific scores moved, and by how much*,
which is the question that tells a reader what to go re-check. The two are complementary, and the
report that is immune to the headline's known distortion should not have been the one left out.

What per-cell wobble cannot do is answer "is this analysis trustworthy" in one line, which is why it is
not the default. A report with no headline is a report nobody quotes.

**The seam is subject to the same rule as ADR-0012's scale seam.** No consumer may assume the default
strategy, and any consumer that does needs a test that **fails** when a non-default strategy is
selected. A strategy interface whose default leaks through it is not a seam.

**One consequence the ladder did not have yesterday.** The independence ladder
`in-session < fresh-session < distinct-model < distinct-human` was written with rung 4 as a
possibility. A separate decision of 2026-08-22 puts **a team arguing over a shared document into v1**,
with human and agent contributors as peers, each contribution signed and optionally under a declared
persona. Rung 4 is now routine, and two rules follow that were previously academic:

- **A mixed assertion set is labelled by its lowest rung, exactly as the Decision states** — so four
  in-session agent draws plus one human assertion is labelled *in-session*, i.e. agent
  self-consistency, and **not** inter-rater agreement. The presence of one genuinely independent rater
  does not launder four dependent draws. This is the rule most likely to be quietly broken now that
  mixed sets are common, and it is the one that would manufacture exactly the rigour ADR-0006 exists
  to prevent.
- **A persona is not an independence rung.** One person signing under three declared personas is one
  human, at whatever rung the *sessions* were run; the personas are attribution and framing, not
  evidence of independence. A statistic must never read a persona as a rater.

**What does not change.** Both runtime budgets stand as decided — deployed `k = 5` with adaptive early
stopping and lower-median reduction, connector `k = 1` then review → value-of-information allocation →
re-score with the prior withheld → disclosure. Never a mean; never a point reduction over a polarised
cell; never a reliability coefficient over in-session assertions labelled as inter-rater agreement.
The `procedure` record and the rendered disclosure are still required on every analysis.

And the honest admission stands unchanged: **the connector's flagship mitigation has unknown magnitude
until the ADR-0008 harness runs.** A strategy seam does not measure anything. It remains the
highest-value open question in the project, and it still costs a few dollars.

Refs #24.

### 2026-10-12 — the ladder is stored in the companion's spelling

- **Status:** accepted
- **Date:** 2026-10-12

The Decision's ladder `in-session < fresh-session < distinct-model < distinct-human` names the rungs as *policy*. The stored field is `comparanda`'s closed `independence` enum, weakest first: `shared-context < resampled < perturbed < independent`, plus `consensus` (an agreed value, not an observation). `comparanda`'s ADR-0011 and ADR-0022 amendments of 2026-08-21 make that spelling govern and read `in-session` as `shared-context`; this package's ADR-0022 already uses `resampled` and `independent` from it. So the request in [#30](https://github.com/thorwhalen/rubricator/issues/30) for the four policy names as the closed value set is answered by the shipped five, and the mapping is:

| policy rung (this ADR) | stored `independence` |
|---|---|
| `in-session` | `shared-context` |
| `fresh-session` (same model, new session) | `resampled`, or `perturbed` with a `perturbation` record when something was deliberately varied. A new session or a new round never makes two draws of one model independent. |
| `distinct-model` | `independent`, with `Author.kind = agent` |
| `distinct-human` | `independent`, with `Author.kind = human` |

**`distinct-model` and `distinct-human` share one stored value**, and the distinction is recovered from the author, not from the rung. Reports keep this ADR's rule that a distinct-model set is not labelled "independent raters" (confident errors are partly shared across providers): a report reading `independent` on agent-authored assertions labels them *distinct models*. That is a labelling rule over stored facts, not a stored rung, so it does not ask the companion for a sixth value.

**One tension in the companion, resolved by its later text.** `comparanda`'s ADR-0011 table says an agent run with no prior context is `independent`; its ADR-0023 amendment of 2026-10-12 (thorwhalen/comparanda#160) says a new round never makes two draws of one model independent. This package follows the later text: a fresh session of the **same** model is `resampled`. If the companion settles otherwise, only this table changes.

**What is enforced, and where.** `sign()` refuses a spelling outside the ladder at authoring, and refuses `perturbed` without a `perturbation` record. `rubricator.rules.independence_recorded` mirrors `comparanda`'s honesty rule `independence-recorded`: a cell with two or more live assertions records the rung on each, a single assertion is exempt, absences count. `unique_ids` and `supersession_resolves` mirror the companion's `unique-ids`, `supersession-resolves` and `supersession-acyclic`, which close the escape of switching an assertion off with a dangling `supersededBy`. `measures_write` runs them on the would-be merged document and refuses only for **the assertions that call adds**. A problem on an assertion already stored does not block, because nothing can amend a stored assertion in place, and refusing would lock its author out of the whole analysis. `report_completeness` returns those as `honestyProblems`, and #61's validator is where they reject. The `procedure` record and populating the rung from the runtime remain [#99](https://github.com/thorwhalen/rubricator/issues/99).

### 2026-10-12 — direction of preference is required, and a replication pass is a round

- **Status:** accepted
- **Date:** 2026-10-12

[#32](https://github.com/thorwhalen/rubricator/issues/32) asked the companion to confirm the direction-of-preference field. thorwhalen/comparanda#160 (an amendment to its ADR-0023) answered it, and confirmed the round shape this ADR's replication passes need.

**Direction of preference is required on every measurement, not only ordinal ones.** It is `defaultMeasurement.preference` (or per measure under `measurements.<measure>.preference`), one of `increasing | decreasing | target | ordered | none`. Ordered levels also carry `range: {min, max, target?}`, `target` requires `range.target`, and a nominal level admits only `none`. Dominance, and with it the dominance-survival headline above, admits only `increasing` and `decreasing`. A `target` criterion is excluded (reason `target-preference`, per `comparanda`'s ADR-0018 and ADR-0019 clause 7), as are `ordered` and `none`, and a report names the criteria it excluded. The #32 comment listed `target` as admitted; the shipped dominance code does not admit it. For `criteria_set` this means:
- the emitted measurement always carries a direction;
- a criterion may state `preference` (and `target`), and an ill-formed one is refused at authoring;
- a criterion that states none gets the scale preset's `increasing` and is listed in `defaultedPreference`.

The default stays because the presets are ordinal and most criteria are benefits. It is reported rather than silent because a cost criterion scored `increasing` when nobody said otherwise is the *misaligned preference direction* failure of generated rubrics. Whether an unstated direction should be refused instead is the same refuse-or-report question as [#138](https://github.com/thorwhalen/rubricator/issues/138), decided as report (ADR-0016, amendment of 2026-12-05); refusing it belongs to the `strict-publication` ruleset.

**A replication pass is a round.** When the deployed runtime re-scores the matrix (the `k` repeated draws above, or the connector's re-score with the prior withheld), each pass is one `rounds[]` entry `{id, index, label?, feedback: "none", attribution: "attributed"}`, and every assertion it produced carries that round's `roundId`. There is no separate "pass" concept. Each draw *still* records its rung: `resampled`, or `perturbed` with a `perturbation` record, plus a `procedureId` naming the `procedures[]` entry (`repeats`, `reduction`, `traversal`, `temperature`). **The round says which pass; the rung says how many heads.** Different rounds never make two draws of one model independent. Change between replication rounds is test-retest, not Delphi churn, and it is labelled by the lowest rung present, exactly as the Decision says. Emitting `rounds[]`, `procedures[]`, `roundId` and `procedureId` is [#99](https://github.com/thorwhalen/rubricator/issues/99)'s job: no tool writes them yet, and a reference to a round or procedure the document lacks would be a dangling id.

### 2026-10-14 — the procedure record is written by the tools, and the ladder is read off what is stored (#99)

- **Status:** accepted
- **Date:** 2026-10-14

The `procedure` record and the rung on every assertion needed no schema request: comparanda v1 already has `procedures[]`, `rounds[]`, the assertion's `procedureId` and `roundId`, and `Author.agent.{model, promptVersion, runId}`. What was missing was the writer and the reader.

**The writer.** `measures_write` takes an optional `procedure` (ADR-0026, same date): six closed facts about the pass. From them and from the draws it writes the entry. `repeats`, `startedAt` and `finishedAt` are **counted from the stored assertions**; the model id, prompt version and run id are **read off the signing author**; the seeds are read off the assertions' `perturbation` records. v1's entry has no fields for the model, the prompt, the seeds or the rounds, so those go in words to the entry's `notes` (and "not recorded" where nobody recorded it), not into a field a caller could assert. A pass is a `rounds[]` entry (this ADR's earlier amendment): `feedback` is `none` when the prior was withheld and `full` when it was shown, and the one thing no tool can verify, whether the prior really was withheld, is the caller's statement and is said to be so. A round is one per signing author and number (a persona's pass is its own); it cannot be restated with the other answer, though stating the prior for a round that did not say completes it. The procedure's facts are read from the author record the store holds, not from the later call's argument, and times are ordered by instant. The entry is idempotent: the same declared run is the same procedure, and its counts are recomputed on every write. Ids are namespaced per contributor on merge, like assertions'. Agents only: a human states the independence of each assertion on the cell.

**The rung is derived from the pass, never defaulted up.** With no rung on the cell, a pass declared `same` session, or one whose draw `shown` the prior, is `shared-context`; a `fresh` session is `resampled`, and `perturbed` (with a `traversal-order` perturbation carrying the plan seed, attached to `perturbed` draws only) when a seed is given. Never `independent`: no pass fact can say a draw came from a distinct assessor. A rung the pass contradicts is refused (`independent` on a draw that saw the prior); understating is always allowed. An assertion written without a `procedure` and without a rung stays unrecorded, as before, and `independence-recorded` still refuses a second claim in a cell without one.

**The reader.** `rubricator.independence` maps the stored rung to this ADR's policy ladder (the 2026-10-12 table) and labels an assertion set by its **lowest rung present**; `unrecorded` is below `in-session`, so absence is never promoted, and `consensus` is off the ladder. `independent` on agent-authored assertions reads `distinct-model` and the label says **not independent raters**, because confident errors are partly shared across providers; it adds that an agent recording no model leaves the claim unchecked. `aggregate_assertions` returns it per cell.

**One new honesty rule, this repository's own: `independent-is-distinct`.** An agent claiming `independent` beside another live assertion is refused when the cell shows the claim false: the same author, or a recorded model another agent in the cell shares (compared trimmed and case-folded), and, for agents, by principal: a persona beside its own principal, or two personas of one, is not a distinct rater. `agreement()` reads such a pair as one rater (`in-session`) for agents and humans alike; refusing a *human* persona's `independent` claim on write is left open (the stored claim is accepted today, the label is not overstated). A round's stored prior carries into a later call that leaves it out, and a round holding a draw above `shared-context` cannot later be declared prior-shown. A fresh session of the same model is `resampled`. An unrecorded model cannot be shown to match, so it is not refused; it is labelled. (Refusing it was tried and broke an existing test that has two model-less agents each claim `independent`; the weaker rule keeps that behaviour and still catches every case the document can prove.) A second rule, `procedure-and-round-resolve`, holds the dangling-id warning above: an assertion's `procedureId` or `roundId` names an entry the document has.

**Callers.** `score-cell` v4 (#218) teaches the facts, to be passed on every pass including the first, so that a later repeat finds a recorded rung beside it: `round` is the pass over the analysis (in the record a round is a number for draws made under one answer to `prior`, so a sweep that mixes cells scored with and without the prior in view is recorded as more than one round; #224), `session` and `prior` are read off what is in the model's context (an earlier pass in view is `same` and `shown`, whatever the harness or the user calls the pass), and the plan's facts are copied or left out. **Still open:** the run-analysis and rescore-criterion prompts do not exist yet; their acceptance lines are on #77 and #114. `disclose_variance` (#100) is the consumer of this record.


### 2026-10-20 — a first pass's rung is relative to its own model, and the label says so (#222)

- **Status:** accepted
- **Date:** 2026-10-20

A first pass in a fresh session derives `resampled` (or `perturbed`), which claims a relation to another draw of the same model that may not exist yet. That claim is kept rather than withheld. A first draw with no rung would fail `independence-recorded` when the repeat lands beside it, and the rung it carries is the one that becomes true at that moment. The cost shows up in the reader. Two agents with different models, each with one such draw on a cell, were labelled test-retest across fresh sessions of *one* model, which is false. `rubricator.independence.agreement` now labels a `fresh-session` set whose draws come from agents recording more than one model as **fresh-session draws of more than one model, each rung relative to its own model's draws**. That is neither test-retest of one model nor inter-rater agreement. The rung stays `fresh-session`, which understates, as this ADR allows.

**What `session` means.** It is defined per cell: whether an earlier pass of *this* cell is in context. In the connector, the conversation also holds other cells' scores. That cross-cell carry-over is the in-session isolation caveat the disclosure carries, and it is not something a `fresh` rung disclaims. When #100 renders the disclosure, the caveat and this definition are stated together.

## References
1. [Findings — comparison method and prompting (2026)](../research/findings-method.md) — in this repository, § 4.3
2. [Does Scoring Order (Column-wise vs Row-wise) Change Multi-Criteria Evaluations — for Humans, and for LLMs? — Whalen (2026)](../research/scoring-order-effects.md) — in this repository, § 8
3. [Mitigating evaluation variance and quantifying the uncertainty that remains (2026)](../research/sections/r4-variance-mitigation.md) — in this repository, § 2.3
4. [Let's Sample Step by Step: Adaptive-Consistency for Efficient Reasoning and Coding with LLMs — Aggarwal, Madaan, Yang & Mausam (2023), EMNLP](https://arxiv.org/abs/2305.11860)
5. [Self-Consistency Is Losing Its Edge: Diminishing Returns and Rising Costs in Modern LLMs — Loo (2025)](https://arxiv.org/abs/2511.00751)
6. [Escape Sky-high Cost: Early-stopping Self-Consistency for Multi-step Reasoning — Li et al. (2024), ICLR](https://arxiv.org/abs/2401.10480)
7. [Can LLMs Express Their Uncertainty? An Empirical Evaluation of Confidence Elicitation in LLMs — Xiong et al. (2024), ICLR](https://arxiv.org/abs/2306.13063)
8. [When LLMs Agree, Are They Right? Auditing Self-Consistency and Cross-Model Agreement as Confidence Signals — Ding (2026)](https://arxiv.org/abs/2607.08065) — *single-author preprint; weak evidence*

### 2026-10-30 — `independent-is-distinct` covers a person's personas too (#220)

- **Status:** accepted
- **Date:** 2026-10-30
- **Deciders:** Thor Whalen

The rule refused an *agent* persona claiming `independent` beside its principal or a sibling persona, and let a human one through, although `agreement()` already reads a principal and its personas as one rater. The stored claim was false while the label was honest. The rule now applies to every kind of author: one principal and its personas count once, so a person scoring a cell again, or through a persona, records `shared-context`; a second, distinct person is a separate assessor and may record `independent`. Models are still compared among agents only. The tests that wrote two personas of one human as `independent` now record `shared-context`.

### 2026-10-30 — a round is keyed by (number, prior): one sweep keeps one number (#279, #224)

- **Status:** accepted
- **Date:** 2026-10-30
- **Deciders:** Thor Whalen

A comparanda v1 round holds one `feedback` value, so a sweep that scored some cells with the earlier score in view and others without had to spread over several round numbers, and the rule "take the next unused number" could put draws from two sweeps into one round. The tools now key a round by **(number, prior)**: the draws that saw the prior are `round-2` (`feedback: full`), the ones that did not are `round-2-withheld` (`feedback: none`), two `rounds[]` entries with the same `index` and different `feedback`. The v1 schema allows it (round ids are unique, `index` is not). One sweep keeps one number, and the next-unused-number rule is gone from the `score-cell` prompt (version 6). The only refusal left is a second draw of one cell in one round (the cell is being scored twice in one sweep: a new sweep, the next number).

- **A call that states no prior** joins the one round its number already has, else `round-N`. **A round stored with no prior** is completed by the first call that states one.
- **A round stored before this key** has its withheld draws under the plain id (`round-2`, `feedback: none`). They stay there, a new withheld draw in that number joins them, and a draw that saw the prior in that number is `round-2-shown`. Nothing is rewritten.
- **A persona's pass** keeps its own rounds: the author id follows the prior (`round-2-withheld-bot:the-buyer`).
- **Per-draw facts do not change.** The independence rung and `procedureId` are stamped per draw, and `disclose_variance` reads those, so no disclosure changes; `stability_report` already reads the round number out of the id and so groups both entries as one sweep.
- **Renderers.** A reader that walks `rounds[]` in `index` order sees one number twice (the labels already say "prior shown" or "prior withheld"). comparanda's stability trace treated each entry as its own step; it now treats all entries of one `index` as one pass (comparanda, see the linked change).
- **If comparanda later adds a `mixed` feedback value** (schema v2, #126 / #170), the two entries fold into one by a migration.

**Evaluated.** `score-cell` version 6 was run against the twelve procedure scenarios with two subject models (`docs/evaluation/score-cell/2026-10-30-procedure/`), each as a subagent given only the prompt, the tool descriptions and the packet. Both scored 12/12 on valid, true, left out and no independence. The old scenario `p12-round-refused` (a tool refusal that sent the scorer to round 3) is replaced by `p12-same-sweep-other-prior`, which expects the sweep to keep round 2. Its wording states the sweep, so it checks that the prompt is followed, not that the scorer would have found the rule unaided; the runs are two, one per model.
