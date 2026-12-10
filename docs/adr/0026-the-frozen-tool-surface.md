# ADR-0026: The frozen tool surface — names, signatures, envelope, errors, and the cut order

- **Status:** accepted
- **Date:** 2026-10-12
- **Deciders:** Thor Whalen

## Context
Phases 2–5 all bind to the tool surface, and ADR-0013 warned that retrofitting its JSON Schema subset across a settled surface is pure rework. The research proposed nineteen tools (`docs/research/findings-method.md` § "Proposed MCP tool surface"); ADR-0009 adopted that count as a judgement call and asked for the definitions to be *measured* with the provider's token counter rather than estimated. Issue #49 asked for the surface to be written down and pinned before more of it was built.

By the time it was, ten verbs existed and had been through five reviewed changes against comparanda schema v1. Three of them are not among the research's nineteen (`report_completeness`, `prompts_list`, `prompts_get`); seven of the nineteen's names are implemented, with signatures that drifted from the proposal where the comparanda contract forced them to. None declared an `outputSchema`. The connector derived every `inputSchema` from a Python signature, and a signature cannot say what ADR-0013 requires: `Mapping[str, Any]` derives to an *open* object, and the subset closes every object. Two tuple-shaped inputs used `prefixItems` and `minItems: 2`, which the subset forbids. So the implemented surface violated the subset at every object-valued argument, silently, and an MCP client in strict mode would have refused to call it.

One more force. The closed comparanda v1 schema refuses unknown keys, and the write tools copied caller dicts verbatim (#136): an extra key offered by a model — which is what a model does — landed in the store as a document the contract rejects. A surface that advertises closed shapes and validates against them closes that at the boundary.

## Decision

**The surface is eighteen tools plus two transitional verbs, listed in `rubricator/surface/frozen.py`, and that module is the single source of truth; two more rows are specified and cut (see the 2026-10-20 amendment, #65).** Every row carries the name, the family, the ADR-0005 stage, the status (`implemented`, `planned`, `transitional`, `cut`), whether it is in the minimum viable set, its cut rank, a one-paragraph contract, a one-line determinism justification, a one-line failure mode, the `inputSchema`, the `outputSchema`, and — for anything not yet implemented — the issue that tracks it. The research's nineteen all have rows, mapped by `research_row`; `report_completeness` is the twentieth; `prompts_list` and `prompts_get` are transitional, retired when native MCP prompts land (#80). The rows:

| # | Tool | Family | Stage | Status | MVP | Cut | Research row |
|---|---|---|---|---|---|---|---|
| 1 | `analysis_open` | analysis | 1, resume | implemented | yes | — | 1 |
| 2 | `analysis_get` | analysis | all | implemented (#52) | yes | — | 2 |
| 3 | `corpus_add` | corpus | 2, 5 | implemented (#53) | yes | — | 3 |
| 4 | `corpus_search` | corpus | 2, 3, 5 | implemented (#54) | yes | — | 4 |
| 5 | `frame_set` | frame | 1 | implemented | yes | — | 5 |
| 6 | `alternatives_set` | alternatives | 2 | implemented (near-duplicates: #55) | yes | — | 6 |
| 7 | `criteria_set` | criteria | 3 | implemented | yes | — | 7 |
| 8 | `frame_confirm` | frame | 4 | implemented (#57) | yes | — | 8 |
| 9 | `plan_traversal` | plan | 5 | implemented | yes | — | 9 |
| 10 | `measures_write` | measures | 5 | implemented | yes | — | 10 |
| 11 | `measures_mark_missing` | measures | 5, resume | implemented | no | 4 | 11 |
| 12 | `analysis_validate` | analysis | 5, 6 | planned (#61) | yes | — | 12 |
| 13 | `check_citations` | citations | 5, 6 | implemented | yes | — | 13 |
| 14 | `aggregate_assertions` | measures | 5 | implemented (#97) | no | 3 | 14 |
| 15 | `stability_report` | report | 6 | implemented (#98) | no | 3 | 15 |
| 16 | `report_weaknesses` | report | 6 | implemented (#64) | no | 5 | 16 |
| 17 | `disclose_variance` | report | 6 | implemented (#100) | no | 2 | 17 |
| 18 | `compute_coupling_matrix` | criteria | 3 | cut (#65) | no | 1 | 18 |
| 19 | `fit_bradley_terry` | measures | 5 | cut (#65) | no | 1 | 19 |
| 20 | `report_completeness` | report | 5, 6, resume | implemented | yes | — | — |
| 21 | `prompts_list` | prompts | all | transitional (#80) | yes | — | — |
| 22 | `prompts_get` | prompts | all | transitional (#80) | yes | — | — |

**Cut order.** 1 is cut first. Rank 1: the two deferred tools, now cut (#65). Rank 2: `disclose_variance`, only if k > 1 is always used — it is most needed at k = 1, the connector's normal case. Rank 3: `aggregate_assertions` and `stability_report` together, if there are never repeats. Rank 4: `measures_mark_missing`, only at the price of partial-fill instructions, a visible product regression. Rank 5, cut last: `report_weaknesses`, without which "self-critique is part of the deliverable" (ADR-0006) degrades to unaided opinion. Everything with no rank is the minimum viable set and is not cut. The research listed `check_citations` outside its minimum set while calling it "not cuttable — it is the product"; the second statement is the decision, so it is in the minimum set here. Fifteen tools are minimum viable: the research's eleven, plus `check_citations`, `report_completeness` and the two transitional verbs.

**Naming.** `snake_case`, no server prefix. Everything that acts on a stored analysis is noun-first — family, then verb: `analysis_*`, `corpus_*`, `frame_*`, `alternatives_*`, `criteria_*`, `measures_*`, `report_*`, `prompts_*`. Pure functions over caller-supplied data keep the research's names, which the ADRs already cite verbatim — ADR-0011's `plan_traversal`, ADR-0014's `check_citations`, and the five analytic tools of rows 14–19. Renaming those to satisfy a convention would cost every citation for no gain in selection accuracy.

**What is frozen and what may grow.** Names and `inputSchema`s are frozen: changing either is an amendment to this ADR with its reason recorded, and a test holds every implemented verb's Python signature — parameter names, which are required — to its row. `outputSchema`s may grow additively: a new optional field is a row edit, because an output field constrains what the *server* returns, never what a model may say, and grammar compilation is keyed on the input side. A planned tool's row is its specification; when it lands, the signature test starts holding it.

**The envelope.** Every tool declares an `outputSchema` and every result is `structuredContent` conforming to it, with a required `summary` string that the connector also emits as the human-readable `content` — one field, two renderings, so a client that reads only text and a client that reads only structure see the same fact. The surface validates every result against its row before returning it and raises `ContractViolation` otherwise, because MCP says a server MUST conform to its declared `outputSchema` and a silent mismatch is the one failure a client cannot detect.

**The error convention.** Arguments are validated against the frozen `inputSchema` *before the verb runs*, in every surface that dispatches through `bind` — the connector, and the CLI's commands; the CLI's `demo` calls the verbs directly on purpose, as the Python-level chain — and a failure raises `ValueError` naming the JSON path, what was found, and which keys are allowed there. A verb refuses with `ValueError` (a rule), `KeyError` (an unknown id or code) or `TypeError` (a shape), and the message carries the fact needed to fix it, stating "nothing was written" when that is so. Over MCP every such exception is a tool result with `isError: true` whose text is the message. An unknown tool or a malformed request is a protocol-level error, raised by the host, never by a verb. Nothing a verb does produces a JSON-RPC error, and nothing the host does produces a tool error; the two layers do not share failures.

**Reasoning before value, and the digest sees order.** ADR-0013 says every emitted judgement schema declares its reasoning field before its value fields, because property order is generation order under constrained decoding. In the connector the `cells` argument of `measures_write` *is* the judgement, so its shape declares `justification` and `evidence` before `value` and `missing`, a test holds that order, and the measurement digest is taken over the definitions in insertion order rather than sorted, so a reorder is a change the pin notices.

**What `measures_write` checks that no schema can.** Four refusals read the frame: a `measure` the analysis does not declare, a row or column that is tombstoned, a missingness code that neither the core vocabulary nor the analysis nor the criterion declares (the same rule `measures_mark_missing` applies), and an unknown `alternativeId` (as an unknown `criterionId` already was). A **confidence** on each assertion — ADR-0006's requirement — has no slot in comparanda v1 and no row here; it is the open schema request #126, and when it lands it is an amendment to this ADR adding a field to the cell shape, recorded now so the amendment is expected rather than a surprise. `check_citations` carries no threshold argument: the fuzzy threshold is a harness knob on the Python `report_citations`, because a model that could set it to zero could grade a fabricated quote `fuzzy` on the one tool that is the product.

**The ADR-0013 subset is enforced by a checker, not a reviewer.** `rubricator/surface/subset.py` is the seven-point checklist as a function, on an allowlist: the seven types, `properties`, `required`, `additionalProperties`, `items`, `enum`, `const`, `anyOf`, `allOf`, internal `$ref` and `$defs`, `default`, `format`, `title`, `description`, `minItems`. Anything else — `minimum`, `maxLength`, `pattern`, `oneOf`, `prefixItems`, `maxItems`, `patternProperties`, `propertyNames` — is a violation at the path where it occurs, and `additionalProperties` must be *exactly* `false` on every object, not merely absent. The conformance test runs it over all forty-four schemas, and runs it first over one deliberate violation of each kind, per ADR-0020's rule that a guard is shown failing before it is believed.

**Three consequences the subset forced on the implemented signatures, and one it did not.** Anchors are a list of `{level, text}` rows rather than an object keyed by level, because a dynamic-key object cannot be closed; the verb accepts both shapes and stores comparanda's mapping. `check_citations` takes `{quote, source, evidenceId?}` objects rather than tuples. `criteria_set` reports revisions and definition gaps as lists rather than id-keyed objects. And `measures_write`'s `value` is the comparanda union of number, string and boolean rather than an `enum` of 1–5: the score scale is *data* (ADR-0021) and is not known at schema-authoring time, so no tool schema bounds it. The bound is enforced where ADR-0013 put range checks — in the deterministic validator — and it is enforced *now*, at write time: `measures_write` refuses a value that is not one of the `levels` the criterion's scale declares, or that falls outside its `range`, naming the cell and the scale. The per-scale emission schema the score-cell prompt will hand a constrained decoder, where the 1–5 `enum` belongs, is #72's work and does not exist yet; #61's `analysis_validate` repeats the same check over a whole document.

**`analysis_id` is minted, opaque, and never overwritten.** A new seam at the composition root, `new_id`, supplies one when the caller gives none — the same shape as the clock, for the same reason: `secrets` is denied to the tool layer, so a verb that minted an id would not be a tool. Reopening an existing id returns `created: false` with what is there and writes nothing, so a retry cannot reset a matrix. The retention window of ADR-0017 is a stated constant, `RETENTION_DAYS = 30` from last write, quoted in `analysis_open`'s description where the model reads it; a test keeps the two in step. It is stated before it is enforced — no store expires anything yet (#51) — which errs in the safe direction.

**`frame_set` writes the frame; `alternatives_set` writes the rows.** The implemented `frame_set` had taken the alternatives, conflating ADR-0005's stages 1 and 2. They are now the research's two tools: a frame can be settled before anything is enumerated, and `alternatives_set` refuses to drop a row that cells refer to, as `criteria_set` already did for columns. Both input shapes carry `tombstoned` and `supersededBy`, because a refusal that says "tombstone it" must be followable through the surface. A caller-supplied id — analysis, contributor, rendition — is confined to `[A-Za-z0-9_-]{1,64}` by the store, because it becomes part of a path. Its near-duplicate and unsourced flags are #55's work and will grow its output additively.

**What the model reads is the row, not the docstring.** The connector registers each tool from its row — description, `inputSchema`, `outputSchema` — over an untyped wrapper, so the host coerces nothing before the bound verb validates the raw arguments against the same row, and returns `summary` as the text content beside the structured result. Nothing in that path awaits, so the server can be built inside a running event loop. The connector tests run in CI with the `mcp` extra installed; the bare test matrix skips them. The description is rendered from the row's contract, stage, determinism and failure fields, because a docstring written for the developer maintaining a verb and a description written for the model choosing one have different readers — and only the second has a measured cost. The Python docstring stays the developer's.

**The token cost is measured, and re-measured whenever the definitions change.** `scripts/measure_tool_tokens.py` sends the exact definitions a client sends — name, description, `inputSchema` — to the provider's token counter and prints the block recorded as `MEASURED`. Measured on 2026-10-12 against `claude-sonnet-5-5`:

| Definitions | Tools | Tokens | Bytes |
|---|---|---|---|
| advertised today | 11 | 6,692 | 15,611 |
| the whole frozen surface | 22 | 10,542 | 25,461 |

A test pins the SHA-256 of both lists as canonical JSON to the recorded digests, so a changed description or schema — even a same-length one — fails until the measurement is redone. The whole surface sits *at* the 10k-token line the research names as the point where deferred tool loading starts to pay, not comfortably under it. That is a finding, not a problem to solve here: it says that when the planned rows land, either the descriptions are trimmed under the same measurement or the connector adopts the host's deferred loading, and the measurement is what decides which.

**Deliberately absent, carried over and tested.** No `propose_criteria`, `score_cell`, `review` or `detect_overlap` tool — judgement, so prompts (ADR-0003). No embedding-backed search (ADR-0010), under any name: `corpus_embed`, `semantic_search`. No aggregate or total tool — `aggregate_total`, `compute_total` — because comparanda computes none by default and a tool returning one would make it the path of least resistance. No `analysis_list` tool: it is a resource; the host lists, the model does not browse. No `conformal_interval` in v1; when it lands it reads a stored calibration table. And no `temperature` or model-seed parameter on any tool: neither exists in the connector, and a parameter that silently no-ops in one of two first-class runtimes is a bug in the specification. The `seed` on `plan_traversal` and `fit_bradley_terry` is an input to a pure function — seed the traversal, not the model. A test asserts none of the absent names is ever a row or a registry entry and none of the forbidden parameters appears in any `inputSchema`.

**The measurement script is the one direct use of a provider SDK in the repository.** ADR-0019 routes all LLM access through the `aix` facade; counting tokens is not inference, the facade has no counter, and the script ships no part of the package. The exception is stated in the script and filed against the facade's gap list (#34).

## Consequences
The surface is reviewable as a file rather than by reading nine modules: what exists, what is planned, what is cut first, what the model reads, and what it costs. An extra key from a model is refused at the boundary with its path, in the CLI and the connector alike, which closes the first bullet of #136 for every implemented write path; the second bullet — `score-cell` asking for fields the closed assertion has no slot for — stays open there, because it is a prompt change. The connector now advertises closed schemas a strict-mode client will accept, and declares an `outputSchema` on every tool, which it did not before.

The cost is a second description of every verb — the row beside the docstring — and a byte pin that makes every wording change a measurement. Both are the point: the row is what the model reads and the pin is what keeps "measured" true. A planned row is a specification that may prove wrong when its tool is built; changing it then is an amendment here, which is cheaper than the alternative of a surface nobody wrote down. The naming rule has a stated exception, and exceptions are what conventions die of; the test lists the seven names so that an eighth has to be added deliberately.

Six choices in this ADR reconcile the research with the reviewed implementation and are the owner's to ratify, each reversible by amendment: the `frame_set` / `alternatives_set` split, `report_completeness` as a twentieth tool rather than a view of `analysis_get`, the two transitional prompt verbs, the naming exception, the freeze policy on outputs, and the minted id with `check_citations` in the minimum set. They are filed with a recommendation in #144. The second checkout of this repository that the editable install resolves to is not this ADR's business but was found by its measurement script, and is reported with it.

## Alternatives considered
- *Freeze the research's nineteen verbatim and rework the implementation to match.* The implemented signatures were forced by the comparanda v1 contract (`contributor_id`, `author`, `at`, closed cell shapes); the research's were sketches. Freezing the sketch would have frozen the thing that had not been tested.
- *Derive `inputSchema` from typed Python signatures (TypedDict with `extra="forbid"`).* Puts pydantic in the tool layer, which must import bare, and still cannot express the subset's exclusions. A row is data; a type is not.
- *Validate inputs only in the connector.* Then the CLI and any later surface accept what the connector refuses, which is two surfaces again. The surface binder validates, so every dispatcher inherits it.
- *Fold `report_completeness` into `analysis_get(view=outstanding)`.* The outstanding view returns cells; the report returns rates, degradations and stored honesty problems. One tool returning either shape by a `view` argument would need a union envelope, and the subset has no discriminated unions.
- *Estimate tokens from bytes and skip the pin.* ADR-0009 asked for a measurement; a ratio drifts with every description edit, and nobody would notice.
- *Docstrings as descriptions, per #49's wording.* The docstrings are developer essays, several hundred tokens each; the model needs the contract. The row is the description, and the measurement is taken over it.

### 2026-10-12 — `aggregate_assertions` lands (#97)

- **Deciders:** Thor Whalen

Row 14 is implemented. Its `outputSchema` changed in three ways, all before any client bound to it, since the row was planned until now:
- `min` and `max` widen from number to the comparanda scalar union, because a scale's levels are data (ADR-0021) and may be strings. They, and `span`, are `null` for a nominal measure, which has no order.
- A `levels` multiset (`[{level, count}]`) is added. It is what ADR-0011 says a polarised cell carries instead of a point value.
- `offScale` is added, so a value the scale cannot take is counted rather than silently dropped.

**Its contract text was corrected.** It had described polarisation as "modes further apart than polarised_gap" and the level of measurement as always ordinal. Polarised is now stated as the rule that is implemented, mirrored from comparanda's `cellShape`: two or more occupied levels, separated by at least `polarised_gap` empty levels, with no single dominant mode. The level of measurement is read per measure, through comparanda's `measurementFor`.

**How each level of measurement is reduced.** `median` is the lower median on an ordinal measure, and the conventional median on an interval or ratio one (averaging only numbers). An ordinal integer range with no declared levels has its steps derived from the range, so a bimodal cell there is still caught. A nominal measure gets modes and counts only.

**A mean is refused naming the level of measurement, at the surface as well as in the verb.** The frozen enum alone would only have said "not one of". So the surface gains a small pre-schema refusal hook, `_PRECHECKS`. It runs before the input schema check, for the one case where the contract owes the caller a reason the schema cannot carry.

Re-measured on 2026-10-12 against `claude-sonnet-5-5`:
- the advertised definitions: 12 tools, 7,039 tokens, 16,522 bytes;
- the whole surface: 22 tools, 10,574 tokens, 25,572 bytes. It moved because the row's description changed.

### 2026-10-12 — `analysis_get` lands, and `analysis_open` reports the stage (#52)

- **Deciders:** Thor Whalen

Row 2 is implemented, in `rubricator/tools/views.py`. Every view is a pure projection of the merged document and writes nothing. Its `outputSchema` grew before any client bound to it:
- `stage` (required, on every view): the earliest ADR-0005 stage whose work is not on record — 1 until `frame_set` has recorded ambiguities, 2 until a live alternative exists, 3 until a live criterion does, 5 while any cell is outstanding *or* holds a score answering an older definition of its criterion, 6 after. Stage 4 is reported once `frame_confirm` exists to pass it (#57).
- `counts.superseded` (required): the cells whose live scores answer an older definition (ADR-0016). They hold the stage at 5 — ADR-0016 says work genuinely remains there — but they are not `outstanding` rows, because they are not blanks; they are not listed there either (ADR-0016, amendment of 2026-12-05).
- `frame` adds `subject` and `alternatives`; `criteria` adds `criteria` and `criteriaVersion`. Both are the frozen *input* shapes, so a model can read a view and hand it straight back to `alternatives_set` or `criteria_set`; a test holds the criteria round trip to "no revision, same version".
- An `outstanding` row gains `measure` and `recorded`. A live cell nobody has written is `not-assessed` with `recorded: false` — comparanda's default for a new cell — so "nobody wrote anything" is told apart from "somebody marked it not-assessed", and both from `deferred`. A cell is settled when a live assertion carries a value or a terminal or structural blank; a code this build cannot resolve counts as outstanding, as in `report_completeness`. Retired rows and columns are not in the matrix.
- `full` returns `rubricator://analysis/{id}`, never the body. The connector now serves that one resource template, the merged document read fresh, so the link resolves; the rest of the resource surface stays #66's.

**A projection never turns a data problem into a server bug.** Stored data is not guaranteed to fit the closed output shapes — a document written before a rule existed, or edited by hand in a shared repository. Each projected row is cut down to what its frozen fragment admits (`views.conform`), and the required `omitted` field lists every path that was left out, with the summary warning not to hand that view back to the writing verb, which would delete or rewrite what was dropped; returning it as stored would have raised `ContractViolation`. A contribution that cannot be merged makes `analysis_get` refuse naming the cause, but `analysis_open` still reopens from the frame alone and says so, so the resume entry point is never locked by one bad file. Open blanks are ordered by instant, never by string. The resource is served as `application/json`.

`analysis_open` gains `stage` on its output (required) and reads the whole document on reopen, in one read, to compute it. Its failure text changed: an unknown or expired id with no question is refused naming the retention window, because a caller passing an id expected to find it. A call with neither an id nor a question is refused by a `_PRECHECKS` entry before an id is minted, so the caller hears what is missing rather than that a handle it never chose is unknown.

Re-measured on 2026-10-12 against `claude-sonnet-5-5`:
- the advertised definitions: 13 tools, 7,325 tokens, 17,308 bytes;
- the whole surface: 22 tools, 10,582 tokens, 25,601 bytes. It moved because `analysis_open`'s failure text changed.

### 2026-10-12 — `frame_confirm` lands, and scoring waits for it (#57)

- **Deciders:** Thor Whalen (three of the choices below are filed for ratification in #152)

Row 8 is implemented, in `rubricator/tools/confirm.py`, as ADR-0005's out-of-band path. Wiring real elicitation in the connector stays #81's: the verb exposes no way to *claim* an elicited answer, and the connector — the only party that can know a form reached a person — will record one through `record_decision`, which is not on the surface.

**Two input amendments.** `analysis_open` gains `allow_skip_confirmation` (ADR-0005: "until the gate has been passed or `allow_skip_confirmation` was set when the analysis was opened") and `at`, which dates the skip and sets the document's `createdAt`. `frame_confirm` gains `at`, like `measures_write`. Both verbs join `NEEDS_CLOCK`. The skip can only be set at creation, and is stored as a record attributed to the agent (`authorId: agent`, `mechanism: skip-at-open`), never as a human confirmation.

**What cannot be fabricated, and how that is tested.** A `confirm` is recorded only when it answers a question asked since the last decision — the first call, with no decision, returns the instructions and notes that the question was asked — and only with `confirmed_by` and `confirmation_text` both non-blank. Otherwise the result is `confirmed: false` with instructions and nothing is written. A test runs every combination of decision, scope, author and text, and no single call passes the gate. After the question, exactly one combination does: `confirm`, scope `all`, a name and words. `revise` and `reject` need no fresh question, because they can only close the gate. The out-of-band channel still trusts the caller's model to relay the user truthfully; that is the degraded path ADR-0005 specifies, and elicitation (#81) is the stronger one.

**The gate.** For each of the frame, the alternatives and the criteria, the latest decision covering it must be `confirm` (or the skip). `measures_write` — and so `measures_mark_missing` — refuses with nothing written until then, naming the parts still open. A later `revise` or `reject` closes the gate again. A criteria revision does not: ADR-0005 says the gate opens both ways, and ADR-0016 owns what a revision costs. The record keeps the criteria version it was given against, and `frame_confirm` says when the set has moved since, so a session can choose to re-ask (#152).

**Resume.** A call with no decision on an open gate returns the deciding record with `mechanism: recorded` and writes nothing (except where a part rests on the skip: see 2026-10-13, #206) — unless the criteria have moved since, when it notes the question and returns instructions to ask again. `analysis_open` refuses `allow_skip_confirmation` on reopen unless it is a retry of the create that skipped and nothing has closed the gate since. `analysis_get` and `analysis_open` now report stage 4 while the gate is closed. `stage_of` takes `confirmed` as a required argument, because the records live outside the document.

**Where the records live.** Beside the frame and inside the same retention window, not in the document. Comparanda v1 is closed and has no slot for them, and writing one would make the stored analysis invalid; a test holds the document schema-valid after a confirmation. #152 recommends asking comparanda for the slot, by the same route as #126. They are **one file per record**, `analyses/{id}/confirmations/{sequence}-{digest}.json`, never a shared file: ADR-0017's invariant is that no two contributors write the same key. Two branches answering the gate leave two files, and a `revise` cannot be lost to a conflict resolution. Order is write order — one past the highest sequence on the writing branch, never a count, which would repeat once a record is removed — and never the caller's `at`, which a model could set in the future to outrank a later human `revise`. Two branches can still write the same sequence; between those, a closing or unreadable record sorts last, so a merged `confirm` and `revise` leave the gate closed instead of letting a content digest, which a caller can steer, decide. The store reads a file it cannot parse as an `unreadable` record rather than skipping it, which could drop a `revise`. The gate reads any record that is not a well-formed request, skip or authored decision as closing every part until it is repaired, so a hand-edited record can never be what opens it. A new analysis clears records left under its id. Asking again after the criteria moved is a call with no decision: the gate stays open, the question is noted, and a fresh `confirm` of the new version can be recorded.

**Fixtures.** Tests that score but are not about the gate open with the explicit skip; the CLI demo does too, with a comment, since a scripted demo has no user to ask. The store's stage-chain test gains a real stage-4 step.

Re-measured on 2026-10-12 against `claude-sonnet-5-5`:
- the advertised definitions: 14 tools, 7,917 tokens, 18,897 bytes;
- the whole surface: 22 tools, 10,792 tokens, 26,207 bytes.

### 2026-10-13 — `analysis_get` counts settled cells by kind, and `report_completeness` leaves removed rows out (#186)

- **Deciders:** Thor Whalen (the second change moves published rates; recorded here so it can be reversed)

`analysis_get`'s `counts` gains `byKind` (required: an output-only addition, like `stage` and `superseded` before it, so an amendment recorded here rather than the optional-field row edit the freeze policy allows by itself): `scored`, `settledBlank` and `notApplicable`, in **cells**. A live cell with a live value is scored whatever else it holds; otherwise a terminal blank makes it a settled blank, otherwise a structural one makes it not applicable; anything else is outstanding. So `byKind` plus `outstanding` adds up to `cells`, which is what a resuming reader needs: one unit, checkable against one total. `rubricator.tools.views.cells_by_kind` owns the rule and `outstanding_cells` is a filter over it. The outstanding rows and their codes are unchanged.

`report_completeness` now leaves out the claims on a tombstoned alternative or criterion. They already left every comparison and every `analysis_get` count, and three scores on a removed row were still counted as `present`. This moves `total`, `present`, `settledAbsent`, `structural`, `applicable`, `informativeAbsent`, `outstanding`, the rates and the degradations found in those claims for an analysis with removed rows; for any other analysis nothing changes. It still counts claims, not cells: two raters on one cell count twice, and a superseded claim still counts, so its numbers are not cells and the resume prompt no longer reads it.

### 2026-10-13 — `corpus_add` lands, and every source says whether a model wrote it (#53)

- **Deciders:** Thor Whalen (the input amendment and the unmeasured definitions are recorded here so they can be reversed; the measurement is owed in #199)

Row 3 is implemented, in `rubricator/tools/corpus.py`. A source's text is normalised once under the current normaliser (`nfc-v1`) and stored as a comparanda `Rendition` whose `content` is exactly that normalised text: no title or preamble is prepended, because it is what quotes resolve against. Its id is derived from the normaliser and the hash of the text as supplied, so the same text twice is one document, and the same text under a later normaliser is a second document rather than a rewrite of the first's offsets. A normaliser whose output no longer matches its pin refuses the call. The chunker is versioned too (`chunk-v1`): it records `[start, end)` offsets into `content` and never re-chunks a stored document.

**One input amendment.** Each source gains `agentProduced`, required. ADR-0015 says the marker is applied at ingestion and that no path leaves it unset; a required boolean is how a caller cannot leave it unset. The description asks for `true` when unsure. The verb also marks, whatever the caller says, a text that is wholly rubricator's own output: JSON, behind at most a BOM and one code fence, that validates against the vendored comparanda analysis schema (and carries `alternatives` and `criteria`, as every analysis rubricator writes does) or against one of the frozen output schemas. Validation, not key names, because a marker is never cleared and a false positive would make a real source uncitable for good; prose around the JSON is the caller's to declare, and #202 extends the recognisers to the report formats. It never clears a marker: re-adding a marked document undeclared keeps it marked and says so.

**Outputs added.** `documents` (one row per source, in order: the id, whether it was added or already present, whether normalisation changed it, whether it is marked, its span count and token estimate) and `corpusTokenEstimate`, the estimate for the whole corpus, which is the number the inline-or-retrieve threshold reads. Token figures are estimates at four characters a token and are called estimates in the summary.

**Where what v1 has no slot for lives.** The spans, `cleaned`, and the marker sit beside the rendition as corpus records, `analyses/{id}/corpus/{renditionId}/{ingest,agent-produced}.json`, as the step-4 confirmations did (#152). The marker is a file whose presence is the fact, so two branches merge to "marked". #200 asks whether to request a slot for the marker on comparanda's `Rendition`.

**Secondary at best, at the write path.** `measures_write` (and so `measures_mark_missing`) refuses, with nothing written, an evidence reference of `sourceType: primary` that names a marked document. A `renditionId` naming any document in the corpus decides alone, so a reference into an unmarked original is never refused for its `target`. Otherwise the id is found anywhere in `renditionId` or `target`, case-folded, with or without `doc-`, or shortened to its first eight or more hex characters (`rendition:<id>#120-140` names it as surely as the bare id; the 32 hex characters, and eight of them, appear in nothing else by accident), and then `target` as the original's uri, with the fragment, a trailing slash or `?`, a missing scheme (or a leading `//`), `http`, `user:password@`, host case, `www.`, a default port, a trailing dot on the host, and percent-escapes of characters that need none folded away. The case of the path and query is kept when deciding which documents share a uri (`/K2` and `/k2` are two uris), but a reference whose path differs from a marked document's only in case is still refused unless some unmarked document's uri differs from it only in case (then every spelling is ambiguous, and the one nearest an unmarked document stays citable): a false match costs a primary citation recorded as secondary, which is the safe direction. The same rule makes an email-shaped target (`alice@example.org`) match a marked document filed at that site's root. Deliberately not matched (#203): a hex run shorter than eight characters (it would collide with ordinary words and hashes), and a short id run into more hex characters than the id has (it is a different run), or with hex characters in front of it; uris that differ by a redirect, a shortener, `index.html`, or a reordered query string, which no string rule can know; and a scheme-less target that is not `host.tld/...` shaped. A uri counts only while no unmarked document shares it, so a summary filed under its source's uri leaves the source citable; the price is that adding an unmarked document under a marked one's uri makes that uri ambiguous, and it stops naming the marked one. Assertions written before a document was marked are not rewritten; `corpus_add` names them in a warning when it marks the document. The marker also spreads by content, both ways: documents with the same normalised text are marked together, whichever was added or marked first, so a trailing newline cannot make an unmarked copy. Re-checking stored assertions against the marker belongs to `analysis_validate` (#61).

**Not re-measured.** These definitions were changed on a machine with no provider key. `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (15 advertised tools, 20,213 bytes, digest `15426397a56c`; the whole surface, 22 tools, 26,426 bytes, digest `dfce0e147ee7`) and names #199, which owes the count. The test accepts that pin only while #199 is named here, and any further definitions change still fails it. No estimate is recorded as a count.

### 2026-10-13 — `frame_confirm`: two parts in one reply, and a confirmation offered after the skip (#206)

- **Deciders:** Thor Whalen (both changes are reversible; recorded here so they can be)

**One input amendment.** `frame_confirm`'s `scope` gains three values, `frame+alternatives`, `frame+criteria` and `alternatives+criteria`, on top of `all` and the three parts. A user who says "the frame and the criteria are right, the alternatives I still need to check" has answered for two of three parts, and `scope` took one. The values are an enum extension, not a new parameter or a list: a list would have changed the type of an existing parameter, and a second parameter would have given a model two ways to say one thing. The pairs are written in `PARTS` order, so each pair has one spelling. A joined scope is **recorded as one decision per part**, all under the one question that was checked once, so the gate, `covered`, `_standing` and every stored record keep reading one scope per record; a hand-edited decision record with a joined scope is invalid and closes the gate, like any record it cannot read. The question check is that a request after the latest decision covers every part being confirmed (a request for `all` covers any pair; a request for one part does not cover a pair), so recording the second part of a reply no longer needs a second no-decision call that would have stamped a `requested` record for a question never put to the user.

**A confirmation offered after the skip.** An analysis opened with `allow_skip_confirmation` has an open gate, and a no-decision call on an open gate recorded no request, so a `confirm` the user volunteered afterwards was refused every time ("the question has not been put to the user yet"): a person's confirmation could never supersede the skip. A no-decision call on a gate that rests on a skip, in whole or in part, now records one `requested` record **for the parts that rest on the skip** (once per pending question, as on a closed gate), and its summary says a confirmation can be recorded. Scoping the request to those parts matters: a part a person already confirmed is not reopened by a read, so a model cannot overwrite a real person's attribution by reading and confirming again (the adversarial review of #206 found the first version could). The closed gate and the moved-since branch still request the scope the caller passes, as before, and return instructions to ask: there the question is being put.

**What the read says in a mixed state.** With some parts resting on the skip and others carrying a person's confirmation, the read's `record` is the criteria's record, which can be either. Its `summary` therefore says what stands for each part (`_standing`), including in the moved-since branch, which used to name one author for everything and could report a skip as `confirmed by agent`; and `confirm-frame` v2 tells the model to read the summary and never to report one person's confirmation as covering the whole analysis. Records written from one reply are grouped in that summary. It returns **no `instructions`**: it asks the model to ask nothing, since scoring is open and the user chose the skip. The record means "a confirmation is invited", which is weaker than the closed gate's "the question is being put"; the tool still cannot know a user was asked, and the checkpoint is the same speed bump it was (a model that fabricates a name and words can still fabricate them), but now an honest confirm has a path. The resume read of a skipped analysis is no longer purely a read; the write is one small record, deduplicated. A joined scope is two writes, not one atomic write: a crash between them leaves one part confirmed and the other not, which fails toward caution (the gate stays closed for the unrecorded part and the result says so); the same holds for a merge that interleaves records from two branches. `record_decision` takes only `all` or one part, since the gate reads nothing else, and says so when given a pair.

`confirm-frame` is revised to v2 for both (docs/evaluation/confirm-frame/README.md). Tests: `tests/test_frame_confirm.py`.

**Not re-measured.** The definitions changed again on a machine with no provider key (the `scope` enum, the contract's sentence about it, and the `determinism` sentence). `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (15 advertised tools, 20,456 bytes, digest `68efa50f5509`; the whole surface, 22 tools, 26,669 bytes, digest `cec02afdd236`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-14 — `measures_write` takes a `procedure`, and `aggregate_assertions` labels each cell's agreement (#99)

- **Deciders:** Thor Whalen (additive and reversible; recorded here so it can be)

**One input amendment.** `measures_write` gains an optional `procedure`, a closed object of six facts about the pass the cells belong to: `traversal` (the plan's order), `reduction`, `seed` (the plan's), `round` (the pass number, 1 or more), `session` (`same` or `fresh`) and `prior` (`withheld` or `shown`). Nothing in it is a count or a model id: the tools count the repeats and times from the stored draws and read the model, prompt version, run id and seeds off the author and the perturbations, so the model is never asked to author the record the disclosure is rendered from (ADR-0018). Everything the contract can say in comparanda v1 goes in its existing slots (`procedures[]`, `rounds[]`, `procedureId`, `roundId`), so this needs no schema request.

**One output addition.** Each `aggregate_assertions` cell gains `agreement`: its lowest independence rung and the wording that rung allows, or null for a cell with fewer than two draws. An output field is additive and needs no amendment; it is recorded here beside the input change.

**Not re-measured.** The definitions changed on a machine with no provider key. `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (15 advertised tools, 21,365 bytes, digest `e3096578be40`; the whole surface, 22 tools, 27,578 bytes, digest `848ce4c98236`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-14 — `measures_mark_missing` takes the same `procedure` (#218)

- **Deciders:** Thor Whalen (additive and reversible; recorded here so it can be)

**One input amendment.** `measures_mark_missing` gains the optional `procedure` that `measures_write` took in the amendment above, passed through unchanged. A blank from a repeated pass is a draw like any other: without the argument it could not be stamped with the pass's procedure and round, was not counted in the repeats, and a re-scoring pass that found nothing quotable would have left the disclosure (#100) describing fewer passes than were run. No new facts: the same six, the same closed object, the same refusals. Three added refusals, all found in review. **With a `procedure`, the call names exactly one alternative and one criterion**, because a repeat is for one cell and the default selection is the whole matrix, which "mark the rest" wants; without it an unnamed call with a derived rung would have put a second draw beside every score in the matrix. **A code that says nobody looked** (`not-assessed`, `deferred`, or a declared code that is not terminal) **takes no procedure**: it is a placeholder, not a draw, and counting it would give a cell a "pair" of one score and a placeholder. And, on `measures_write` too, **a cell takes one draw per round** (per signing author): a second draw of one cell under the same round number is refused, telling the caller to take the next unused number, because two passes sharing a round are one pass in the record. The `measures_write` and `measures_mark_missing` descriptions now say the procedure is passed on every pass, the first included, so that a first pass is not an unrecorded draw once a second arrives.

A pass that leaves the plan's traversal and reduction out joins the single stored procedure of the same model, prompt version and run whose stated plan it does not contradict (and fills them in when a later pass states them), instead of becoming a second procedure with one repeat each.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (15 advertised tools, 22,152 bytes, digest `35b2988518a9`; the whole surface, 22 tools, 28,365 bytes, digest `81c4b561bb3a`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-14 — `corpus_search` lands (#54)

- **Deciders:** Thor Whalen (the row's text and the unmeasured definitions are recorded here so they can be reversed; the measurement is still owed in #199)

Row 4 is implemented, in `rubricator/tools/search.py`, with no input change. Retrieval is Okapi BM25 (`k1` 1.2, `b` 0.75) over the spans `corpus_add` recorded, never re-chunked, with collection statistics taken over the whole corpus so that narrowing `document_ids` never moves a span's score. "Normalised substring" is made exact as a phrase match on token boundaries: a span holding the whole query as written gets a bonus equal to BM25's own upper bound for the query, so it always outranks a span holding only the words. Scores are rounded to six places, so a tie is exact and `(score, documentId, start)` decides it. The tokenizer (`lex-v1`: NFKC, casefold, runs of letters, marks and numbers) and the stopword list (`stop-en-v1`) live in `rubricator/lexical.py`, each with an id and a pin over a probe, as the normaliser has; no stemming, because a stemmer's rules move between releases and the model can search again with another inflection.

**Retrieve small, present wide.** A hit is a stored span widened to `window_chars` (default 600) for reading. `start` and `end` are the offsets of the returned text into the normalised document, so `text` is exactly `content[start:end]`; `spanId` is `{documentId}:{spanStart}-{spanEnd}` and names the span itself, which is what the span resource (#66) will resolve.

**The inline behaviour.** An empty query returns the whole corpus, one hit per document, when it is under 25,000 estimated tokens (ADR-0010's client ceiling), and is refused above it with the threshold and the size; `k` does not apply to it.

**What finding nothing says.** No match is an empty list whose summary names what was searched, and how much of the corpus that was. An empty corpus, an empty or unknown `document_ids`, a query or `must_include` phrase with no letters or digits, a `k` or `window_chars` below 1, and a search in which no chosen document has readable spans are refused, because an empty list there would read as a search that found nothing. A document whose spans cannot be read (a hand-made or imported rendition, or a damaged ingest record) is left out, named in `warnings`, and counted in the summary. An inlined read that `document_ids` or `must_include` narrowed says how many of the corpus's documents it holds and why the rest were left out. Every search summary, and an inlined read's when `must_include` filtered it, names the tokenizer and the interpreter's Unicode version: Python's Unicode tables change between releases, so results are byte-identical for one Unicode version, not across them.

**Outputs added.** Each hit gains `agentProduced`, so a model learns before it cites that a reference into that document is secondary at best (ADR-0015); the result gains `warnings` and `skipped`, the latter as every reading tool reports it (#151).

**The row's text.** The contract now states the defaults, the offsets' meaning, `must_include`, the marker and the threshold, and the failure line lists every refusal, since the text is what the model reads.

**Not re-measured.** The definitions changed on a machine with no provider key. `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (16 advertised tools, 23,399 bytes, digest `ecdcab89bbf6`; the whole surface, 22 tools, 28,723 bytes, digest `e963ccdecd64`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-14 — `alternatives_set` flags near-duplicates, and its row stops promising an unsourced flag (#55)

- **Deciders:** Thor Whalen (additive and reversible; recorded here so it can be)

**One output addition.** `alternatives_set` returns `nearDuplicates`, the pairs of live alternatives whose labels nearly coincide, as `{a, b, similarity}` ordered by id. Every row is still written exactly as given: whether two rows are one alternative is a decision about the frame, and the summary tells the model to ask the user. Similarity is the overlap coefficient of the two labels' `lex-v1` token sets (`|A ∩ B| / min(|A|, |B|)`), so a label inside a longer one scores 1, and stopwords are kept because in a label they are often the whole difference ("Option A", "Option B"). The threshold is `NEAR_DUPLICATE_THRESHOLD`, 0.75: a named, provisional constant set for recall, to be settled against the ADR-0008 fixtures as r6 recommends. Tombstoned rows are not compared.

**The row's text.** The contract said alternatives with no source were flagged. Nothing computed that, and nothing can yet: the input `Alternative` (comparanda v1's, closed) has no slot for where an alternative came from, so there is nothing to read "unsourced" off. The sentence now promises only what is returned, and the unsourced half stays open on #55 as an input-and-schema question.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins the digest and byte size of what is now served (16 advertised tools, 23,450 bytes, digest `521313484f78`; the whole surface, 22 tools, 28,774 bytes, digest `9165078f8abc`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — Row 17, `disclose_variance`, is implemented (#100)

- **Deciders:** Thor Whalen (no definition changed; the row moves from planned to implemented and is exposed)

`rubricator/tools/disclosure.py`. It renders `data/disclosures/variance.md` from the stored document: scorings per cell are counted from live assertions (a placeholder blank is no scoring), traversal is read off the procedures the assertions point at, order from their perturbation seeds, independence from `agreement` over the cells holding two or more scorings. With no such cell it states `n = 1, unmeasured`; it estimates no stability figure and states no size for any mitigation. An analysis with no procedure record says "not recorded" and lists the procedure under `notMeasured`.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (17 advertised tools, 24,053 bytes, digest `c5704dd44432`; the whole surface, 22 tools, 28,774 bytes, digest `9165078f8abc`, unchanged) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — The resource surface is frozen beside the tools (#66)

- **Deciders:** Thor Whalen (contract only; serving stays #80)

`rubricator/surface/resources.py` holds the eight resources as data, in the same spirit as `frozen.py`: `rubricator://method`, `://confidence-rubric`, `://missingness-codes` (assistant audience, priority 1.0 / 0.9 / 0.9), `://schema/comparanda/{version}`, `://analyses` (user audience: the host lists, there is no `analysis_list` tool), `://analysis/{id}`, `://analysis/{id}/document/{document_id}` and `://analysis/{id}/span/{span_id}`. Each row carries its URI template (level-1 `{variable}` only), media type, audience, priority, the reason it is a resource rather than a tool, and how an unknown target fails. Names and templates are frozen; descriptions may be reworded. Only `analysis` is served today.

**The span resource and #50.** It resolves to the exact stored text of a span of the document's *persisted normalised rendition*, never of the original, which is #50's option (a). A span id is `{document_id}:{start}-{end}`: the document, and the `[start, end)` offsets the ingest record already stores (offsets mean nothing outside one rendition, so the document is part of the id); stored spans are never re-chunked, so the id is stable, and a malformed or unstored id is refused rather than rounded to the nearest span. This needed no schema change and no new stored field. Reversible: a later opaque id would be a new template, not an edit.

The template variable is `{id}` in these rows and `{analysis_id}` in the one template served today; #80 aligns the served names, audience and priority with the rows. Tool definitions are unchanged, so nothing is re-measured.

### 2026-10-20 — Row 16, `report_weaknesses`, is implemented (#64)

- **Deciders:** Thor Whalen (no definition changed; the row moves from planned to implemented and is exposed)

`rubricator/tools/weaknesses.py`. Every list is read off the stored document. Dominance is comparanda's necessary dominance over intervals (a contingent blank spans the declared range, a structural blank leaves the pairs it is in), over the criteria with a direction and a declared numeric range. A cell is pivotal when moving its value one declared level up or down changes the non-dominated set, or with `weights` the top-1 or top-3 of the weighted sum over range-normalised values; criteria with no declared levels are named, not perturbed. Under-defined criteria (no definition and no anchors, or repeats that polarise in most of the criterion's repeated cells) go to `redefine` and their cells never enter `rescore`. Every `traversalLeakageDiagnostic` row's `note` states that it is a scoring-run diagnostic and never a redundancy finding. `lowConfidence` reads a `confidence` measure, since comparanda v1 stores confidence as a measure, and the summary says so when none is recorded. The issue's `completeness` field is not added: `report_completeness` already answers it.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (18 advertised tools, 25,054 bytes, digest `61be5694ca15`; the whole surface, 22 tools, 28,774 bytes, digest `9165078f8abc`, unchanged) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — `criteria_set` records floors and a confidence measure (#236)

- **Deciders:** Thor Whalen (additive and reversible; recorded here so it can be)

**Two input additions.** The input `Criterion` gains `acceptability` (`{threshold, rationale}`, both required), comparanda v1's criterion-level screen, emitted as given; a threshold off the score scale, or a blank rationale, is refused with nothing written, and so is a floor on a criterion whose preference is not `increasing` or `decreasing`, since it has no wrong side. `criteria_set` gains `confidence_scale`, naming a scale preset; the one preset that fits is the new `confidence-1-3` (ordinal 1-3, increasing, no anchors required), and an anchored preset is refused because a confidence measure has nowhere to declare anchors. It writes `measurements.confidence` on every criterion and adds a `confidence` row to the analysis's `measures`, so `measures_write` can record confidence as cells, checked against the confidence scale rather than the score scale, and `report_weaknesses` fills `lowConfidence` and `vetoFlags` on an analysis the tools built, not only on an imported one.

**Analysis-wide, and kept once declared.** Confidence is one argument, not a per-criterion field: comparanda's `measurementFor` falls back to the default (score) measurement for a criterion that declares no confidence measurement, so a per-criterion opt-in would read some confidence cells against the score scale. A later call that omits `confidence_scale` keeps the one already declared, for the same reason. Declaring it makes every criterion's confidence cell owed, which `report_completeness` and the stage then count, so `measures_mark_missing` gains `measure` (default `score`) to blank confidence cells like any other. Both are meaning fields (`acceptability`, `measurements`), so adding either after scoring supersedes the criterion's cells unless the caller names it in `editorial`.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (18 advertised tools, 25,615 bytes, digest `9431e93e75ae`; the whole surface, 22 tools, 29,335 bytes, digest `bff024391135`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — `criteria_set`: a confidence scale can be changed or removed, and declaring one supersedes nothing (#239)

- **Deciders:** Thor Whalen (reversible; the per-measure alternative is a companion schema question, [#244](https://github.com/thorwhalen/rubricator/issues/244))

**Changed and removed, while no cell rests on it.** `confidence_scale` was kept once declared, with no way to change or remove it. Another preset now changes it and `none` removes it (the `confidence` row leaves the analysis's `measures`). Either is refused, with nothing written, once any confidence cell is stored (a score or a blank, in any contribution) or a contribution cannot be read to tell: those cells would be read on a scale they were not given. This is the same rule as dropping a criterion that cells refer to. Omitting the argument still keeps the declared scale.

**Supersedes nothing.** Declaring confidence after scoring wrote `measurements` on every criterion, a meaning field, so every score cell was reported superseded unless the caller listed every criterion in `editorial`. A change confined to `measurements.confidence` now moves the set version and is reported in `revised` as not material, whether or not it is named in `editorial`, because no stored cell is read differently: score cells read the default measurement, and a change with confidence cells on it is refused. The issue's recommendation, superseding only a criterion's confidence cells, needs a per-measure `definedInVersion` that comparanda v1 does not have (`supersededCells` reads the criterion's); that is filed as #244 rather than decided here.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (18 advertised tools, 25,736 bytes, digest `861746f5e9b8`; the whole surface, 22 tools, 29,456 bytes, digest `bcf385255c5e`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — Row 15, `stability_report`, is implemented (#98)

- **Deciders:** Thor Whalen (no name or input changed; the row moves from planned to implemented and is exposed, and output fields are added)

`rubricator/tools/stability.py`. The repeated matrices are read off the stored draws: matrix *i* takes each cell's *i*-th scoring, ordered by its pass (`roundId`), and a cell with fewer scorings holds its lower median there, so a cell scored once moves nothing. Dominance survival is the share of matrices in which an alternative is not necessarily dominated, on `report_weaknesses`'s basis (criteria with a direction and a declared numeric range); Pareto churn is the mean Jaccard distance between the fronts of every pair of matrices. With weights, tau-b and top-1/top-3 churn are over every pair of matrices' weighted totals, and a pair whose tau-b is undefined (tied totals) is left out, never written as a number. Per-criterion agreement is the share of within-cell pairs of scorings on the same value, labelled by `rubricator.independence.agreement` over the weakest rung among the repeated cells.

**Output fields added** (no amendment needed for those, recorded here so the row reads whole): `repeatedMatrices`, `basis` (the comparison basis ADR-0018 says the result names), `blankDensity` (ADR-0018's counter-metric), `perCell` (the per-cell wobble ADR-0018's 2026-08-22 amendment promotes to a peer), and per criterion `agreementLabel` and `repeatedCells`. `lowestRung` stays the stored `independence` value; `agreementLabel` carries the policy-ladder wording.

**Not built: the strategy parameter.** ADR-0018's amendment asks for the three reports behind one selectable seam. All three are returned on every call instead, which needs no input change; a selector would be an input change and an amendment here, filed as #248 and decided on 2026-10-20 below.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (19 advertised tools, 26,835 bytes, digest `4ba22aceb327`; the whole surface, 22 tools, 29,456 bytes, digest `bcf385255c5e`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-20 — Row 15, `stability_report`: no strategy selector (#248)

- **Deciders:** Thor Whalen (reversible: a selector can be added later as an input amendment; recommendation recorded, not yet ratified)

**Decision: the selector is not added.** Every call already returns all three reports (dominance survival, weighted tau-b and top-k churn, per-cell wobble), so a `strategy` input would only hide fields a caller can already ignore, while costing description tokens on every turn against the 10k-token line and changing a frozen input. ADR-0018's amendment asks that no consumer assume the default and that a test fail when a non-default strategy is selected; with no selector there is no default to leak through, and the consumer-facing rule reduces to this: a consumer reads the field it means (`survival`, `churn` or `perCell`), never "the headline" by position. The `summary` names which report it quotes. Should a selector ever be wanted (say, to cut output size), it lands as an optional input with the failing-test the ADR-0018 amendment requires, and a re-measured token pin.

### 2026-10-20 — `frame_confirm`: the moved-since read asks for what moved, and a closing decision under any name (#212)

- **Status:** accepted
- **Date:** 2026-10-20

**What moved is what is asked again.** On an open gate, the moved-since branch of a no-decision call now requests only the parts that moved since the record that decides them. That is the frame when its wording changed, the alternatives or criteria when a live row or column came in, and the criteria when their version changed. It no longer requests the scope the caller passed, which defaults to `all`. Its summary names that scope (`scope alternatives+criteria`). A frame that a person confirmed is therefore not re-invited when only the alternatives moved. A decision recorded under a wider scope than the pending request is refused, with the narrower scope named, as the 2026-10-13 amendment already does for the skip. The closed-gate branch still requests the caller's scope, because there the whole question is being put.

**A closing decision needs no fresh question, under any name.** A `revise` or `reject` can be recorded without a pending request. It is free text in `confirmed_by`, so it can carry a name nobody gave, and it replaces a person's `confirm` as the record that decides its parts. This stays as it is, on purpose. All a fabricated closing decision can do is close the gate and have the user asked again, which is more caution, never less. Requiring `confirmed_by` to match an earlier author would only check a string the model also supplies. It would also stop a second person from rejecting what the first confirmed, which is the case the gate exists for.

**A joined-scope decision is two writes.** If a crash or a branch merge falls between them, one part is left recorded and the other is not. That fails toward caution. Making it one atomic write waits on a batch write in the store ([#270](https://github.com/thorwhalen/rubricator/issues/270)).

### 2026-10-20 — Rows 18 and 19 are cut, per ADR-0011 (#65)

- **Status:** accepted
- **Date:** 2026-10-20

**`compute_coupling_matrix` and `fit_bradley_terry` are cut, per ADR-0011.** ADR-0011 decided that pairwise is not the default and is not built in v1, and both rows held cut rank 1. A new status, `cut`, marks them. They keep their rows, so the specification that made the cut a decision rather than an omission stays where a later reader will look, and they are never advertised. The surface is now eighteen tools plus two transitional verbs, with two more specified and cut. Nothing advertised changes, so the definitions digests and the token measurement stand.

**Reversing it** is a row edit back to `planned` with a new issue, plus the implementation and its determinism tests. A Bradley–Terry fit is reached only through ADR-0011's four-condition escalation, and the coupling probes cost 3n² judgements, so the case for reversing must come from an analysis that needed one of them.


### 2026-10-30 — `measures_write`: a cell may name the earlier assertion it supersedes (#181)

- **Status:** accepted
- **Date:** 2026-10-30
- **Deciders:** Thor Whalen

The CELL shape gains an optional `supersedes`: the id of the writer's own earlier assertion in that cell. The verb sets `supersededBy` on that stored assertion in the writer's own file, and the new assertion is written beside it. The earlier claim is kept, never deleted, which is how comparanda models a replaced claim (`supersession-resolves` and `supersession-acyclic` already guard it, and a superseded assertion is not live, so one live claim needs no independence rung). The write is refused, with nothing written, when the id is not an assertion of this writer in this cell (a colleague's is named as theirs: they replace their own), when it is the new assertion's own id, or when it was already replaced (the refusal names its successor, so a chain does not fork). This is the amendment ADR-0026 anticipated for fields added to the CELL, the same kind as `confidence` (#126).

Alternatives not taken: a re-score standing beside the prior as `shared-context`, with every reader learning to prefer the newer one (a second meaning of "live"), and keeping both live on purpose (one person's revision shown as disagreement).

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (19 advertised tools, 27,053 bytes, digest `6a946b1b166d`; the whole surface, 22 tools, 29,674 bytes, digest `def770b35bff`) and still names #199, which owes the count. No estimate is recorded as a count.

The `rescore-criterion` prompt (#129) does not exist yet; it should write a re-score with `supersedes` and not beside the prior.

### 2026-10-30 — `criteria_set` takes `provenance`, and a new row, `criteria_reject`, records rejected criteria (#259)

- **Status:** accepted
- **Date:** 2026-10-30
- **Deciders:** Thor Whalen

**One input addition.** The input `Criterion` gains `provenance` (`{origin, authorId?, at?, derivedFrom?, rationale?}`, `origin` one of `user-stated`, `derived-from-source`, `agent-proposed`, `imported`), comparanda v1's criterion provenance, emitted as given and returned by `analysis_get` so a view round-trips. The ladder's two values (`user-stated`, `agent-proposed`) are a subset of it, and `derived-from-span` in #29 is `derived-from-source` here.

**One new row.** `criteria_reject` (family criteria, stage 3, implemented, cut rank 3) takes `analysis_id` and `rejected`: entries of `{label, code, reason, mergedIntoId?, proposedBy?}` with ADR-0016's closed `code` (`merged-into`, `means-objective`, `not-controllable`, `no-discrimination-expected`, `user-rejected`), and an `at` the surface supplies. It adds to the analysis's `rejectedCriteria` and `criteria_set` never touches them. It refuses, with nothing written, an unknown code, a blank label or reason, a `merged-into` that names no live criterion (or another code that names one), and a label that is a live criterion's. An entry already recorded is not recorded twice.

**How a code is stored, until comparanda extends its set.** The pinned `reasonCode` is a different closed set from ADR-0016's, so each entry is stored as `reasonCode: other` (a merge as `merged` with `mergedIntoId`) and the ADR code prefixes `reason` (`means-objective: serves reliability`). Rejects stay countable by that prefix (`criteria_reject` reports `byCode`) and migrate mechanically when comparanda's `reasonCode` carries the five codes, asked for as comparanda request 19 (`comparanda: docs/cross-repo-coordination.md` § 7.3). The mapping lives in one place, `rubricator.ladder.REJECT_REASON_CODES`.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (20 advertised tools, 28,818 bytes, digest `edb26233b717`; the whole surface, 23 tools, 31,439 bytes, digest `dbdf1be63f0d`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-10-30 — `alternatives_set` takes `source` and `evidence`, and returns `unsourced` (#274, #55)

- **Status:** accepted
- **Date:** 2026-10-30
- **Deciders:** Thor Whalen

**One input addition.** The input `Alternative` gains `source` (`user`, `corpus` or `inference`) and `evidence` (corpus document ids, or span ids `{document}:{start}-{end}` of one). comparanda v1's closed `Alternative` has no slot for where a row came from, so the two are kept in a side record beside the frame (`alternatives/provenance.json`, written by `alternatives_set` only), the way `corpus_add` keeps the agent-produced marker, and the frame the document carries is unchanged. `analysis_get`'s frame view hands them back, so a view round-trips into the verb. A re-declaration that omits them keeps what was said, a field stated replaces that field, and a row dropped loses its record.

**One output addition.** `unsourced` lists the alternatives that say they were taken from the corpus or inferred and name nothing that holds them. A row that states no source says nothing and is not flagged; a user's alternative is their word and takes no evidence. This is the flag #55 promised and #226 withdrew from the row's text; it informs and never refuses (ADR-0024). The summary names them.

**Refusals, with nothing written.** An unknown source, evidence that is not a list of ids, evidence naming a document the corpus does not hold (add it with `corpus_add` first), and evidence on a user's alternative.

**Migration.** If comparanda later gains a provenance slot on `Alternative` (option (b) of #274), the side record moves into it and `unsourced` reads it from there; nothing else changes.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (20 advertised tools, 29,389 bytes, digest `9614708b9327`; the whole surface, 23 tools, 32,010 bytes, digest `036b98537cd6`) and still names #199, which owes the count. No estimate is recorded as a count.

### 2026-11-22 — A new row, `measures_rescore_context`, the value-free read a re-score needs (#294)

- **Status:** accepted
- **Date:** 2026-11-22
- **Deciders:** Thor Whalen

**One new row.** `measures_rescore_context` (family measures, stage 5, implemented, cut rank 3) takes `analysis_id`, `criterion_id`, and optionally `alternative_ids` (at least one), `contributor_id` and `author_id`; `author_id` without `contributor_id` is refused. Per cell of that criterion (every live alternative, or those named, per measure) it returns `liveClaims`: every live assertion's `assertionId`, `contributorId` and `authorId`, and `yours` when it is the writer named by `contributor_id` and `author_id` (which defaults to the contributor id, the principal: a persona is never yours unless named, and the summary names the contributor's other authors with claims in scope). Naming a writer **marks** its claims and never filters the others out, so a cell holding only someone else's claim never reads as a cell nobody wrote. Per writer (a contributor and one of its authors; a persona is its own writer, ADR-0018) holding a claim in scope, and for the named writer always, it returns `kind` (agent or human) and `model` (the agent's, when recorded), both from the stored author record, and `latestRound`: the highest round of that writer's draws anywhere in the analysis, null when it has drawn in none. A re-score is that writer's round `latestRound + 1`. It never returns a value, a justification, evidence, a missingness code, a per-claim round (a claim written with no round, beside the outstanding view, would tell a settled blank apart) or a count by kind, so reading it keeps a re-scoring pass `prior: withheld`. A stored file that cannot be merged is named in `skipped` and its claims are not listed. An unknown criterion or alternative is refused with `KeyError`, listing what exists.

**One refusal added to `measures_write`.** A `procedure` was refused when the call's `author.kind` was not `agent`, but the stored author record decides who signs, so a call could restate a person as an agent and sign a pass under their record. A `procedure` is now refused when the **stored** signer is not an agent. No input or output changes.

**Why a row and not a sentinel.** A re-score needs three facts the surface could not give without also giving the earlier claim: the id to name in `supersedes`, the round to file the new draw under, and whose the claims are. The `rescore-criterion` prompt v1 worked around them with the default id, a refusal that names a successor, and a question to the user. In the connector, where nothing supplies the round, that was a question on almost every re-score. A `supersedes: "own-live"` sentinel resolved inside `measures_write` would have settled the id only.

**The name is the seam's.** This is the read #102 asks for ("one cell's material for re-scoring without its live assertions"), so it is named for re-scoring, not for ids. A criterion's definition and anchors can join it as output fields without an amendment. Retrieved spans would need retrieval inputs (a query, filters), which is an input change: an amendment when #102 comes to it.

**Cut rank 3**, beside `criteria_reject`: without it `rescore-criterion` falls back to asking the user, which is a usability regression and not a loss of capability.

An earlier shape of this row, reviewed before landing, filtered the claims by `contributor_id`, returned a per-claim round, and computed rounds per contributor file. A review found that the filter hid another writer's claim, that the round leaked a settled blank, and that personas shared their principal's rounds; its re-reviews found that a prompt adopting the sole writer from the read could write as a person or as another agent, which `kind`, `model` and the new refusal close. None of it was released.

**Not re-measured.** `MEASURED` below is still the 2026-10-12 count; `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (21 advertised tools, 30,729 bytes, digest `3c5d4d243ef8`; the whole surface, 24 tools, 33,350 bytes, digest `0d07a94c5ab1`) and still names #199, which owes the count. No estimate is recorded as a count.

**No scale declares a `neutral` (comparanda request 18, 2026-11-23).** comparanda's v2 contract adds an optional `Measurement.neutral`, a declared level a diverging bar is centred on, for ordinal measurements only. None of the scales this surface writes declares one: the 1 to 5 score scale and `confidence-1-3` have no level whose meaning is "neither good nor bad", and the range midpoint is the undeclared midpoint ADR-0010 forbids. Absent means none is declared, so the bar is not centred, which is the honest reading. The vendored contract is still comparanda v1, which has no such field, so nothing is emitted; the choice stays "none" when the vendored copy moves to v2, until a scale preset can name a level and its reason.

### 2026-12-04 — A ninth resource, `rubricator://analysis/{id}/missingness-codes` (#232)

The frozen `rubricator://missingness-codes` names no analysis, so it serves the core vocabulary only, while the codes a model may write in one analysis are the core ones plus whatever the analysis and its criteria declare in `missingCodes`. A model that fetched only the core codes would not know it may write `paywalled`, and would reach for a core code that says something else. Decided as recommended (the issue's recommendation, owner decision of 2026-12-04): add a per-analysis template that merges them.

- **One row, no tool.** Name `analysis-missingness-codes`, template `rubricator://analysis/{id}/missingness-codes` (level-1 `{id}` only), JSON, assistant audience, priority 0.9 (the core codes' priority), failing as the other `analysis/{id}` resources do. The core row stays as it is: it needs no analysis and cannot fail. Reversible: removing the row and its reader changes nothing else.
- **Rows say where they come from.** Each code carries `scope`: `core`, `analysis` (declared on the analysis, in scope everywhere) or `criterion` (declared on one criterion, in scope only there, so the row names `criterionId`). A criterion-scoped declaration is never offered as if it applied everywhere.
- **Flags come from the one resolver, against the declarations in scope.** A declared code's `structural`, `terminal` and `informative` are what `Vocabulary.resolve` yields over that scope's list (a criterion's own first, then the analysis's), which is what the renderer computes `silenceRate` with. When a scope declares an id twice only the first wins and the rest are listed `shadowed`; a declaration that redeclares a core id is listed with `resolution: core` and the core meaning, because core wins. One this build cannot interpret keeps null flags and a `because` saying why (a `broader` that is not a core code); one with no `means` degrades to its parent's flags and says so. A guessed flag would put an invention under the honesty metric (ADR-0006). Every row has the same keys.
- **Read fresh.** Built from the merged document on every read; nothing is cached, so a code declared a minute ago is listed now.
- **Outside the token budget.** The budget (ADR-0013, the 10k-token line) is the advertised tool surface; a resource adds no tool row or schema to it, so `MEASURED` and the pinned digests do not move. A host that lists resource templates shows this row's one-sentence description, which is not counted.

### 2026-12-04 — `analysis_import` is not added as a tool row; the import stays a CLI verb (#250)

- **Status:** accepted
- **Date:** 2026-12-04
- **Deciders:** Thor Whalen. The issue's own triage calls this a design question an agent can settle; recorded on the recommendation (the maintainer took the recommended options on 2026-12-04), not ratified in a separate decision. Reversible: a row can be added later, and the measurement below says what it costs.

**The question.** #246 shipped `rubricator.tools.importing.analysis_import` and `rubricator import FILE`. A connector user who hands Claude a colleague's file still cannot import it without a terminal. Options: (a) a tool row taking the whole document as an argument; (b) a row taking a path or URI the server reads; (c) a resource or upload path; (d) nothing yet.

**Measured.** A candidate row (`analysis_import`, family `analysis`, stage `resume`; inputs `document` as an object and `analysis_id`, nullable; outputs `analysisId` and `summary`; a three-sentence contract, determinism and failure line in the house format) renders to **740 bytes** of canonical definition JSON. The advertised surface (21 tools) is 30,729 bytes, so the row is **+2.4 %**; the advertised rows run from 428 to 6,253 bytes with a median of 1,098, so this would be one of the smaller ones. No provider key was used, so there is no new token count. As an *extrapolation, not a count*, at the bytes-per-token ratio of the `MEASURED` block (18,897 bytes, 7,917 tokens: 2.39) the row is about 310 tokens on every turn, and the advertised surface likely stands near 12,900 tokens, past the 10k line. That is why ADR-0009's premise ("far under 10k", for nineteen tools) is due its revisit now that there are twenty-four rows, and why the whole-surface paragraph above ("at the line") predates the rows added since; both belong on #199, which owes the real count, and not in a decision about one row. The definitions' cost is not what decides this question.

**What decides it: the carrier.** `corpus_add` already passes source text through the model, because a source has no other way in and the product is built on it. An import has another way (the CLI, the core function) and is a convenience, so it has to earn the same cost, and it is the more expensive case. A tool taking the whole document makes the model re-emit the file as output tokens in the call. The deterministic demo analysis (2 alternatives, 1 criterion, 4 cells) is 2.3 KB as compact JSON; an analysis worth importing has many criteria and alternatives and evidence spans on most cells, which is tens of kilobytes, thousands to tens of thousands of output tokens in one call. Worse than a refusal: a slip inside an evidence quote or a note still validates and is stored, silently damaging the citations (ADR-0006), where a slip in structure is at least refused. The model adds cost and error to a file copy and no judgement.

**The other paths, and why each waits.**

- *A `path` the server reads* is the strongest alternative. The connector defaults to stdio (`rubricator/mcp/server.py`), so the server runs on the user's machine and a path needs no network and no upload; it is local file input, which the determinism boundary (ADR-0019, no model client) does not forbid. It waits because the path is chosen by the model, so it is an arbitrary local read decided by a model unless the host constrains it (MCP roots name the folders a server may use, and the connector does not request them yet), and because it does not exist on the HTTP transport, where the server is not on the user's machine. It is a decision on how the connector reads local files, not a detail of this row.
- *A remote `uri`* would make a key-less deterministic tool a network client: where it may fetch, what it may reach. A decision of its own.
- *An upload or a resource.* A tool has no client-to-server file upload, and a resource is read by the host from the server, not written to it. *URL-mode elicitation*, where the server sends the person to a page outside the chat, could carry an upload on the HTTP transport; it needs the elicitation support ADR-0005 already requires plus a page to send them to.

**Decision: no row now.** The import stays `rubricator import FILE` and the core function, which any non-connector surface (the application of ADR-0025) can call with a file the person chose. Reopen when a connector user needs to import without a terminal *and* one of these exists: roots (or an equivalent folder policy) for a stdio `path` input, a host upload, or a fetch policy ADR. The row is then about 740 bytes, re-measured with the `path` or `uri` input in place of `document`, in the same change as the re-measured surface (#199), after weighing the host's deferred loading, since the surface is already past the line.

**Nothing changes in code.** `frozen.py`, `MEASURED` and `AWAITING_MEASUREMENT` are untouched, and `DELIBERATELY_ABSENT` gains no entry: the import is absent because of a measured cost and a missing path, which this record states, not because it is forbidden.

### 2026-12-05 — comparanda schema v2 and v3 are vendored and emittable; documents are stamped with the lowest version they need (#308)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** Thor Whalen (decided as recommended, owner, 2026-12-04; reversible by removing 2 and 3 from `EMITS`)

**What changed.** `rubricator/schema/comparanda/` now holds `comparanda.v{1,2,3}.json` and `vocabularies.v{1,2,3}.json`, each pinned by sha256 to its own immutable tag (`SCHEMA_TAGS`), and `EMITS` is `{1, 2, 3}` (#127's explicit set, not a range). The three versions are additive: v2 adds `Assertion.confidence`, `Measurement.neutral` and the widened reject-code enum; v3 adds `Assertion.dependsOn`, `savedViews` and `viewSequences`. The vocabularies are identical in all three apart from their version number (a test holds that), so `VOCABULARY_VERSION` stays 1.

**What is checked against what.** Fragments (a contributor's cells, an assertion) use the newest vendored schema, which accepts everything an older one does. A document checked as a whole (`SchemaSource.validate`, an import) is judged by the version **it declares** (a whole-number `schemaVersion`, `1.0` included, never a boolean), so a v1 file carrying a v3 field is refused and not excused. A frame is stored at version 1 and checked at the version it declares, so content a later version added is refused in a stored frame until the frame is stamped for it; an imported document keeps its declared version. `store.read` and `store.read_skipping`, the reads that hand a document out, stamp it with `required_version`, the lowest version that expresses it (nothing added since v1 stays 1; a document no version accepts keeps its own declaration for the validators to report). The stamp is not part of `merge_contributions`, which the store calls many times internally: it costs one validation (up to three for a document using a later field) per outward read, not per merge. `SchemaSource.vendored()` is one shared object again.

**No tool row changes.** The `measures_write` cell shape is still the frozen closed one, so `confidence` and `dependsOn` are still refused at the tool; accepting `dependsOn` is #170 (its own amendment) and `confidence` is #126. The reject codes `criteria_reject` records are unchanged (still beside the frame, `ladder.REJECT_REASONS`); moving them into `rejectedCriteria` now that v2 carries them is a follow-up. `MEASURED` and the pinned digests do not move.

### 2026-12-05 — `measures_write` takes `dependsOn` per cell (#170)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** Thor Whalen (decided as recommended, owner, 2026-12-04; additive and reversible)

**One input addition.** The cell gains `dependsOn`, an optional array of criterion ids: the other criteria whose assessment could change this cell's level, a preference-dependence signal (research row 2(c); `score-cell` v2 already elicits it beside the cell). It lands on the stored assertion, in comparanda schema v3's `Assertion.dependsOn` (comparanda#390, vendored in #310); a document carrying one is stamped version 3 when read, and one that never uses it stays at 1. Property order keeps reasoning before value: `dependsOn` follows `evidence` and precedes `value` (ADR-0013).

**Semantics, as the contract states them.** Absent means the question was not asked; `[]` means it was asked and none was named, and is stored as `[]`. Each id must name a criterion of the same analysis (a tombstoned one still is) and never the cell's own, and may appear once; a cell that breaks any of these is refused with nothing written, naming the cell and the ids. The schema cannot make these checks (the answer is data in the frame), so the tool does, and `analysis_import` applies the same rule to a document made elsewhere. A criterion that only a `dependsOn` names is still referenced, so `criteria_set` will not delete it (it can be tombstoned). A blank (`missing`) takes no `dependsOn`: it asks no preference question, and the write is refused. In a stored assertion the key sits after `criteriaVersion`; the ADR-0013 reasoning-before-value order constrains the input schema only.

**Not changed.** `measures_mark_missing` takes no `dependsOn`. The `score-cell` and `score-column` prompts still emit `dependsOn` beside the cell; moving them to write it into the cell is a prompt change and needs an evaluation run (a follow-up). The step-6 review reading `dependsOn` as a double-counting candidate is #74's.

**Re-measured? No.** No provider key was used, so there is no token count. The definitions change by 209 bytes (a property, one contract sentence, one failure clause); `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (21 advertised tools, 30,938 bytes, digest `47c42af3cdee`; the whole surface, 24 tools, 33,559 bytes, digest `63eaa4fda783`) and still names #199, which owes the count.

### 2026-12-05 — `criteria_reject` stores the ADR-0016 codes in `reasonCode` (#311)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** Thor Whalen (decided as recommended, owner, 2026-12-04; the stored shape only, no tool definition changes)

**Stored shape.** Comparanda schema v2 widened `rejectedCriteria[].reasonCode` to carry `means-objective`, `not-controllable`, `no-discrimination-expected` and `user-rejected`, and `merged` is its spelling of `merged-into`. `criteria_reject` now writes the code into `reasonCode` and the reason as given, with no `code: ` prefix on `reason` (`rubricator.ladder.REJECT_REASON_CODES` is still the one mapping). This supersedes the "How a code is stored, until comparanda extends its set" paragraph of the 2026-10-30 amendment, which asked the schema for this as comparanda request 19.

**Stamping.** The frame is stamped with the lowest version that expresses what it holds (`rubricator.schema.source.required_version`), never lower than it declares: an entry using one of the four v2-only codes makes it 2; a merge alone needs nothing past v1, so a frame holding only merges stays at v1 and stays readable by the widest set of companion builds.

**Migration.** An entry stored by the earlier shape (`reasonCode: other` with the code prefixing `reason`, or `merged` with a `merged-into: ` prefix) is rewritten to the v2 shape the next time `criteria_reject` writes the frame, and `byCode` counts it by `rubricator.ladder.reject_code_of`, which reads either shape, so old analyses count the same before and after. An entry that carries no ADR code stays as it is and counts as `unspecified`. Migration only recognises what the earlier code wrote (`other` with a non-merge code, `merged` with a `merged-into: ` prefix), so a v2 reason that happens to start like a code is left alone and migrating twice changes nothing; two copies of one reject, old and new, become one entry. Only `criteria_reject` migrates: until it next writes the frame, other readers see both shapes, and a call that records nothing new still rewrites (migrates and stamps) the frame.

**Not changed.** The `criteria_reject` row (contract, input and output schemas) is unchanged, so `MEASURED` and the pinned digests do not move.

### 2026-12-05 — `measures_write` takes `confidence` per cell (#126)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** Thor Whalen (2026-12-04, taken as recommended; the schema side was request 17, accepted in comparanda#307; additive and reversible)

**One input addition.** The cell gains `confidence`, an optional closed `high | medium | low`: the quality of the evidence behind a score, as ADR-0006 defines it, never the model's certainty (ADR-0012 keeps `certainty` out of a delivered analysis, so it has no field here). It lands on the stored assertion, in comparanda schema v2's `Assertion.confidence` (request 17, comparanda#307, vendored in #310); a document carrying one is stamped version 2 (3 when it also carries `dependsOn`) by the reads that hand it out, and one that never uses it stays at 1. Property order keeps reasoning before value: `confidence` follows `dependsOn` and precedes `value` (ADR-0013).

**Semantics.** Absent means no grade was given. A blank (`missing`) takes none, because a blank's uncertainty is its missingness code (ADR-0006), and a cell that carries both is refused with nothing written, naming the cell. A level outside the three is refused by the cell row's closed enum, on the connector and on a direct call alike. A cell on the declared `confidence` measure (below) takes none either. `analysis_import` judges a document by the version it declares (the schema closes the field's levels) and applies the same two rules (a blank, the confidence measure) to a document made elsewhere, as it does for `dependsOn`.

**Not the `confidence_scale` measure.** A criterion may still declare a separate `confidence` *measure* (`criteria_set`'s `confidence_scale`, #236) and score it as its own cell; that records a graded measurement on the criterion's own scale and is unchanged. The new field is the assertion's own evidence-quality grade; the two are independent, and a cell on the measure takes no assertion-level grade. The readers that look at the measure (`lowConfidence`, the Family A discrimination evaluation) also read the assertion's field where a cell has no measure value ([#319](https://github.com/thorwhalen/rubricator/issues/319)): the measure wins, the grades are reduced like a measure (live, valued, current definition, lower median, a split cell reads as nothing), and the `report_weaknesses` summary names the source read.

**Not changed.** `measures_mark_missing` takes none. The `score-cell` and `score-column` prompts still emit `confidence` beside the cell; moving it into the cell is a prompt change and needs an evaluation run: [#320](https://github.com/thorwhalen/rubricator/issues/320). *Update: done in [#338](https://github.com/thorwhalen/rubricator/pull/338); both prompts now emit `confidence` inside the cell.*

**Re-measured? No.** No provider key was used, so there is no token count. The definitions change by 174 bytes (a property, one contract sentence, one failure clause); `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (21 advertised tools, 31,112 bytes, digest `ee85977fca14`; the whole surface, 24 tools, 33,733 bytes, digest `4845a726f423`) and still names #199, which owes the count.

## Amendment 2026-12-08: page and fragment selectors (schema version 4, #173)

`measures_write`'s evidence selectors accept `PageSelector{index, label}` and `FragmentSelector{value, conformsTo}`, which comparanda's schema version 4 stores. The locator profile (ADR-0014) checks them as it checks the others, and a document carrying one is stamped version 4.

**Re-measured? No.** No provider key was used, so there is no token count. The definitions grow by 410 bytes (two selector shapes); `AWAITING_MEASUREMENT` in `frozen.py` pins what is now served (21 advertised tools, 31,522 bytes, digest `c421b4159213`; the whole surface 34,143 bytes, digest `2dce68e00b34`). Still owed under #199.

## Amendment 2026-12-10: confidenceAboveEvidence (#355)

`report_weaknesses` returns `confidenceAboveEvidence` (required: an output-only addition, recorded here as `byKind` was). The advertised definitions are unchanged, so the pins stand.
