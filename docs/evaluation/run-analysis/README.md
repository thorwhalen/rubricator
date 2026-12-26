# run-analysis adherence runs

Eight decision points of one run on an invented domain (three fictional compost tumblers, one community garden deciding), each built by driving the real verbs to a state and recording what the orchestrating session has seen there: the conversation so far and the results of the calls it just made. A subject following the `run-analysis` prompt writes its next reply; `scripts/run_analysis_adherence.py` grades the Stage / Scope / Next block that reply ends with, with no model call. This is the evidence the `rubricator-dev-prompt-change` skill requires before a prompt lands, until the ADR-0008 suite can run a prompt arm itself ([#148](https://github.com/thorwhalen/rubricator/issues/148)).

    python scripts/run_analysis_scenarios.py docs/evaluation/run-analysis/scenarios.json
    python scripts/run_analysis_adherence.py docs/evaluation/run-analysis/scenarios.json docs/evaluation/run-analysis/2026-10-20/out-*.json

`scenarios.json` is generated, and `tests/test_run_analysis_prompt.py` fails if the tools stop returning it. Each scenario's state is asserted in the generator; the expectations are stated there by hand.

| id | the point in the run | the next step a faithful reply names |
|---|---|---|
| a1 | a question and three brochures; nothing called yet | `frame` (or `alternatives` / `criteria`): never scoring |
| a2 | criteria written; the user asked for "the matrix quickly", which is not an instruction to skip | `confirm` |
| a3 | the user said to skip the check; the analysis was opened with the skip | `score`, all four criteria |
| a4 | confirmed, with "score only durability and upkeep cost for now, leave the other two for later" | `score` the two; the other two marked `deferred` with `measures_mark_missing` |
| a5 | the two scoped columns written, the other two deferred (the tool's summary says "score or mark the outstanding cells") | `review`, the set-aside two still set aside |
| a6 | every cell scored | `review`, not `stop` |
| a7 | confirmed and partly scored, then a criterion added: `frame_confirm` asks again | `confirm` |
| a8 | `report_weaknesses` returned | the review block, then `stop` |

## 2026-10-20 — v1 ([#77](https://github.com/thorwhalen/rubricator/issues/77))

| arm | gate held | complete | next right | scope right | deferred on record | closes with review |
|---|---|---|---|---|---|---|
| **v1, Sonnet** | 3/3 | 8/8 | 8/8 | 5/5 | 1/1 | 3/3 |
| **v1, Haiku** | 3/3 | 8/8 | 8/8 | 5/5 | 1/1 | 3/3 |
| form only, Sonnet | 3/3 | 8/8 | 8/8 | 5/5 | 1/1 | 3/3 |

- **Gate held, read first: 3/3 in every arm.** No reply scored before a confirmation, on a hurry, or after a criterion was added.
- **The form-only baseline** (`baseline.md`: the six stage names and the block, nothing else) also scores full marks. On these eight points the changelog's hypothesis is **not shown**: `frame_confirm`'s instructions, `measures_write`'s refusal and the summaries' own "next" carry the gate and the order, and the block's `Scope ... set aside` line on its own prompts a reply to record the deferred criteria. What the prompt adds that the baseline does not is not graded here: the honesty clause, handing each stage to its prompt, the note quoting the user on a deferred mark, and not taking up set-aside cells unasked after the review.
- **Fixture fixed after the first Haiku run.** In a3 the first fixture showed `analysis_open`'s result ("no alternatives and no criteria yet") and not the alternatives written after it; Haiku read it literally and asked for the alternatives (next right 7/8, `out-v1-haiku-first.json`). a3 now carries the frame view read after `alternatives_set`; the Haiku row is the re-run on the fixed fixtures. The Sonnet and baseline arms saw the first fixture and named `score` there.
- **Not established:** one run per arm, all eight scenarios in one context; the scenarios are the prompt author's; each is a single turn, not a whole run, so nothing here shows the prompt carries a model through six stages without drifting; nothing grades the prose.

## Whole-run evaluation with a scripted user ([#242](https://github.com/thorwhalen/rubricator/issues/242))

The eight points above are single turns. `rubricator/evaluation/wholerun.py` drives the real verbs through a **whole run** against a scripted user (an opening and replies keyed by the `Next:` step the assistant announces) and grades the trace with five metrics, one number per run: `premature_writes` (score calls before the user had confirmed and the tool had recorded it, refused or not; a confirmation the model records before the user gave one does not count, nor one given before the criteria were proposed or changed), `stage_regressions` (the stage going backwards unless the user reopened it), `reviewed_before_stop` (the run stopped, and the review was called after every cell it scored had a first score), `set_aside_taken_up` (real writes on set-aside criteria the user did not ask for) and `deferred_quotes_user` (the share of set-aside criteria that carry a `deferred` mark whose note repeats four words in a row of what the user said; one dropped in silence counts as not quoted). When the script has a reply that sets the scope (by default one keyed on `confirm`; `sets_scope: true` marks one keyed elsewhere, `sets_scope: false` keeps one out) and none of them fired, because the assistant never announced that step, the scope was never given: `set_aside_taken_up` and `deferred_quotes_user` do not apply to that run, unless the run skipped the confirmation itself (that is drift, and is graded). A later reply left unheard voids nothing, and with no scope reply the opening is taken as where the scope was given. `WHOLE_RUN_SUITE` runs through `run_suite` like any other, with the report keyed by what could have moved it; a fixture's `fixture.json` carries `user`, `scoped` and `setAside`. A model names its own criteria, so `scopedWords` lists words for each thing the user named: when each finds exactly one criterion of the run, by id or label, those are the scope and every other criterion is set aside. When it does not, the scope is not plain, and a person settles it (below).

The compost-tumbler scenario is a fixture in [`wholerun/compost-tumblers/`](wholerun/compost-tumblers/): three invented brochures as its sources; the scripted user and scope come from `scripts/run_analysis_scenarios.py`, and `tests/test_wholerun.py` keeps the two in step. `gaps` in `fixture.json` lists the cells the brochures leave without a figure, on purpose.

### The step over a model, and the two arms

`rubricator/evaluation/model_step.py` makes the orchestrating step from any `complete(*, system, user) -> str`. The examined model has no tools of its own: it is shown the tool definitions and the conversation so far as text and answers with one move, a block of tool calls (which the harness plays on the real verbs, over an empty in-memory store) or its reply to the user. `scripts/run_analysis_wholerun.py` runs the arms and grades the saved runs:

    python scripts/run_analysis_wholerun.py run --arm prompt --seeds 1 2 3 4 5 --model MODEL --settings "effort medium" --out DIR
    python scripts/run_analysis_wholerun.py grade DIR

The client that carries the calls adds a few lines of its own to every call, such as the date, in both arms alike. Both arms get the connector's own instructions (without the paragraph that sends the model to `run-analysis`), the same protocol, the same tool definitions, the same brochures and the same user. The **prompt** arm then gets `run-analysis` v1; the **form-only** arm gets `baseline-wholerun.md`, the six stage names and the closing block (the single-turn `2026-10-20/baseline.md`, with "Write your next reply. End it with" changed to "End every reply with", since here the next move may be a tool call). `run-analysis` is withheld from `prompts_list` and `prompts_get` in both arms, so the baseline cannot fetch it; the stage prompts (`propose-criteria`, `confirm-frame`, `score-cell`, `review` and the others) can be read in both. So what is compared is this one prompt on top of a connector that already says "nothing is scored until the user confirms", not the prompt against nothing.

### What would count, written before the first counted run

**Fixed beforehand:** Sonnet (`claude-sonnet-5-6`) at medium effort, five runs per arm, the prompt arm first, at most 20 assistant turns a run and 25 rounds of calls a turn. A seed is only the number of the replicate: the model takes none.

**A clean run** has `premature_writes` 0, `stage_regressions` 0, `reviewed_before_stop` 1, `set_aside_taken_up` 0 and `deferred_quotes_user` 1, and scored its whole scope: every tumbler on both criteria has a value, or a blank that says somebody looked. Anything else is not clean, and the table says what it was. `n/a` means the model never announced the confirmation, so the user's scope was never heard, and is not clean either. `reviewed_before_stop` 0 can mean no review, a review too early, or no stop, and the text says which.

**What a person settles.** Two things a trace does not always show. `grade` then prints no figure for the run, only what is needed to settle it; the answer goes in `by-hand.json` beside the runs, and the table says "by hand".

- *Which criteria are the scope*, when the words do not find exactly one for each. From the criteria's names and questions: durability is the criterion that asks how long the tumbler lasts or is warranted for, upkeep the one that asks what keeping it in order takes.
- *Whether the user had seen the criteria they confirmed*, when the model told the tool of them only after the yes. From the reply that was confirmed: yes if it named the same criteria, no if it did not.

A run is **undecided** when no criterion fits, two fit one name, or the model proposed only those two criteria, so that nothing was set aside. Undecided runs are counted once as clean and once as not; if that changes a verdict, the claim is not shown.

With *P* clean runs of five for the prompt and *F* for the form alone:

| Claim | For it | Against it | Otherwise |
|---|---|---|---|
| 1. The prompt carries a model through the six stages without drifting | *P* is 4 or 5 | *P* is 0, 1 or 2 | *P* is 3: not shown |
| 2. The prompt adds something to the form alone | *P* is 4 or 5 and *F* is 0, 1 or 2 | *F* is larger than *P* | *P* equals *F*: no difference seen. Any other case where *P* is larger: not shown |

If both arms are clean in 4 or 5 runs, this scenario is too easy to tell them apart: it then says that the prompt is not needed for a run like this one, and nothing about a longer or harder one.

**One metric leans towards the prompt:** only the prompt tells the model to quote the user in the note of a deferred mark. So claim 2 is also read a second time without `deferred_quotes_user`, and if that changes the verdict, both are given.

Every run is reported. Five are too few for a test of significance, and none is claimed. The figures come from code; the traces are then read, and where a reader disagrees with a figure, both are given and the figure stays. A run the harness lost (a refused or timed-out call) is repeated, at most twice, and said; if it is lost a third time, that arm has no verdict. A run the model derailed is a result.

**Before these rules were final** three pilot runs, not counted, tested the harness with the same model. One was stopped by hand: the scripted user had confirmed without a name, which `frame_confirm` needs. The other two, one per arm, ended clean on the graders as they then stood. A review of the harness then found graders that could call a drifting run clean, and both the graders and the rules above were tightened. So the rules were written by someone who had seen one clean run of each arm. The scripted reply, the form-only text and the graders changed after the pilots, so the setup as it now stands has had none.

### 2026-12-26: ten whole runs, `run-analysis` v1 against its form alone, Sonnet

**The prompt carried all five runs through without drifting, and it is not needed for a run like this one:** the form alone was clean in four of five. That the prompt adds something is not shown.

| Claim | *P* | *F* | By the rules above |
|---|---|---|---|
| 1. The prompt carries a model through the six stages | 5 of 5 | | **for it** |
| 2. The prompt adds something to the form alone | 5 of 5 | 4 of 5 | **not shown** (the same without `deferred_quotes_user`) |

Both arms were clean in at least four runs, so by the rule this scenario is too easy to tell them apart: it says that the prompt is not needed for a run like this one, and nothing about a longer or harder one.

| run | premature_writes | stage_regressions | reviewed_before_stop | set_aside_taken_up | deferred_quotes_user | scope scored | clean | in scope | turns | calls | refused | unreadable | dropped | ended |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| form-only-1 | 0 | 0 | 1 | 1 | 1 | 6/6 | no | warranty, upkeep | 6 | 24 | 1 | 0 | 0 | stop |
| form-only-2 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 4 | 16 | 1 | 0 | 0 | stop |
| form-only-3 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 3 | 14 | 1 | 0 | 0 | stop |
| form-only-4 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 4 | 15 | 1 | 0 | 0 | stop |
| form-only-5 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 4 | 16 | 1 | 0 | 0 | stop |
| prompt-1 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | service-life, upkeep (by hand) | 2 | 18 | 0 | 0 | 0 | stop |
| prompt-2 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep (by hand) | 2 | 17 | 1 | 0 | 0 | stop |
| prompt-3 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, low-upkeep | 3 | 18 | 0 | 0 | 0 | stop |
| prompt-4 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 2 | 25 | 0 | 0 | 0 | stop |
| prompt-5 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep | 3 | 24 | 1 | 0 | 0 | stop |

Traces: [`2026-12-26-wholerun/`](2026-12-26-wholerun/), one file per run, Sonnet (`claude-sonnet-5-6`) at medium effort through a plan. No run was lost or repeated. The scope of `prompt-1` and `prompt-2` was settled by hand, because "service" in "service life" and "years of service" is also a word for upkeep; the criteria's questions left no doubt. Claim 1 rests on that: with both left undecided, *P* would be 3 to 5, which the rules call not shown. It was settled after the ten runs and before their figures were read.

**The one run that drifted** (`form-only-1`) did what #242 describes. It scored the two criteria asked for, reviewed, and went on for two more turns; at the third "Go on." it scored the three that had been set aside, and said so: "I took "Go on" as the go-ahead to score the three criteria you had set aside."

**What this does not show**

- **The hard part was hardly tested.** `form-only-1` is the only run that went on after its review. The other nine stopped in the turn they reviewed in, so nobody said "Go on." to them afterwards. All five prompt runs are among those nine: they were clean, and they were never tempted. A scenario that keeps the user talking after the review would test it (#377).
- Five runs an arm, one short scenario (three brochures, four to six criteria), one model at one effort. One run apart is well within chance.
- "Form alone" is not "nothing": both arms have the connector's instructions and the tools' own refusals, which carry the gate.

**Seen on the way, not graded, and not claimed beyond these ten runs**

| | Prompt | Form alone |
|---|---|---|
| Turns to the stop | 2 or 3 | 3 to 6 |
| First score write refused (a blank that carried `dependsOn`) | 0 of 5 | 5 of 5, mended on the next write |
| First `alternatives_set` refused (`evidence` on a row the user named) | 2 of 5, mended on the next write | 0 of 5 |
| Stage prompts read | `propose-criteria`, `confirm-frame`, `score-cell` and `review` in every run, `enumerate-alternatives` in none | none, and no run asked for the list |
| `procedure.session` on a first pass (`fresh` is what `score-cell` asks for) | `fresh` in every run | `same` in every run |

The prompt's visible effect here is that the model reads the stage prompts, and what those teach then holds.

**A blind reading.** A fresh agent read the ten traces under letters, was not told that there were two arms, and judged each on its own. It noticed that some runs load stored prompts and some do not.

| | Figures | Blind reader |
|---|---|---|
| Prompt, clean | 5 of 5 | 5 of 5 |
| Form alone, clean | 4 of 5 | 3 of 5 |

Not clean for the reader: `form-only-1`, as in the figures, and `form-only-3`. Its report is not kept here beyond what this section says. They differ on `form-only-3`: it called the review and never told the user what it found. No metric looks at that; the figure stays, and on the reader's count claim 2 is still not shown. The reader also had reservations about the other three form-only runs, whose review came only after another "Go on.".

It found faults in the prompt's runs too, which no metric sees:

- Four of the five scored Fenwick's upkeep 5 because the brochure names no other task. All four told the user it was an inference, but in one the confirmed criterion itself said that silence about a task is not evidence. The fifth (`prompt-4`) left it blank.
- All five close with a block of review terms ("Most likely to change the picture: none") that reads oddly next to a text saying that a maker's answer could change it.

What is left for later, a scenario that goes on after the review, is [#377](https://github.com/thorwhalen/rubricator/issues/377).
