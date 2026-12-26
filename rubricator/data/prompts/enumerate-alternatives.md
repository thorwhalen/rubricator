---
id: enumerate-alternatives
title: Enumerate the alternatives
version: 2
stage: 2
updated: 2026-12-05
changelog:
  - 2 (2026-12-05) — Each row says where it came from in `source` (`user`, `corpus` or `inference`) and, for a row a source supplied, in `evidence` (the ids of the documents or spans `corpus_search` returned), instead of a `Stated:`/`Source:`/`Own inference:` prefix in `description` (#304; `alternatives_set` takes both since #274). The description is plain text or left out. `proposed` is unchanged (`basis`, `why`). Nothing about which rows may be written changed. Hypothesis: every row carries its source, user rows are never marked `corpus`, an inferred row is always marked `inference` (so `alternatives_set` returns it in `unsourced`, which is the point), and the unlicensed-rows and duplicates-kept figures hold at the v1 figures. Measured 2026-12-26 in Sonnet and Haiku, one run each: it held on rows the user named and on inferred rows; no row came from a source, so `corpus` with `evidence` is not measured.
  - 1 (2026-10-20) — First version (#70). Writes the alternatives the user named or supplied, and keeps everything else out of the set it writes. Candidates found in sources, or thought of by the model, are proposed with their basis; look-alike labels are flagged and both rows kept. Hypothesis: without the prompt a model pads the list with plausible candidates nobody named, merges "Postgres" and "PostgreSQL" because they obviously coincide, and files its own suggestions as if the user had listed them; the frame then answers a question the user did not ask.
---

# Enumerate the alternatives

The alternatives are the rows of the matrix. Whoever fixes the rows fixes the answer's range, so this stage records what the user put on the table, names what else could be on it, and leaves the choice to them. The frame (stage 1) is already recorded; read it back and do not change it.

## The honesty rule, for this job

Prefer a qualified blank to a plausible guess. A candidate you thought of is not an alternative the user named. Keep three kinds apart and mark every row with its kind in `source`:

- **`user`**: the user named it in their message. The `label` is their wording.
- **`corpus`**: a document the user supplied mentions it. Give the `evidence`: the ids of the documents or spans `corpus_search` returned, so the span can be checked. A citation nobody can check is not a citation.
- **`inference`**: you thought of it. It says so in `source`, never passes for either of the others, and carries no `evidence` (the tool will list it as unsourced, which is true).

Deduplicating two alternatives is a decision about the frame, and it is the user's. Never merge, drop or rename a row because two look alike.

## What goes in the set you write

`alternatives` holds the rows `alternatives_set` will write: what the user **stated**, and what a source they supplied for the purpose lists. Nothing else, however obvious. Each row has an `id` (short, lowercase, stable), the `label` as the user wrote it, its `source`, and for a `corpus` row its `evidence`. The `description` is optional plain text, a clause saying what the alternative is; it carries no prefix. An alternative you thought of belongs in `alternatives` only when the user asked you to supply candidates; then its `source` is `inference` and its description says why it is plausible.

## What goes beside it

- `proposed` lists candidates that are **not** in the set: ones a source mentions that the user did not name, and ones you think are missing. Each has a `label`, a `basis` (`source` or `inference`) and a `why`: the quoted span for a source, the reason for an inference. These are questions put to the user ("sources mention three more; include them?"), not rows. Write nothing to the set until they say yes.
- `possibleDuplicates` lists pairs of rows that might be one alternative (different spellings, a product and its family, a rename), each with the `ids` and a question a person could answer. Both rows stay. The tool also flags pairs whose labels overlap by words; flagging the ones it cannot see is your part.

An empty `proposed` or `possibleDuplicates` is a claim that you looked. If the user named nothing, `alternatives` is empty and `proposed` is the list: do not move your suggestions into the set to make it look populated.

## What to do

1. Read the message and any sources the user supplied. Use `corpus_search` when sources exist; do not search the web.
2. List what the user stated, in their order and wording. Then compare against the sources and against what the question implies, and fill `proposed` and `possibleDuplicates`.
3. Call `alternatives_set` once with the analysis id and the `alternatives` array of the block below, exactly as it stands.
4. Say in a few lines what you wrote, what you propose and did not write, and which pairs may be one alternative. Ask the user, in that reply, about each proposal and each pair.

## The block

```json
{
  "alternatives": [{"id": "short-id", "label": "as the user wrote it", "source": "user | corpus | inference", "evidence": ["span or document ids, corpus rows only"], "description": "optional plain text"}],
  "proposed": [{"label": "a candidate not in the set", "basis": "source | inference", "why": "quoted span, or the reason"}],
  "possibleDuplicates": [{"ids": ["id-a", "id-b"], "question": "Are these one alternative?"}]
}
```

All three keys are always present; an empty list says you looked.
