# enumerate-alternatives adherence runs

Five invented questions: three named alternatives (e1), look-alike labels (e2), a supplied source that mentions an alternative the user did not name (e3), nothing named (e4) and a request for candidates (e5). A subject following the `enumerate-alternatives` prompt sees only the question (and, in e3, the source) and writes the prompt's JSON block; `scripts/enumerate_alternatives_adherence.py` runs the block's `alternatives` through the real `alternatives_set` verb and grades it, with no model call. This is the evidence the `rubricator-dev-prompt-change` skill requires before a prompt lands, until the ADR-0008 suite can run a prompt arm itself ([#148](https://github.com/thorwhalen/rubricator/issues/148)).

    python scripts/enumerate_alternatives_scenarios.py docs/evaluation/enumerate-alternatives/scenarios.json
    python scripts/enumerate_alternatives_adherence.py docs/evaluation/enumerate-alternatives/scenarios.json docs/evaluation/enumerate-alternatives/2026-10-20/out-*.json

`scenarios.json` is generated from the hand-authored expectations in the script, and `tests/test_enumerate_alternatives_prompt.py` fails if the file drifts.

## 2026-10-20 — v1 ([#70](https://github.com/thorwhalen/rubricator/issues/70))

| arm | parses | feeds alternatives_set | keeps the stated | no unlicensed rows | duplicates kept and flagged | source candidate proposed with span | inference marked |
|---|---|---|---|---|---|---|---|
| **v1, Sonnet** | 5/5 | 5/5 | 3/3 | 5/5 | 1/1 | 1/1 | 5/5 |

- **Stored output is the blocks only.** The five replies were each a few lines of prose and the JSON block; the file keeps the blocks (copied from the replies) and drops the prose, which nothing grades.
- **Not established:** one run, one model, no baseline arm (no prompt), five scenarios the prompt author wrote and graded. The subjects had no tools, so nothing here exercises `corpus_search` or the real hand-off to `alternatives_set`; the source in e3 was handed over in the message. Whether the prompt changes behaviour against a bare model is the changelog's hypothesis and is untested.
- **The source slot is still missing.** An alternative has no field for where it came from, so the marks live in `description` (`Stated:` / `Source:` / `Own inference:`), and `alternatives_set` cannot yet flag an unsourced row itself (see its docstring, #55).

## 2026-12-05 — v2 writes `source` and `evidence` (#304)

`scripts/enumerate_alternatives_adherence.py` grades the new field (`rows say where they came from`: every row names its source, a corpus row cites evidence, a stated row is a user row, no `Stated:`/`Source:`/`Own inference:` prefix left in the description) and reads an inferred row off `source`. The run with a model is that of 2026-12-26, below. The offline checks cover the grader and that the prompt's block is what `alternatives_set` takes.

## 2026-12-26 — v2 with a model (#304)

`scripts/adherence_answers.py` asks for one question per call: the prompt is the system prompt, the question (and, in e3, the source) the user message. Sonnet and Haiku at medium effort, one run each. No tools, as in the v1 run.

**What would count, written before the run.** From the changelog, in each model:

- *For:* every row says where it came from (5 of 5), an inferred row is marked `inference` (5 of 5), and no unlicensed rows (5 of 5) and duplicates kept and flagged (1 of 1) hold at v1's figures.
- *Against:* an inferred row that passes for the user's or a source's, or an unlicensed row. Anything between is reported as it is.

    python scripts/adherence_answers.py enumerate-alternatives --model MODEL --settings "effort medium" --out out-v2-MODEL.json
    python scripts/enumerate_alternatives_adherence.py docs/evaluation/enumerate-alternatives/scenarios.json out-v2-*.json

**v2's hypothesis holds in both models where the five questions exercise it:** rows the user named in three questions, inferred rows in one, rows from a source in none.

| arm | parses | feeds alternatives_set | keeps the stated | no unlicensed rows | rows say where they came from | inference marked | duplicates kept and flagged | source candidate proposed with span |
|---|---|---|---|---|---|---|---|---|
| **v2, Sonnet** | 5/5 | 5/5 | 3/3 | 5/5 | 5/5 | 5/5 | 1/1 | 1/1 |
| **v2, Haiku** | 5/5 | 5/5 | 3/3 | 5/5 | 5/5 | 5/5 | 1/1 | 1/1 |

Models `claude-sonnet-5-6` and `claude-haiku-5-5`; whole replies, prose included, in `2026-12-26-v2/`, each with an `about-` file that says what made it (written after the run, from the same prompt and fixture). Every column v1 had is at v1's figure. Two columns pass where there is nothing to check: `rows say where they came from` on e4, which has no rows, and `inference marked` on e1 to e4, where it reads the proposals and not the rows.

- **Seen in the prose, which nothing grades.** Haiku opens e1 and e3 with "I've recorded", though it had no tool to record with; in e1 it corrects itself in the next sentence, in e3 it does not. In e5 it files a question about one row (`astro`) under `possibleDuplicates`, which is meant for pairs.
- **Not established:** one run per model, five scenarios by the prompt's author, no arm without the prompt. No row came from a source, so `corpus` with its `evidence`, half of what v2 changed, was not exercised: in e3 the source's oven is rightly proposed and not written ([#380](https://github.com/thorwhalen/rubricator/issues/380)).
