# ADR-0022: A persona is an Author; a principal is who is behind it; an attestation is how well we know

- **Status:** accepted
- **Date:** 2026-08-22
- **Deciders:** Thor Whalen

## Context
The owner's directive:

> "The system is not only for agents but humans. Similar rules should apply when it makes sense.
> Each human, like each agent, should be able to contribute their opinion/rationale, and the system
> should be able to manage these, make aggregates, etc."

and, on the connector surface: a contribution is **signed by the user**, with the option of signing
under a **custom name or persona**, because one person may deliberately analyse from several
perspectives, or tell Claude to take a specific role.

Most of the first half is already true. `comparanda`'s `Author` has `kind: human | agent | imported
| derived` and an `agent` sub-object carrying model, prompt version and run id; `Assertion.authorId`
is validated against the analysis's author list. Human and agent contributors are already symmetric
and first-class.

What was unrepresentable when this was decided is the second half, and its absence was a
**correctness** problem rather than a modelling gap. ADR-0018's 2026-08-22 amendment already rules that "a persona is not an
independence rung", that a persona is "attribution and framing, not evidence of independence", and
that "a statistic must never read a persona as a rater". With no link from a persona back to the
person behind it, nothing can enforce that rule — one analyst's three perspectives count as three
raters, which is the same error as counting five draws of one model as five raters, arriving through
a new door. This ADR supplies the mechanism for a rule that already binds; ADR-0018's amendment is
its parent and is not re-decided here.

This is also the largest thing blocking elsewhere: the per-contributor filename of ADR-0023 has no
key without it. `comparanda` landed the three fields and `effectiveIndependence` on the same day this
was decided, as request 8's disposition.

## Decision

**A persona *is* an `Author`.** It has its own `Author.id`, so `Assertion.authorId`, author
validation, the annotations module and every shipped code path keep working with no change at all.
Three optional fields are added — request 8 of ADR-0002's register, and not ours to write:

- **`principalId`** — an opaque, pseudonymous handle for the real account behind the persona. Two
  personas of one person share it. Never an email, never a login name.
- **`actingAs`** — the perspective the persona is deliberately arguing from ("the sceptical CFO").
- **`attestation`** — `{ method: unverified | host-session | oauth | signature, issuer?, at? }`,
  recording **how well we know the identity**, so an offline reader knows what the claim is worth.

**`author_id` is deterministic from (principal, persona)** — a hash, prefixed and truncated. This is
load-bearing rather than tidy: it is the contributor's filename under ADR-0023, and a
nondeterministic id would fork a contributor's file the moment they resume in a new session.

**`principal_id` is salted per analysis**, so two analyses sitting in one repository cannot be
trivially joined by an outsider holding only one of them. The salt lives in the analysis frame.

**`effectiveIndependence` is a sibling of `weakestIndependence`, not a replacement.** It collapses
assertions whose authors share a `principalId`, then caps the resulting set at `resampled`. The
shipped function keeps its signature and its job.

**An attestation is never an independence rung either.** `signature` says we know who wrote it, not
that they reasoned independently of anybody. The two ladders are orthogonal and a UI that fuses them
is telling a reader something neither one claims.

**`unverified` is the honest default and is not a bug.** In the connector the caller supplies their
own identity; nothing can check it. Recording that plainly is the whole point of the attestation
field, and the honesty rule `persona-independence` catches the *representable* lie — an assertion
claiming `independent` whose author shares a principal with another contributor on the same cell.

**One vote per principal is the reduction a team will actually want**, and it is expressible only
because this split is in the document. It is not the v1 default; `single` is.

## Consequences
The independence ladder's fourth rung becomes routine rather than theoretical, and it becomes
computable. Aggregation gains a per-principal weighting it could not otherwise express. The
per-contributor file layout gets a stable key. And a contribution acquires a byline a reader can
evaluate: who, acting as what, known how well.

**`principalId` is pseudonymous, not anonymous, and it is added deliberately.** Per-analysis salting
stops an outsider correlating across analyses. It does **not** hide anything from a colleague:
inside a team repository the account set is small and known, so the persona→person mapping is
guessable, and describing salting as privacy would be false. A team needing genuinely unlinkable
personas must accept that their independence is `unknown`, which the ladder already handles
honestly.

**The ladder is a disclosure mechanism and never a control.** The system is exactly as honest as the
contributor. A careless contributor leaves `unverified` in place while claiming `independent`, and
no rule can catch a fabricated principal.

**And every cross-field rule here is invisible to JSON Schema.** "An assertion claiming
`independent` whose author shares a `principalId` with another contributor on the same cell" is not
expressible in Draft 2020-12 at all. The three new fields round-trip exactly; the rules that give
them meaning do not, which is why they are plain predicates mirrored in both languages under
ADR-0024 rather than schema refinements.

## Alternatives considered
- *A separate `Contributor` entity with authors pointing at it.* A second identity concept in a
  schema that already has one, and every shipped consumer of `Author` would need teaching.
- *Reusing the free-text `role` field.* It is display text; it ties nothing back to a person, so the
  independence computation stays impossible and the field silently acquires a second meaning.
- *Nesting contributor files by principal, so "everything X wrote" is a prefix scan.* Attractive, and
  it puts the persona→person link **in the path**, visible in a file listing without opening a file.
  The link is a real privacy cost; it belongs inside the document where only the independence
  computation reads it.
- *Verifying identity properly in v1.* The connector has no mechanism to; `unverified` recorded
  honestly is strictly better than an unrecorded assumption.

## Amendments

### 2026-10-20 — a contributed attestation reads as `unverified`; look-alike personas are the view's to expose (#163)

- **Status:** accepted
- **Date:** 2026-10-20

**An attestation in a file is a claim the file makes about itself.** Any contributor can write `{"method": "signature"}` on their own author record, or on a persona's, and this package authenticates nobody. So the merge (`rubricator.merge`) now reads every author's `attestation` as `{"method": "unverified"}`, whatever the file says. The stored file is not rewritten. A host that does attest an identity will need a verifier, at the composition root, that says which attestations it performed; none exists yet, so none is declared.

**Look-alike personas are not refused.** A contribution from `aaa` may declare personas `aaa:Ana` and `aaa:аna` (Cyrillic а), each displayed as "Ana" and acting as `ana`. `principalId` truthfully says `aaa`, and the merge already keeps a persona's id inside its principal's namespace. Refusing a `displayName` equal to another principal's would chase homoglyphs, case and spacing without end, and could still be evaded. What closes the gap is showing the principal wherever a persona is shown. That is the companion's view, requested in [thorwhalen/comparanda#243](https://github.com/thorwhalen/comparanda/issues/243).

### 2026-12-05 — a contributor's own record wins over the frame's, and only usable names are contributors (#197)

- **Status:** accepted
- **Date:** 2026-12-05
- **Deciders:** Thor Whalen (2026-12-04, both taken as recommended; both reversible)

Two gaps from #158's design, both found by the adversarial review of #196. Each fix overturns a test #158 wrote on purpose, so the decision was the maintainer's; both were taken as recommended.

**1. A contributor's own record wins over the frame's for their own id.** The frame keeps its authority over *who is in the analysis* (its personas, who they are behind), not over what a person says about themselves: a frame (a hand-editable file) could otherwise relabel a contributor (a different `displayName`, `kind: "agent"`), and if the contributor's file declared their real record the whole file was refused as "declared differently from the frame", so they could not correct it. Now, when a contribution describes its own contributor (`author.id == contributor id`, a record that passes the ordinary own-record check: no `principalId` but its own) and the frame declares the same id differently *and gives it to no principal*, the contribution's record is used and an `AuthorshipWarning` (Python's `warnings`, naming the id) is issued: by `merge_contributions` for a direct caller, and by the store's `read` and `read_skipping` once, after the merge and never inside a file's trial, so a host that escalates warnings to errors sees the warning and does not mistake a good file for a broken one. It is decided before any file's signatures are checked, so the result does not depend on the order the contributions are read. A frame persona (a record with a `principalId` other than its own id) stays the frame's: a contribution that redeclares it differently is still refused, and it stays signable only by its principal, so a hand-made file named after a persona cannot relabel or sign as it (review finding F1 of #158, kept closed). One contribution redeclaring another's author record is still refused. Two pairs for one contributor id are refused up front. The warning reaches a developer or the CLI; it does not yet reach a connector user: that is a limit, recorded here, not a decision.

**2. A contributor's name is one the store would accept.** The roster of contributor ids, which a persona may not take, was every `.json` name in the contributions folder. The store's `check_id` refuses `:` (and anything beyond 1 to 64 letters, digits, `-`, `_`) on write, so no real contributor has such a name, and a half-written `contributions/ana:cfo.json` could evict Ana's real file by taking the id of her persona `ana:cfo`. The roster is now only the names that pass `check_id`. Such a file is not read: `read_skipping` names it in `skipped` with the reason, and the strict `read` refuses with a `MergeProblem` naming it, so it is never read past silently. A *valid* name whose file is broken still reserves its id (unchanged). Two consequences, accepted: a stray file no longer counts as a possible holder of a reference in the guards that refuse dropping a criterion or alternative (it is not read, so it holds none until renamed), and the strict `read` refuses on any such file, including a harmless one, where it used to read it as an empty contributor; the message says what to do. `author_collisions`, the merge-level backstop for two contributors' personas colliding, is unchanged and still tested directly.

**Tests changed.** `test_a_frame_author_cannot_be_redeclared_differently` now asserts the contributor's record wins, with the warning, and that an identical record warns of nothing; `test_read_skipping_leaves_out_both_sides_of_a_persona_clash` no longer reads a hand-made `ana:x.json` as a contributor and asserts the stray file is named and Ana's contribution is kept; the backstop it exercised is tested at the merge level.

### 2026-12-10 — a contributor's own record may override only `displayName` (#347)

- **Status:** accepted; narrows point 1 of the 2026-12-05 amendment
- **Date:** 2026-12-10
- **Deciders:** decided as recommended in #347 (reversible)

The 2026-12-05 rule let the contribution's whole record win, including `kind` and `agent`: a file for a frame-declared agent could describe itself as a human, and its assertions then counted as independent human judgments. Now only `displayName` comes from the contribution; every other field stays the frame's, with one exception that runs the other way: if either record says `agent`, the author is an agent. Neither file can make an agent count as a human. The file is still read and the `AuthorshipWarning` names the fields it ignored. `merge.reconciled_record` owns the rule, and `measures_write` and `measures_rescore_context` read the author through it.
