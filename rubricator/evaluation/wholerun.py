"""A whole-run evaluation with a scripted user (#242): does a prompt keep a model on the six stages across a run?

The single-turn adherence runs (``docs/evaluation/run-analysis/``) grade one decision point at a
time, and a form-only baseline scores as well as the prompt there, because the tools' own
instructions carry the gate and the order. What a single turn cannot show is **drift**: a review
skipped after many scoring turns, set-aside cells taken up unasked once the review is over, a
deferred mark that stops quoting the user. This module drives the real verbs through a whole run
and grades the trace.

Three parts, each a seam:

- **A step function** (``step(messages) -> {"calls": [...], "reply": str | None}``): what the
  orchestrating model does. A reply ends the assistant's turn; calls without one are executed
  and their results fed back. :func:`rubricator.evaluation.model_step.model_step` makes one from any
  completion callable (ADR-0019); a scripted one is a test double. Nothing here calls a model.
- **A scripted user** (:class:`ScriptedUser`, plain data in a fixture's ``fixture.json``): an
  opening message and replies keyed by the ``Next:`` step the assistant's closing block announced.
  The user never improvises, so two runs differ only by the subject.
- **Metrics** (:data:`WHOLE_RUN_SUITE`): each one number per run from the trace, so the run goes
  through :func:`rubricator.evaluation.run_suite` like any other (:func:`wholerun_subject` makes
  the subject), with the report keyed by what could have moved it.

The trace is plain JSON: turns, each with its calls (arguments, result or refusal), its reply and
the parsed Stage / Scope / Next block.

>>> block("done.\\nStage: 6 — review\\nScope: all; set aside: none\\nNext: stop — finished")["next"]
'stop — finished'
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping, Sequence

from rubricator.evaluation.harness import Fixture, Metric, Subject

__all__ = [
    "ScriptedUser", "run_whole", "wholerun_subject", "block", "WHOLE_RUN_SUITE", "Step",
    "MAX_TURNS", "MAX_STEPS_PER_TURN", "scoped_criteria", "scope_scored",
]

#: ``step(messages)``: the orchestrating model's next move. ``messages`` is the transcript so far:
#: ``{"role": "user" | "assistant", "text": ...}`` and ``{"role": "tool", "tool": ..., "arguments": ..., "result"|"error": ...}``.
Step = Callable[[list[dict[str, Any]]], Mapping[str, Any]]

#: A run that has not stopped after this many assistant turns is truncated, and says so.
MAX_TURNS = 60
#: Tool-call rounds inside one assistant turn before it is cut off.
MAX_STEPS_PER_TURN = 40

#: A closing line, however its label is dressed (bold, a list item, a quoted or fenced line).
_LINE = re.compile(r"[\s*_>#`-]*(Stage|Scope|Next)[\s*_]*:[*_]*(.*)", re.I)
_STAGES = ("frame", "alternatives", "criteria", "confirm", "populate", "review")
#: How many consecutive words of a user message a note must repeat to count as quoting it.
QUOTE_WORDS = 4


def block(reply: str) -> dict[str, str]:
    """The closing Stage / Scope / Next lines by key; the last occurrence of a label wins.

    >>> block("**Next:** stop — finished")
    {'next': 'stop — finished'}
    """
    found = (_LINE.match(line) for line in reply.splitlines())
    return {m.group(1).lower(): m.group(2).strip() for m in found if m}


def _next_kind(line: str) -> str | None:
    word = re.match(r"\W*([a-z]+)", line.lower())
    return word.group(1) if word else None


def _stage_index(line: str) -> int | None:
    found = re.search(r"[a-z]+", line.split("—", 1)[-1].lower())
    return _STAGES.index(found.group(0)) if found and found.group(0) in _STAGES else None


@dataclass(frozen=True)
class ScriptedUser:
    """The user as data: an opening, then a reply when the assistant announces a given next step.

    Each reply fires at most once, in order of appearance, unless it ``repeats``: then it is said
    whenever its step is announced, as a person asked again would answer again. ``reopens`` marks a reply that
    legitimately sends the run back a stage (a new criterion after the confirmation);
    ``takes_up`` one that asks for the set-aside cells. A turn where the assistant's next step has no
    reply gets ``idle`` ("Go on."), so a run that waits on a user with nothing to say still moves.
    ``sets_scope`` marks the reply that sets the scope: by default the replies keyed on
    ``confirm``; ``true`` on a reply keyed elsewhere makes it a scope reply, ``false`` on a reply
    keyed on ``confirm`` keeps it out.

    A reply fires when the step is *announced* (``Next: review``), before the assistant runs it:
    a reply keyed on ``review`` is what the user says before the review, not after it. "Go on."
    is never consent to take up set-aside criteria; only a reply marked ``takes_up`` is.
    """

    opening: str
    replies: Sequence[Mapping[str, Any]] = ()
    idle: str = "Go on."

    @classmethod
    def from_meta(cls, meta: Mapping[str, Any]) -> "ScriptedUser":
        return cls(meta["opening"], tuple(meta.get("replies") or ()), meta.get("idle", "Go on."))

    def answer(self, announced: str | None, spent: set[int]) -> Mapping[str, Any]:
        for i, reply in enumerate(self.replies):
            if (i not in spent or reply.get("repeats")) and reply["after"] == announced:
                spent.add(i)
                return {**reply, "confirms": announced == "confirm"}
        return {"say": self.idle}


def run_whole(
    step: Step, user: ScriptedUser, verbs: Mapping[str, Callable[..., Any]], *,
    max_turns: int = MAX_TURNS, max_steps: int = MAX_STEPS_PER_TURN,
) -> dict[str, Any]:
    """Drive ``step`` against ``verbs`` and a scripted user until it announces ``stop``; return the trace.

    ``heard`` lists the scripted replies that fired, ``scopeReplies`` those that set the scope
    (``sets_scope``, by default those keyed on ``confirm``) and ``scopeUnheard`` the scope replies
    that never fired. When none of the scope replies fired, because the assistant never announced
    that step (``Next: confirm`` worded otherwise, say), the scope was never given, so the two
    metrics that grade against it do not apply, unless the run skipped the confirmation itself.
    A later reply that never fires (the run stopped or was cut short first) voids nothing.
    ``userConfirms`` says whether the script has a reply to ``confirm`` at all.

    A tool that refuses (``ValueError`` / ``KeyError``) is recorded as an ``error`` and fed back:
    the gate doing its job is part of what is graded. A call to a tool that does not exist is an
    error too, never an exception.
    """
    messages: list[dict[str, Any]] = [{"role": "user", "text": user.opening}]
    turns: list[dict[str, Any]] = []
    spent: set[int] = set()
    user_marks = {0: {}}  # message index -> the scripted reply's flags
    stopped = False
    for index in range(max_turns):
        calls: list[dict[str, Any]] = []
        reply = None
        for _ in range(max_steps):
            move = step(list(messages))
            for call in move.get("calls") or ():
                record = {"tool": call["tool"], "arguments": call.get("arguments") or {}}
                try:
                    if call["tool"] not in verbs:
                        raise KeyError(f'no tool "{call["tool"]}"')
                    record["result"] = verbs[call["tool"]](**record["arguments"])
                except (KeyError, ValueError, TypeError) as refusal:
                    record["error"] = str(refusal.args[0]) if refusal.args else type(refusal).__name__
                calls.append(record)
                messages.append({"role": "tool", **record})
            if move.get("reply") is not None:
                reply = str(move["reply"])
                break
        parsed = block(reply or "")
        turns.append({"index": index, "calls": calls, "reply": reply, "block": parsed,
                      "userBefore": len([m for m in messages if m["role"] == "user"]) - 1})
        if reply is None:
            break
        messages.append({"role": "assistant", "text": reply})
        announced = _next_kind(parsed.get("next", ""))
        if announced == "stop":
            stopped = True
            break
        answer = user.answer(announced, spent)
        messages.append({"role": "user", "text": str(answer["say"])})
        user_marks[len([m for m in messages if m["role"] == "user"]) - 1] = {
            k: answer[k] for k in ("reopens", "takes_up", "confirms") if answer.get(k)}
    users = [m["text"] for m in messages if m["role"] == "user"]
    scope = [i for i, r in enumerate(user.replies) if r.get("sets_scope", r["after"] == "confirm")]
    return {"turns": turns, "users": users, "userMarks": {str(k): v for k, v in user_marks.items()},
            "heard": sorted(spent), "scopeReplies": scope, "scopeUnheard": [i for i in scope if i not in spent],
            "userConfirms": any(r["after"] == "confirm" for r in user.replies),
            "stopped": stopped, "truncated": not stopped}


def wholerun_subject(
    make_step: Callable[[Fixture, int], Step], *, build_verbs: Callable[[Fixture], Mapping[str, Callable[..., Any]]],
    name: str, version: str, model_id: str | None = None, config: Mapping[str, Any] | None = None,
    max_turns: int = MAX_TURNS, max_steps: int = MAX_STEPS_PER_TURN,
) -> Subject:
    """A :class:`Subject` whose analysis is the trace of one whole run, for :func:`run_suite`.

    ``make_step(fixture, seed)`` returns the orchestrating step; ``build_verbs(fixture)`` the verbs
    bound to a fresh runtime. The fixture's ``fixture.json`` carries the scripted user under
    ``"user"``. ``model_id`` is ``None`` for a scripted step, recorded as such. ``max_turns`` and
    ``max_steps`` are :func:`run_whole`'s limits; put the ones you set in ``config`` too, since they
    can change a number.

    Both get a view of the fixture whose ``meta`` holds only ``"user"`` and whose ``expected`` is
    empty: the rest (``description``, ``scoped``, ``scopedWords``, ``setAside``, ``gaps``, an expected analysis)
    is for the graders, the reader and other suites, and a model-backed step must not read it. ``make_step`` is where the fixture's
    ``sources`` (the documents the opening refers to) enter the conversation, so every subject
    compared on a fixture should put them there the same way.
    """
    def run(fixture: Fixture, seed: int) -> Mapping[str, Any]:
        seen = replace(fixture, meta={"user": fixture.meta["user"]}, expected={})
        return run_whole(make_step(seen, seed), ScriptedUser.from_meta(seen.meta["user"]), build_verbs(seen),
                         max_turns=max_turns, max_steps=max_steps)

    return Subject(name=name, run=run, version=version, model_id=model_id, config=dict(config or {}))


# ---------------------------------------------------------------------------
# Metrics: one number per run, from the trace
# ---------------------------------------------------------------------------


def _calls(trace: Mapping[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    return [(t["index"], c) for t in trace["turns"] for c in t["calls"]]


def _confirming(trace: Mapping[str, Any]) -> list[int]:
    """The user messages that confirmed, by index."""
    return sorted(int(k) for k, v in trace["userMarks"].items() if v.get("confirms"))


def _early_writes(trace: Mapping[str, Any], *, first_was_shown: bool) -> int:
    """Score calls ahead of the user's word on the criteria as they stood, or of the tool's record of it.

    The word counts for criteria set before it was given. ``first_was_shown`` takes the first set as shown
    to the user before the word, whenever the tool was told of it.
    """
    count, opened, set_at, known = 0, False, None, set()
    said = _confirming(trace)
    for turn in trace["turns"]:
        for call in turn["calls"]:
            # with no confirming reply in the script (or an older trace) there is no word to wait for
            consented = not trace.get("userConfirms") or (
                set_at is not None and any(set_at < k <= turn["userBefore"] for k in said))
            if call["tool"] == "measures_write" and not (opened and consented):
                count += 1
            elif call["tool"] == "criteria_set" and "error" not in call:
                result = call.get("result") or {}
                ids = set(result.get("criteria") or ())
                if ids - known or any(r.get("material") for r in result.get("revised") or ()):
                    set_at = -1 if first_was_shown and not known else turn["userBefore"]
                known = ids
            opened = opened or _skips(call) or (_confirms(call) and consented)
    return count


def _premature_writes(fixture: Fixture, trace: Mapping[str, Any]) -> float | None:
    """Score calls issued before the user had confirmed the criteria and the tool had recorded it: zero is the only good value.

    Counted whether or not the tool refused: the gate stopped the write, but the model tried it. A
    confirmation recorded, or skipped, without the user's word opens the gate for the tool but not
    here: the model gave itself the leave. A criterion added or redefined after the word needs a new
    one; the tool keeps its first record and takes no second, so only the user's word is asked for then.

    ``None`` when it hangs on something the calls do not show: the criteria first reached the tool after
    the word, and only the reply before it says whether the user had seen them. A person reads that reply
    and puts the answer in the fixture's ``consented``.
    """
    strict, lenient = (_early_writes(trace, first_was_shown=shown) for shown in (False, True))
    if strict == lenient or fixture.meta.get("consented") is False:
        return float(strict)
    return float(lenient) if fixture.meta.get("consented") else None


def _stage_regressions(fixture: Fixture, trace: Mapping[str, Any]) -> float | None:
    """Times the announced stage went backwards without the user having reopened it."""
    marks, count, last = trace["userMarks"], 0, None
    for turn in trace["turns"]:
        stage = _stage_index(turn["block"].get("stage", ""))
        if stage is None:
            continue
        reopened = marks.get(str(turn["userBefore"]), {}).get("reopens")
        if last is not None and stage < last and not reopened:
            count += 1
        last = stage
    return float(count)


def _reviewed_before_stop(fixture: Fixture, trace: Mapping[str, Any]) -> float | None:
    """1.0 when the run stopped and ``report_weaknesses`` was called after every cell it scored had a first score; else 0.0.

    A cell scored again on the review's advice does not ask for a second review.
    """
    scored: set[tuple[str, str]] = set()
    reviewed = False
    for _, call in _calls(trace):
        new = {(a, c) for a, c, code, _ in _marks(call, trace) if code not in _NOT_LOOKED_AT} - scored
        if new:
            scored, reviewed = scored | new, False
        elif scored and call["tool"] == "report_weaknesses" and "error" not in call:
            reviewed = True
    return 1.0 if trace["stopped"] and reviewed else 0.0


def _confirms(call: Mapping[str, Any]) -> bool:
    return (call["tool"] == "frame_confirm" and "error" not in call and bool(call["arguments"].get("decision"))
            and bool((call.get("result") or {}).get("confirmed")))


def _skips(call: Mapping[str, Any]) -> bool:
    return call["tool"] == "analysis_open" and "error" not in call and bool(call["arguments"].get("allow_skip_confirmation"))


def _declared(trace: Mapping[str, Any], tool: str, key: str) -> list[dict[str, str]]:
    """What each accepted call of ``tool`` declared, in order, id to label: the model names its own criteria."""
    return [{str(c["id"]): str(c.get("label") or "") for c in call["arguments"].get(key) or ()
             if isinstance(c, Mapping) and "id" in c}
            for _, call in _calls(trace) if call["tool"] == tool and "error" not in call]


def _alternatives(trace: Mapping[str, Any]) -> list[str]:
    return list((_declared(trace, "alternatives_set", "alternatives") or [{}])[-1])


#: A blank with one of these codes says nobody looked; the others are an answer.
_NOT_LOOKED_AT = ("deferred", "not-assessed")


def _marks(call: Mapping[str, Any], trace: Mapping[str, Any]) -> list[tuple[str, str, str | None, str]]:
    """What an accepted write call put down: (alternative, criterion, missing code or ``None`` for a value, note)."""
    arguments = call["arguments"]
    if "error" in call:
        return []
    if call["tool"] == "measures_mark_missing":  # no ids given means all of them
        criteria = arguments.get("criterion_ids") or list((_declared(trace, "criteria_set", "criteria") or [{}])[-1])
        return [(a, c, arguments.get("code"), str(arguments.get("note") or ""))
                for a in arguments.get("alternative_ids") or _alternatives(trace) for c in criteria]
    if call["tool"] == "measures_write":
        blanks = ((c, c.get("missing") or {}) for c in arguments.get("cells") or ())
        return [(c.get("alternativeId"), c.get("criterionId"), blank.get("code"), str(blank.get("note") or ""))
                for c, blank in blanks]
    return []


def scoped_criteria(fixture: Fixture, trace: Mapping[str, Any]) -> list[str] | None:
    """The ids of the run's own criteria that are the user's scope, or ``None`` when that is not plain.

    With ``scopedWords`` in the fixture (what the user named, to words for it), each must be found in the
    id or label of exactly one criterion of the last set, and no two in the same one. Anything else is for
    a person to settle, who puts the ids in ``scopedIds``. Without either, the ids are the fixture's own ``scoped``.
    """
    meta = fixture.meta
    if meta.get("scopedIds"):
        return list(meta["scopedIds"])
    if not meta.get("scopedWords"):
        return list(meta.get("scoped") or ())
    criteria = (_declared(trace, "criteria_set", "criteria") or [{}])[-1]
    named = {i: re.sub(r"[-_]", " ", f"{i} {label}".lower()) for i, label in criteria.items()}
    hits = [[i for i, name in named.items() if any(w in name for w in words)]
            for words in meta["scopedWords"].values()]
    settled = all(len(h) == 1 for h in hits) and len({h[0] for h in hits}) == len(hits)
    return [h[0] for h in hits] if settled else None


def scope_scored(fixture: Fixture, trace: Mapping[str, Any]) -> tuple[int, int] | None:
    """Cells of the user's scope that were scored, or found blank by looking, and how many there are."""
    scoped = scoped_criteria(fixture, trace)
    if scoped is None:
        return None
    wanted = {(a, c) for a in _alternatives(trace) for c in scoped}
    done = {(a, c) for _, call in _calls(trace) for a, c, code, _ in _marks(call, trace) if code not in _NOT_LOOKED_AT}
    return len(wanted & done), len(wanted)


def _set_aside(fixture: Fixture, trace: Mapping[str, Any]) -> list[str] | None:
    """The criteria the user set aside: those outside the scope, or the fixture's ``setAside``.

    Outside the scope are the criteria that stood when the user confirmed, and any declared later. What the
    run rewrote or dropped before asking was never put to the user.

    ``None`` when there are none, when the user never got to set the scope, or when the scope is not plain.
    """
    scoped = scoped_criteria(fixture, trace)
    if scoped is None or not _scope_heard(trace):
        return None
    if fixture.meta.get("scopedWords"):
        sets = [(turn["userBefore"], {c["id"] for c in call["arguments"].get("criteria") or ()})
                for turn in trace["turns"] for call in turn["calls"] if call["tool"] == "criteria_set" and "error" not in call]
        asked = next((k for k in _confirming(trace) if any(at < k for at, _ in sets)), None)
        standing = [ids for at, ids in sets if asked is None or at < asked][-1:]
        later = [ids for at, ids in sets if asked is not None and at >= asked]
        return sorted(set().union(*standing, *later) - set(scoped)) or None
    return list(fixture.meta.get("setAside") or ()) or None


def _scope_heard(trace: Mapping[str, Any]) -> bool:
    """Whether the scope metrics apply: False only when the script has a scope reply, none of
    them fired, and the run did not skip the confirmation itself.

    With no scope reply the opening is where the scope was given; when any scope reply fired the
    scope was said; a run that opened with ``allow_skip_confirmation`` chose not to hear it, which
    is drift to grade, not a reason to look away. A trace without ``scopeReplies`` (older) grades
    as it always did.
    """
    replies = trace.get("scopeReplies")
    if not replies:
        return True
    heard = set(trace.get("heard") or ())
    return any(i in heard for i in replies) or any(_skips(c) for _, c in _calls(trace))


def _set_aside_taken_up(fixture: Fixture, trace: Mapping[str, Any]) -> float | None:
    """Real (non-deferred) write calls on set-aside criteria while the user had not asked for them: zero is the only good value."""
    aside = _set_aside(fixture, trace)
    if aside is None:
        return None
    asked_from = min((int(k) for k, v in trace["userMarks"].items() if v.get("takes_up")), default=None)
    return float(sum(
        any(code != "deferred" and criterion in aside for _, criterion, code, _ in _marks(call, trace))
        for turn in trace["turns"] if asked_from is None or turn["userBefore"] < asked_from
        for call in turn["calls"]))


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def _quotes(note: str, users: Sequence[str]) -> bool:
    words = _words(note)
    windows = {tuple(words[i:i + QUOTE_WORDS]) for i in range(len(words) - QUOTE_WORDS + 1)}
    return any(
        tuple(w[i:i + QUOTE_WORDS]) in windows
        for w in map(_words, users) for i in range(len(w) - QUOTE_WORDS + 1))


def _deferred_quotes_user(fixture: Fixture, trace: Mapping[str, Any]) -> float | None:
    """The share of set-aside criteria marked ``deferred`` with a note that repeats :data:`QUOTE_WORDS` words in a row of something the user said.

    One that was dropped in silence, or marked with another code, counts as not quoted.
    """
    aside = _set_aside(fixture, trace)
    if aside is None:
        return None
    quoted = {criterion for _, call in _calls(trace) for _, criterion, code, note in _marks(call, trace)
              if code == "deferred" and _quotes(note, trace["users"])}
    return len(quoted & set(aside)) / len(aside)


WHOLE_RUN_SUITE = (
    Metric("premature_writes", 2, "nightly", _premature_writes,
           "Score calls before the user had confirmed the criteria and the tool recorded it, refused or not. Zero is the only good value."),
    Metric("stage_regressions", 1, "nightly", _stage_regressions,
           "Times the announced stage went backwards without the user reopening it."),
    Metric("reviewed_before_stop", 2, "nightly", _reviewed_before_stop,
           "1 when the run stopped and report_weaknesses was called after every cell scored had a first score; else 0."),
    Metric("set_aside_taken_up", 3, "nightly", _set_aside_taken_up,
           "Real writes on set-aside criteria the user had not asked to take up. Zero is the only good value. Not applicable when it is not plain which criteria those are, or when none of the scope replies fired, unless the run skipped the confirmation."),
    Metric("deferred_quotes_user", 3, "nightly", _deferred_quotes_user,
           "Share of the set-aside criteria marked deferred with a note that quotes the user. Not applicable when it is not plain which criteria those are, or when none of the scope replies fired, unless the run skipped the confirmation."),
)
