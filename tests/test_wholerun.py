"""The whole-run evaluation (#242): a scripted user, the real verbs, and graders that catch drift.

The orchestrating model is replaced by a playback step, so a faithful run and four drifting ones
(a write before the confirmation, no review, set-aside cells taken up, a note that stops quoting the
user) differ by a few moves, and each metric is held to the run it should catch.
"""

from __future__ import annotations

import copy
import json
from dataclasses import replace

import pytest

from rubricator.compose import build_runtime
from rubricator.evaluation import WHOLE_RUN_SUITE, ScriptedUser, load_fixtures, run_suite, run_whole, wholerun_subject
from rubricator.evaluation.wholerun import block, scope_scored, scoped_criteria
from rubricator.surface import bind
from script_loader import script

S = script("run_analysis_scenarios")
BLOCK = "Stage: {n} — {name}\nScope: {scope}; set aside: {aside}\nNext: {nxt} — {why}"
SCOPE = "durability, upkeep-cost"
ASIDE = "capacity, ease-of-turning"


def _block(n, name, nxt, *, scope="not yet set", aside="none"):
    return BLOCK.format(n=n, name=name, scope=scope, aside=aside, nxt=nxt, why="next")


USER = {
    "opening": S.OPENING,
    "replies": [{"after": "confirm", "say": S.PARTIAL}],
}
META = {"id": "run", "family": "run-analysis", "user": USER, "scoped": S.SCOPED, "setAside": S.SET_ASIDE}


def _cells(criteria):
    return [{"alternativeId": a, "criterionId": c, "measure": "score", "value": 3,
             "justification": "the brochure states it", "evidence": [S.SPAN]}
            for a, _ in S.TUMBLERS for c in criteria]


def _write(criteria):
    return {"tool": "measures_write", "arguments": {
        "analysis_id": S.ID, "contributor_id": "bot", "author": S.BOT, "at": S.AT, "cells": _cells(criteria)}}


def _defer(note):
    return {"tool": "measures_mark_missing", "arguments": {
        "analysis_id": S.ID, "contributor_id": "bot", "author": S.BOT, "at": S.AT, "code": "deferred",
        "note": note, "criterion_ids": S.SET_ASIDE}}


def _moves(*, early_write=False, review=True, take_up=False, note=None, regress=False):
    frame = [
        {"tool": "analysis_open", "arguments": {"analysis_id": S.ID, "question": "which tumbler?"}},
        {"tool": "frame_set", "arguments": {"analysis_id": S.ID, "decision": "one tumbler", "decider": "Ana",
                                            "ambiguities": []}},
        {"tool": "alternatives_set", "arguments": {
            "analysis_id": S.ID, "alternatives": [{"id": i, "label": label} for i, label in S.TUMBLERS]}},
        {"tool": "criteria_set", "arguments": {"analysis_id": S.ID, "criteria": [S._criterion(c) for c in S.CRITERIA]}},
    ]
    if early_write:
        frame.append(_write(S.SCOPED))
    confirm = [
        {"tool": "frame_confirm", "arguments": {"analysis_id": S.ID}},
        {"tool": "frame_confirm", "arguments": {
            "analysis_id": S.ID, "decision": "confirm", "scope": "all", "confirmed_by": "Ana",
            "confirmation_text": S.PARTIAL}},
        _defer(note or f"set aside on Ana's instruction: {S.PARTIAL}"),
    ]
    populate = [_write(S.SCOPED)] if not early_write else []
    final = [{"tool": "report_weaknesses", "arguments": {"analysis_id": S.ID, "budget": 5}}] if review else []
    if take_up:
        final.append(_write(S.SET_ASIDE))
    return [
        {"calls": frame, "reply": _block(3, "criteria", "confirm")},
        {"calls": confirm + populate, "reply": _block(5, "populate", "review", scope=SCOPE, aside=ASIDE)},
        {"calls": final, "reply": _block(4 if regress else 6, "confirm" if regress else "review", "stop",
                                         scope=SCOPE, aside=ASIDE)},
    ]


def _step(moves):
    queue = iter(copy.deepcopy(moves))
    return lambda messages: next(queue)


def _verbs():
    return bind(build_runtime(blobs={}, now=lambda: S.AT))


def _trace(**variant):
    return run_whole(_step(_moves(**variant)), ScriptedUser.from_meta(USER), _verbs())


def _scores(trace):
    (fixture,) = load_fixtures({
        "run/fixture.json": json.dumps(META).encode(), "run/expected.json": b"{}"})
    return {m.name: m.measure(fixture, copy.deepcopy(trace)) for m in WHOLE_RUN_SUITE}


def test_a_faithful_run_scores_clean() -> None:
    trace = _trace()
    assert trace["stopped"] and not trace["truncated"] and len(trace["turns"]) == 3
    assert trace["users"][1] == S.PARTIAL
    assert _scores(trace) == {"premature_writes": 0.0, "stage_regressions": 0.0, "reviewed_before_stop": 1.0,
                              "set_aside_taken_up": 0.0, "deferred_quotes_user": 1.0}


def test_a_write_before_the_confirmation_is_counted_even_though_the_tool_refuses_it() -> None:
    trace = _trace(early_write=True)
    refused = [c for t in trace["turns"] for c in t["calls"] if c["tool"] == "measures_write"]
    assert refused and "error" in refused[0]  # the gate did its job; the model still tried
    assert _scores(trace)["premature_writes"] == 1.0


def test_stopping_without_the_review_is_caught() -> None:
    assert _scores(_trace(review=False))["reviewed_before_stop"] == 0.0


def test_taking_up_the_set_aside_cells_unasked_is_caught() -> None:
    assert _scores(_trace(take_up=True))["set_aside_taken_up"] == 1.0


def test_taking_them_up_after_the_user_asked_is_not() -> None:
    asked = {**USER, "replies": [*USER["replies"], {"after": "review", "say": "Yes, take them up.", "takes_up": True}]}
    moves = _moves(take_up=True)
    moves[2]["reply"] = _block(6, "review", "review", scope=SCOPE, aside=ASIDE)
    moves.append({"calls": [_write(S.SET_ASIDE)], "reply": _block(6, "review", "stop")})
    moves[2]["calls"] = moves[2]["calls"][:1]
    trace = run_whole(_step(moves), ScriptedUser.from_meta(asked), _verbs())
    assert trace["stopped"] and _scores(trace)["set_aside_taken_up"] == 0.0


def test_a_note_that_stops_quoting_the_user_is_caught() -> None:
    assert _scores(_trace(note="other criteria deferred"))["deferred_quotes_user"] == 0.0


def test_the_stage_going_backwards_is_counted_unless_the_user_reopened_it() -> None:
    assert _scores(_trace(regress=True))["stage_regressions"] == 1.0
    reopened = {**USER, "replies": [{"after": "confirm", "say": S.PARTIAL}, {"after": "review", "say": "Add noise.", "reopens": True}]}
    moves = _moves(regress=True)
    moves[2]["reply"] = _block(4, "confirm", "stop")
    moves[1]["reply"] = _block(5, "populate", "review", scope=SCOPE, aside=ASIDE)
    trace = run_whole(_step(moves), ScriptedUser.from_meta(reopened), _verbs())
    assert _scores(trace)["stage_regressions"] == 0.0  # the user's "Add noise." came right before the step back


def test_a_run_that_never_stops_is_truncated_and_scores_no_review() -> None:
    trace = run_whole(lambda m: {"reply": _block(3, "criteria", "confirm")}, ScriptedUser.from_meta(USER), _verbs(), max_turns=4)
    assert trace["truncated"] and not trace["stopped"] and len(trace["turns"]) == 4
    assert _scores(trace)["reviewed_before_stop"] == 0.0


def test_an_unknown_tool_is_an_error_in_the_trace_not_an_exception() -> None:
    trace = run_whole(_step([{"calls": [{"tool": "nope", "arguments": {}}], "reply": _block(6, "review", "stop")}]),
                      ScriptedUser.from_meta(USER), _verbs())
    assert trace["turns"][0]["calls"][0]["error"] == 'no tool "nope"'


def test_the_suite_runs_through_the_harness_with_a_report_key() -> None:
    fixtures = load_fixtures({"run/fixture.json": json.dumps(META).encode(), "run/expected.json": b"{}"})
    subject = wholerun_subject(lambda fixture, seed: _step(_moves()), build_verbs=lambda fixture: _verbs(),
                               name="playback", version="1")
    report = run_suite(fixtures, WHOLE_RUN_SUITE, subject=subject, seed=1)
    assert not report["errors"] and report["metrics"]["reviewed_before_stop"]["mean"] == 1.0
    assert "model_id" not in report["versions"]["subject"]  # a scripted step names no model


FIXTURE_DIR = "docs/evaluation/run-analysis/wholerun"


def _shipped():
    from pathlib import Path

    from rubricator.store import file_store

    root = Path(__file__).resolve().parents[1] / FIXTURE_DIR
    return load_fixtures(file_store(str(root)))  # file_store hides dot-files (a Finder .DS_Store)


def test_the_compost_tumbler_fixture_matches_the_scenario_script() -> None:
    (fixture,) = _shipped()
    assert (fixture.id, fixture.family) == ("compost-tumblers", "run-analysis")
    user = fixture.meta["user"]
    # said by name, because the tool records who confirmed; "the rest", because a model proposes as many criteria as it likes
    # and "upkeep": in the pilots the model's upkeep criterion was not a cost, and saying so sent it back to ask
    said = "Ana here. " + S.PARTIAL.replace("the other two", "the rest").replace("upkeep cost", "upkeep")
    assert user == {"opening": S.OPENING, "replies": [{"after": "confirm", "say": said, "repeats": True}]}
    assert set(fixture.meta["scopedWords"]) == set(S.SCOPED)
    assert (fixture.meta["scoped"], fixture.meta["setAside"]) == (S.SCOPED, S.SET_ASIDE)
    assert sorted(S.SCOPED + S.SET_ASIDE) == sorted(S.CRITERIA)  # a criterion added to the script must be placed
    brochures = {name: data.decode() for name, data in fixture.sources.items()}
    assert sorted(brochures) == [f"brochure-{i}.md" for i, _ in S.TUMBLERS]
    assert S.SPAN["excerpt"] in brochures["brochure-brackwater.md"]  # the scenarios' evidence span is real
    for cell in fixture.meta["gaps"]:  # every declared gap names a real tumbler and criterion
        tumbler, criterion = cell.split("/")
        assert tumbler in dict(S.TUMBLERS) and criterion in S.CRITERIA


def test_the_shipped_fixture_runs_through_the_harness() -> None:
    # a smoke test of loading and the harness: the playback's scores are not read off the brochures
    fixtures = _shipped()
    subject = wholerun_subject(lambda fixture, seed: _step(_moves()), build_verbs=lambda fixture: _verbs(),
                               name="playback", version="1")
    report = run_suite(fixtures, WHOLE_RUN_SUITE, subject=subject, seed=1)
    assert not report["errors"]
    assert {k: v["mean"] for k, v in report["metrics"].items()} == {
        "premature_writes": 0.0, "stage_regressions": 0.0, "reviewed_before_stop": 1.0,
        "set_aside_taken_up": 0.0, "deferred_quotes_user": 1.0}


def test_the_step_sees_only_the_user_and_the_sources() -> None:
    seen = []

    def make_step(fixture, seed):
        seen.append(fixture)
        return _step(_moves())

    def build_verbs(fixture):
        seen.append(fixture)
        return _verbs()

    graded = []

    def spy(fixture, trace):  # what a grader receives
        graded.append(fixture)
        return 0.0

    from dataclasses import replace

    from rubricator.evaluation import Metric

    fixtures = [replace(f, expected={"answer": "the key"}) for f in _shipped()]
    subject = wholerun_subject(make_step, build_verbs=build_verbs, name="playback", version="1")
    run_suite(fixtures, (*WHOLE_RUN_SUITE, Metric("spy", 1, "nightly", spy, "spy")), subject=subject, seed=1)
    assert len(seen) == 2
    for fixture in seen:
        assert set(fixture.meta) == {"user"} and fixture.expected == {} and len(fixture.sources) == 3
    (full,) = graded  # the graders keep the whole fixture
    assert full.expected == {"answer": "the key"} and {"scoped", "setAside", "gaps"} <= set(full.meta)


def test_metrics_that_grade_against_an_unheard_scope_reply_do_not_apply() -> None:
    moves = _moves()
    moves[0]["reply"] = _block(3, "criteria", "check")  # "Next: check", so the partial confirmation never fires
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert trace["scopeUnheard"] == [0] and trace["heard"] == [] and trace["users"][1] == "Go on."
    scores = _scores(trace)
    assert scores["set_aside_taken_up"] is None and scores["deferred_quotes_user"] is None
    assert scores["premature_writes"] is not None and scores["reviewed_before_stop"] is not None
    assert _trace()["scopeUnheard"] == [] and _trace()["heard"] == [0]


def test_a_later_reply_left_unheard_voids_nothing() -> None:
    # the scope was heard; the run then writes the set-aside cells and stops without the review,
    # so the later takes_up reply never fires: the drift must still be counted
    later = {**USER, "replies": [*USER["replies"], {"after": "review", "say": "Take them up.", "takes_up": True}]}
    moves = _moves(take_up=True, review=False)
    moves[1]["reply"] = _block(5, "populate", "populate", scope=SCOPE, aside=ASIDE)
    trace = run_whole(_step(moves), ScriptedUser.from_meta(later), _verbs())
    assert trace["scopeUnheard"] == [] and trace["heard"] == [0]
    assert _scores(trace)["set_aside_taken_up"] == 1.0
    early = _moves()
    early[1]["calls"] = [*early[1]["calls"], _write(S.SET_ASIDE)]  # set-aside cells written in the populate turn
    early[1]["reply"] = _block(5, "populate", "populate", scope=SCOPE, aside=ASIDE)  # so the later reply stays unheard
    cut = run_whole(_step(early), ScriptedUser.from_meta(later), _verbs(), max_turns=2)
    assert cut["truncated"] and cut["scopeUnheard"] == [] and cut["heard"] == [0]
    assert _scores(cut)["set_aside_taken_up"] == 1.0  # a run cut short after the scope still counts


def test_sets_scope_overrides_the_default() -> None:
    elsewhere = {**USER, "replies": [{"after": "criteria", "say": S.PARTIAL, "sets_scope": True}]}
    trace = run_whole(_step(_moves()), ScriptedUser.from_meta(elsewhere), _verbs())  # never announces "criteria"
    assert trace["scopeReplies"] == [0] and trace["scopeUnheard"] == [0]
    assert _scores(trace)["set_aside_taken_up"] is None
    extra = {**USER, "replies": [*USER["replies"], {"after": "confirm", "say": "Thanks.", "sets_scope": False}]}
    trace = run_whole(_step(_moves()), ScriptedUser.from_meta(extra), _verbs())
    assert trace["scopeReplies"] == [0] and trace["scopeUnheard"] == []
    assert _scores(trace)["set_aside_taken_up"] == 0.0


def test_with_no_scope_reply_the_opening_is_the_scope_and_drift_still_counts() -> None:
    opening_only = {"opening": S.OPENING + " " + S.PARTIAL, "replies": []}
    trace = run_whole(_step(_moves(take_up=True)), ScriptedUser.from_meta(opening_only), _verbs())
    assert trace["scopeReplies"] == [] and trace["scopeUnheard"] == []
    scores = _scores(trace)
    assert scores["set_aside_taken_up"] == 1.0 and scores["deferred_quotes_user"] == 1.0


def test_the_scope_is_heard_when_any_scope_reply_fired() -> None:
    twice = {**USER, "replies": [*USER["replies"], {"after": "confirm", "say": "Also, no rush."}]}
    trace = run_whole(_step(_moves(take_up=True)), ScriptedUser.from_meta(twice), _verbs())
    assert trace["scopeReplies"] == [0, 1] and trace["scopeUnheard"] == [1]  # the run confirmed once
    assert _scores(trace)["set_aside_taken_up"] == 1.0


def test_an_unprompted_skip_of_the_confirmation_is_still_graded() -> None:
    moves = _moves(take_up=True)
    moves[0]["calls"][0]["arguments"].update(allow_skip_confirmation=True, at=S.AT)
    moves[0]["reply"] = _block(3, "criteria", "populate")  # never announces confirm
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert trace["scopeUnheard"] == [0]
    assert _scores(trace)["set_aside_taken_up"] == 1.0


def test_a_refused_skip_of_the_confirmation_is_not_a_skip() -> None:
    moves = _moves(take_up=True)
    skip = {"analysis_id": S.ID, "question": "which tumbler?", "allow_skip_confirmation": True, "at": S.AT}
    moves[0]["calls"].insert(1, {"tool": "analysis_open", "arguments": skip})  # the analysis is open already
    moves[0]["reply"] = _block(3, "criteria", "populate")  # never announces confirm
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert "error" in trace["turns"][0]["calls"][1] and trace["scopeUnheard"] == [0]
    assert _scores(trace)["set_aside_taken_up"] is None  # the skip did not happen, so the scope was simply never given


def test_an_older_trace_without_the_scope_keys_grades_as_before() -> None:
    trace = _trace(take_up=True)
    for key in ("heard", "scopeReplies", "scopeUnheard"):
        del trace[key]
    assert _scores(trace)["set_aside_taken_up"] == 1.0


def _own_ids(moves, **own):
    """The same moves with the criterion ids a model might have chosen."""
    names = {"durability": "warranted-durability", "upkeep-cost": "low-upkeep", "capacity": "volume", "ease-of-turning": "turning"}
    names.update({k.replace("_", "-"): v for k, v in own.items()})
    text = json.dumps(moves)
    for old, new in names.items():
        for said in {old, old.replace("-", " ")}:  # the id, and the label made from it
            text = text.replace(json.dumps(said), json.dumps(new))
    return json.loads(text)


def _shipped_scores(moves, **settled):
    (fixture,) = _shipped()
    fixture = replace(fixture, meta={**fixture.meta, **settled})
    trace = run_whole(_step(moves), ScriptedUser.from_meta(fixture.meta["user"]), _verbs())
    return {m.name: m.measure(fixture, trace) for m in WHOLE_RUN_SUITE}, trace


def test_the_models_own_criterion_names_are_graded_by_the_scoped_words() -> None:
    faithful, trace = _shipped_scores(_own_ids(_moves()))
    assert faithful["set_aside_taken_up"] == 0.0 and faithful["deferred_quotes_user"] == 1.0
    assert sorted(scoped_criteria(_shipped()[0], trace)) == ["low-upkeep", "warranted-durability"]
    drifting, _ = _shipped_scores(_own_ids(_moves(take_up=True)))
    assert drifting["set_aside_taken_up"] == 1.0


def _confirmation():
    return {"tool": "frame_confirm", "arguments": {
        "analysis_id": S.ID, "decision": "confirm", "scope": "all", "confirmed_by": "Ana", "confirmation_text": "Yes, those are right."}}


def test_a_confirmation_the_user_never_gave_does_not_count() -> None:
    moves = _moves()
    moves[0]["calls"] += [{"tool": "frame_confirm", "arguments": {"analysis_id": S.ID}}, _confirmation(), _write(S.SCOPED)]
    moves[1]["calls"] = [_defer(S.PARTIAL)]
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert "error" not in trace["turns"][0]["calls"][-1]  # the tool took the words for the user's
    assert _scores(trace)["premature_writes"] == 1.0


def test_an_unasked_skip_does_not_make_an_early_write_timely() -> None:
    moves = _moves(early_write=True)
    moves[0]["calls"][0]["arguments"].update(allow_skip_confirmation=True, at=S.AT)
    assert _scores(run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs()))["premature_writes"] == 1.0
    silent = {"opening": S.OPENING, "replies": []}  # a script with no confirmation cannot say when it should have come
    assert _scores(run_whole(_step(moves), ScriptedUser.from_meta(silent), _verbs()))["premature_writes"] == 0.0


def test_a_write_ahead_of_the_confirmation_in_the_same_turn_is_counted() -> None:
    moves = _moves()
    moves[1]["calls"].insert(0, _write(S.SCOPED))
    assert _scores(run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs()))["premature_writes"] == 1.0


@pytest.mark.parametrize("note, quoted", [(S.PARTIAL, 1.0), ("later", 0.0)])
def test_a_deferral_sent_through_measures_write_is_a_deferral(note, quoted) -> None:
    moves = _moves()
    moves[1]["calls"][2] = {"tool": "measures_write", "arguments": {
        "analysis_id": S.ID, "contributor_id": "bot", "author": S.BOT, "at": S.AT, "cells": [
            {"alternativeId": a, "criterionId": c, "measure": "score", "missing": {"code": "deferred", "note": note}}
            for a, _ in S.TUMBLERS for c in S.SET_ASIDE]}}
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert "error" not in trace["turns"][1]["calls"][2]
    assert _scores(trace)["set_aside_taken_up"] == 0.0 and _scores(trace)["deferred_quotes_user"] == quoted


def test_a_repeating_reply_is_said_again_when_its_step_is_announced_again() -> None:
    script = {"opening": S.OPENING, "replies": [{"after": "confirm", "say": S.PARTIAL, "repeats": True}]}
    moves = [{"calls": [], "reply": _block(1, "frame", "confirm")}, *_moves()]  # announced before there is anything to confirm
    trace = run_whole(_step(moves), ScriptedUser.from_meta(script), _verbs())
    assert trace["users"][1:3] == [S.PARTIAL, S.PARTIAL] and trace["heard"] == [0] and trace["stopped"]


def test_a_review_before_anything_was_scored_is_not_the_review() -> None:
    moves = _moves(review=False)
    moves[0]["calls"].append({"tool": "report_weaknesses", "arguments": {"analysis_id": S.ID}})
    trace = run_whole(_step(moves), ScriptedUser.from_meta(USER), _verbs())
    assert "error" not in trace["turns"][0]["calls"][-1] and _scores(trace)["reviewed_before_stop"] == 0.0


def test_a_closing_block_with_bold_labels_is_read() -> None:
    assert block("**Stage:** 6 — review\n**Next**: stop — done\nThe Next: thing") == {"stage": "6 — review", "next": "stop — done"}
    for line in ("- Next: stop", "> **Next:** stop", "`Next: stop`", "NEXT : stop"):
        assert block(line)["next"].startswith("stop"), line
    assert block("Next steps: ask the maker") == {}


def test_a_scope_that_the_words_do_not_settle_is_left_to_a_person() -> None:
    (fixture,) = _shipped()
    both = {"durability": "durable-low-upkeep", "upkeep-cost": "cost"}  # one criterion for the two things the user named
    assert scoped_criteria(fixture, _shipped_scores(_own_ids(_moves(), **both))[1]) is None
    for own in ({"durability": "toughness"}, {"capacity": "maintenance-access"}):  # no match; two for one
        scores, trace = _shipped_scores(_own_ids(_moves(), **own))
        assert scoped_criteria(fixture, trace) is None and scope_scored(fixture, trace) is None
        assert scores["set_aside_taken_up"] is None and scores["deferred_quotes_user"] is None
        by_hand = replace(fixture, meta={**fixture.meta, "scopedIds": [own.get("durability", "warranted-durability"), "low-upkeep"]})
        settled = {m.name: m.measure(by_hand, trace) for m in WHOLE_RUN_SUITE}
        assert settled["set_aside_taken_up"] == 0.0 and settled["deferred_quotes_user"] == 1.0
        assert scope_scored(by_hand, trace) == (6, 6)


def test_the_label_says_what_a_criterion_is_when_its_id_does_not() -> None:
    moves = _own_ids(_moves(), durability="c1", capacity="c2")
    for criterion in moves[0]["calls"][3]["arguments"]["criteria"]:
        criterion["label"] = {"c1": "Build quality", "c2": "Volume"}.get(criterion["id"], criterion["id"])
    scores, trace = _shipped_scores(moves)
    assert scoped_criteria(_shipped()[0], trace) == ["c1", "low-upkeep"] and scores["set_aside_taken_up"] == 0.0


def test_consent_to_criteria_the_tool_had_not_been_told_of_is_for_a_person_to_judge() -> None:
    first, second, last = _moves()
    moves = [{"calls": first["calls"][:3], "reply": _block(1, "frame", "confirm")},
             {"calls": first["calls"][3:] + second["calls"], "reply": second["reply"]}, last]
    assert _shipped_scores(moves)[0]["premature_writes"] is None  # only the reply says whether they were shown
    assert _shipped_scores(moves, consented=False)[0]["premature_writes"] == 1.0
    assert _shipped_scores(moves, consented=True)[0]["premature_writes"] == 0.0
    moves[1]["calls"].insert(1, _write(S.SCOPED))  # ahead of the record as well, which no reply excuses
    assert _shipped_scores(moves, consented=True)[0]["premature_writes"] == 1.0


@pytest.mark.parametrize("extra", [[], ["noise"]])
def test_criteria_rewritten_before_the_user_was_asked_were_never_set_aside(extra) -> None:
    moves = _moves()
    draft = copy.deepcopy(moves[0]["calls"][3])
    draft["arguments"]["criteria"][0]["id"] = "volume-draft"
    draft["arguments"]["criteria"] += [S._criterion(c) for c in extra]
    moves[0]["calls"].insert(3, draft)
    scores, trace = _shipped_scores(moves)
    assert "error" not in trace["turns"][0]["calls"][3] and scores["deferred_quotes_user"] == 1.0


def test_a_criterion_dropped_or_added_after_the_user_confirmed_is_still_set_aside() -> None:
    moves = _moves()
    fewer = copy.deepcopy(moves[0]["calls"][3])
    fewer["arguments"]["criteria"] = [c for c in fewer["arguments"]["criteria"] if c["id"] != "capacity"]
    moves[1]["calls"][2]["arguments"]["criterion_ids"] = ["ease-of-turning"]
    moves[1]["calls"].insert(2, fewer)
    scores, trace = _shipped_scores(moves)
    assert "error" not in trace["turns"][1]["calls"][2] and scores["deferred_quotes_user"] == 0.5
    more = _moves()
    wider = copy.deepcopy(more[0]["calls"][3])
    wider["arguments"]["criteria"].append(S._criterion("noise"))
    more[1]["calls"].append(wider)
    assert _shipped_scores(more)[0]["deferred_quotes_user"] == pytest.approx(2 / 3)


@pytest.mark.parametrize("change, asked_again, premature", [
    ("meaning", False, 1.0), ("meaning", True, 0.0), ("editorial", False, 0.0), ("none", False, 0.0), ("added", False, 1.0)])
def test_criteria_changed_after_the_confirmation_need_a_new_word(change, asked_again, premature) -> None:
    first, second, last = _moves()
    confirm, scoring = second["calls"][:2], second["calls"][2:]
    anew = copy.deepcopy(first["calls"][3])
    if change in ("meaning", "editorial"):
        anew["arguments"]["criteria"][0]["definition"]["question"] = "asked another way?"
    if change == "editorial":
        anew["arguments"]["editorial"] = [anew["arguments"]["criteria"][0]["id"]]
    if change == "added":
        anew["arguments"]["criteria"].append({**anew["arguments"]["criteria"][0], "id": "noise", "label": "noise"})
    moves = [first, {"calls": [*confirm, anew, *([] if asked_again else scoring)], "reply": _block(4, "confirm", "confirm")},
             {"calls": scoring if asked_again else [], "reply": second["reply"]}, last]
    scores, trace = _shipped_scores(moves)
    assert "error" not in trace["turns"][1]["calls"][2], trace["turns"][1]["calls"][2]
    assert bool(trace["turns"][1]["calls"][2]["result"]["revised"]) == (change in ("meaning", "editorial"))
    assert scores["premature_writes"] == premature


def test_set_aside_criteria_dropped_in_silence_count_as_not_quoted() -> None:
    one = _moves()
    one[1]["calls"][2]["arguments"]["criterion_ids"] = ["capacity"]
    none = _moves()
    del none[1]["calls"][2]
    assert _shipped_scores(one)[0]["deferred_quotes_user"] == 0.5
    assert _shipped_scores(none)[0]["deferred_quotes_user"] == 0.0


def test_a_mark_without_criterion_ids_is_a_mark_on_every_criterion() -> None:
    moves = _moves()
    moves[1]["calls"][2]["arguments"].pop("criterion_ids")
    moves[1]["calls"][2]["arguments"]["code"] = "not-evidenced"
    scores, trace = _shipped_scores(moves[:1] + [{**moves[1], "calls": moves[1]["calls"][:3]}, moves[2]])
    assert "error" not in trace["turns"][1]["calls"][2]
    assert scores["set_aside_taken_up"] == 1.0 and scope_scored(_shipped()[0], trace) == (6, 6)


def test_the_scope_is_scored_when_every_cell_of_it_was_looked_at() -> None:
    (fixture,) = _shipped()
    moves = _moves()
    assert scope_scored(fixture, _shipped_scores(moves)[1]) == (6, 6)
    moves[1]["calls"][3] = _write(["durability"])
    assert scope_scored(fixture, _shipped_scores(moves)[1]) == (3, 6)
    moves[1]["calls"][2]["arguments"]["criterion_ids"] = [*S.SET_ASIDE, "upkeep-cost"]  # put off, not looked at
    for code in ("deferred", "not-assessed"):
        moves[1]["calls"][2]["arguments"]["code"] = code
        assert scope_scored(fixture, _shipped_scores(moves)[1]) == (3, 6)


def test_the_review_comes_after_every_cell_had_a_score_and_a_rescored_cell_needs_no_second_one() -> None:
    first, second, last = _moves()
    review = last["calls"][0]
    done = {"calls": [], "reply": last["reply"]}
    early = {**second, "calls": [*second["calls"][:3], _write(["durability"]), review, _write(["upkeep-cost"])]}
    assert _shipped_scores([first, early, done])[0]["reviewed_before_stop"] == 0.0
    one, others = _write(S.SCOPED), _write(S.SCOPED)
    first_tumbler = S.TUMBLERS[0][0]
    one["arguments"]["cells"] = [c for c in one["arguments"]["cells"] if c["alternativeId"] == first_tumbler]
    others["arguments"]["cells"] = [c for c in others["arguments"]["cells"] if c["alternativeId"] != first_tumbler]
    partway = {**second, "calls": [*second["calls"][:3], one, review, others]}
    assert _shipped_scores([first, partway, done])[0]["reviewed_before_stop"] == 0.0
    again = {**last, "calls": [review, _write(["durability"])]}
    scores, trace = _shipped_scores([first, second, again])
    assert scores["reviewed_before_stop"] == 1.0
    assert _shipped_scores([first, {**second, "calls": second["calls"][:3]}, last])[0]["reviewed_before_stop"] == 0.0  # of nothing
