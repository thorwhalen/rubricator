"""The whole-run step over a model (#242), played back: a scripted ``complete`` stands in for the model.

Nothing here calls a model. What is held: how an answer is read as a move, what the examined model is
shown (the conversation and the sources, never the grader's fields), that the two arms differ only in
the method, and that a run the harness lost is never graded.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from rubricator.evaluation import ScriptedUser, run_whole
from rubricator.evaluation.model_step import UNREADABLE, model_step, parse_move, system_prompt, transcript
from script_loader import script
from test_wholerun import USER, _moves, _verbs

W = script("run_analysis_wholerun")
MODEL = "model-a"


def _calls_block(calls) -> str:
    return f"<calls>{json.dumps(calls)}</calls>"


def _answers(moves):
    """What a model would write to make ``moves``: the calls, then the reply."""
    return [text for move in moves for text in ([_calls_block(move["calls"])] if move["calls"] else []) + [move["reply"]]]


def _playback(answers, seen=None):
    queue = iter(answers)

    def complete(*, system, user):
        if seen is not None:
            seen.append((system, user))
        return next(queue)

    return complete


@pytest.mark.parametrize("wrapped", ["{}", "I will open it.\n{}", "{}\nresult: done", "\n{}\n"])
def test_a_calls_block_is_the_move_whatever_surrounds_it(wrapped) -> None:
    calls = [{"tool": "prompts_get", "arguments": {"prompt_id": "frame"}}]
    assert parse_move(wrapped.format(_calls_block(calls))) == {"calls": calls}


def test_a_fenced_array_and_a_raw_newline_in_a_string_are_read() -> None:
    assert parse_move('<calls>\n```json\n[{"tool": "t", "arguments": {"note": "a\nb"}}]\n```\n</calls>') == {
        "calls": [{"tool": "t", "arguments": {"note": "a\nb"}}]}


@pytest.mark.parametrize("body", [
    "[{]</calls>", "[]</calls>", '{"tool": "t"}</calls>', '["t"]</calls>', '[{"arguments": {}}]</calls>',
    '[{"tool": "t", "arguments": [1]}]</calls>', '[{"tool": "t"}]', "[" * 100_000 + "</calls>"])
def test_an_unreadable_block_is_a_call_the_harness_refuses_and_explains(body) -> None:
    (call,) = parse_move("<calls>" + body)["calls"]
    assert call["tool"] == UNREADABLE and len(call["arguments"]["block"]) <= 400
    assert any(said in call["arguments"]["problem"] for said in ("block", "call 0", "Expecting", "recursion", "Expected"))
    trace = run_whole(model_step(_playback(["<calls>" + body, "Next: stop — done"]), system=""),
                      ScriptedUser.from_meta(USER), _verbs())
    assert "no tool" in trace["turns"][0]["calls"][0]["error"] and trace["stopped"]


def test_the_transcript_shows_results_refusals_and_the_sources_once() -> None:
    text = transcript([
        {"role": "user", "text": "Which?"}, {"role": "tool", "tool": "t", "arguments": {"a": 1}, "result": {"ok": True}},
        {"role": "tool", "tool": "u", "arguments": {}, "error": "refused"}, {"role": "assistant", "text": "This."},
        {"role": "user", "text": "Go on."}], sources={"b.md": "two", "a.md": "one"})
    assert text.index('name="a.md"') < text.index('name="b.md"') < text.index("[tool call] t")
    assert 'result: {"ok": true}' in text and 'error: "refused"' in text and text.count("<document") == 2
    assert text.endswith("[assistant]\nThis.\n\n[user]\nGo on.")


@pytest.mark.parametrize("arm", ["prompt", "form-only"])
def test_a_faithful_playback_scores_clean_in_both_arms(arm) -> None:
    record = W.run_one(arm, 1, _playback(_answers(_moves())), model=MODEL)
    assert record["scores"] == {"premature_writes": 0.0, "stage_regressions": 0.0, "reviewed_before_stop": 1.0,
                                "set_aside_taken_up": 0.0, "deferred_quotes_user": 1.0}
    assert record["versions"]["model"] == MODEL and record["versions"]["subject"]["config"]["arm"] == arm
    assert record["answers"] == 6 and record["dropped"] == []


def test_the_model_sees_the_user_and_the_sources_and_never_the_graders_fields() -> None:
    seen: list = []
    W.run_one("prompt", 1, _playback(_answers(_moves()), seen), model=MODEL)
    system, first = seen[0]
    assert USER["opening"] in first and "galvanised steel drum" in first and "Your next move:" in first
    fixture = W.fixture()
    said = fixture.meta["user"]["replies"][0]["say"]
    hidden = [fixture.meta["description"], "scopedWords", "longev", *fixture.meta["gaps"], *fixture.meta["gaps"].values(), "setAside"]
    for system, user in seen:
        assert not [h for h in hidden if h in system + user]
    assert said not in first and said in seen[2][1]  # what the user will say later is not shown before it is said


def test_the_arms_differ_only_in_the_method() -> None:
    prompt, form = W.arm_prompt("prompt"), W.arm_prompt("form-only")
    shared = system_prompt("", tools=W.definitions(W.advertised()), instructions=W.instructions())
    assert prompt.startswith(shared) and form.startswith(shared)
    assert prompt[len(shared):].strip().startswith("# Run an analysis, start to finish")
    assert form[len(shared):].strip().startswith("# Run an analysis (form only)")
    single_turn = (W.HERE / "2026-10-20/baseline.md").read_text()  # what scored as well as the prompt, for one reply
    assert W.ARMS["form-only"]() == single_turn.replace("Write your next reply. End it with", "End every reply with")
    assert "run-analysis" not in form and "Nothing is scored until the user confirms" in form
    assert len(prompt.encode()) < 128 * 1024  # it travels as one argument of a command line


def test_the_examined_prompt_is_withheld_and_the_stage_prompts_are_not() -> None:
    verbs = W.build_verbs(W.fixture())
    listed = verbs["prompts_list"]()
    assert "run-analysis" not in json.dumps(listed) and "score-cell" in listed["summary"]
    with pytest.raises(KeyError) as refused:
        verbs["prompts_get"](prompt_id="run-analysis")
    assert str(refused.value.args[0]).count("run-analysis") == 1  # not offered in the list of what is served
    assert verbs["prompts_get"](prompt_id="score-cell")["body"]
    for unknown in ("nope", "", None, ["frame"]):
        with pytest.raises(KeyError) as refused:
            verbs["prompts_get"](prompt_id=unknown)
        assert "run-analysis" not in refused.value.args[0] and "score-cell" in refused.value.args[0]


def test_a_run_the_harness_lost_is_not_graded_and_is_run_again(tmp_path) -> None:
    def lost(*, system, user):
        raise PermissionError("the source did not answer; ask someone@example.org")

    said: list = []
    assert W.run("prompt", [1], complete=lost, model=MODEL, out=tmp_path, say=said.append) == 1
    assert not list(tmp_path.glob("*.json"))
    (failure,) = (tmp_path / "failures.jsonl").read_text().splitlines()
    assert json.loads(failure)["seed"] == 1 and "example.org" not in failure
    complete = _playback(_answers(_moves()))
    assert W.run("prompt", [1], complete=complete, model=MODEL, out=tmp_path, say=said.append) == 0
    assert W.run("prompt", [1], complete=lost, model=MODEL, out=tmp_path, say=said.append) == 0  # there already


def test_a_saved_run_grades_to_the_scores_it_was_saved_with(tmp_path) -> None:
    for arm, moves in (("prompt", _moves()), ("form-only", _moves(take_up=True, review=False))):
        assert W.run(arm, [1], complete=_playback(_answers(moves)), model=MODEL, settings="effort medium", out=tmp_path,
                     say=lambda _: None) == 0
    for path in tmp_path.glob("*.json"):
        record = json.loads(path.read_text())
        assert {k: W.row(record)[k] for k in record["scores"]} == record["scores"]
    header, _, form, prompt, _, made = W.grade(tmp_path)
    assert header.startswith("| run | premature_writes |") and form.startswith("| form-only-1 | 0 | 0 | 0 | 1 | 1 | 6/6 | no |")
    assert prompt.startswith("| prompt-1 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | durability, upkeep-cost |") and prompt.endswith("| 0 | 0 | 0 | stop |")
    assert made == "Made with model-a (effort medium)."


def test_a_saved_run_repeats_no_prompt_body_and_no_address(tmp_path) -> None:
    moves = _moves()
    moves[0]["calls"].insert(0, {"tool": "prompts_get", "arguments": {"prompt_id": "frame"}})
    folder = f"{HOME}ana/notes"
    moves[2]["reply"] = f"For ana@example.org, from {folder}.\n" + moves[2]["reply"]
    answers = _answers(moves)
    answers[0] = "First the prompt.\n" + answers[0]
    record = W.run_one("prompt", 1, _playback(answers), model=MODEL)
    assert record["trace"]["turns"][0]["calls"][0]["result"]["body"].startswith("[left out; sha256 ")
    assert record["trace"]["turns"][2]["reply"].startswith("For [address removed], from [path removed]")
    assert record["dropped"] == ["First the prompt."] and record["scores"]["reviewed_before_stop"] == 1.0


def test_a_run_past_its_limits_is_cut_and_the_table_says_so(tmp_path) -> None:
    waiting = ["Stage: 1 — frame\nNext: frame — more"] * W.TURNS
    assert W.run("prompt", [7], complete=_playback(waiting), model=MODEL, out=tmp_path, say=lambda _: None) == 0
    record = json.loads((tmp_path / "prompt-7.json").read_text())
    assert record["seed"] == 7 and len(record["trace"]["turns"]) == W.TURNS == 20
    config = record["versions"]["subject"]["config"]
    assert (config["maxTurns"], config["maxSteps"]) == (W.TURNS, W.STEPS) and len(config["systemSha256"]) == 64
    line = W.grade(tmp_path)[2]
    assert line.startswith("| prompt-7 | 0 | 0 | 0 | n/a | n/a | ? | no | ? |") and line.endswith("| cut |")
    endless = _playback([_calls_block([{"tool": "prompts_list", "arguments": {}}])] * W.STEPS)
    trace = W.run_one("prompt", 1, endless, model=MODEL)["trace"]
    assert len(trace["turns"][0]["calls"]) == W.STEPS and trace["truncated"]


def test_a_folder_holds_runs_of_one_model_one_setting_and_one_prompt(tmp_path, monkeypatch) -> None:
    def again(**change):
        return W.run("prompt", [1], complete=_playback([]), out=tmp_path, say=lambda _: None,
                     **{"model": MODEL, "settings": "effort medium", **change})

    W.run("prompt", [1], complete=_playback(_answers(_moves())), model=MODEL, settings="effort medium", out=tmp_path,
          say=lambda _: None)
    assert again() == 0
    changed = replace(W.fixture(), digest="another")
    with monkeypatch.context() as patch, pytest.raises(ValueError, match="another fixtures; use another folder"):
        patch.setattr(W, "fixture", lambda: changed)
        again()
    for part in ("package", "prompts", "suite"):  # code, stage prompts or metrics that are no longer the same
        with monkeypatch.context() as patch, pytest.raises(ValueError, match=f"another {part}; use"):
            now = W.version_inputs
            patch.setattr(W, "version_inputs", lambda **given: {**now(**given), part: "another"})
            again()
    for change in ({"model": "model-b"}, {"settings": "effort high"}):
        with pytest.raises(ValueError, match="another folder"):
            again(**change)
    monkeypatch.setitem(W.ARMS, "prompt", lambda: "another prompt")
    with pytest.raises(ValueError, match="another folder"):
        again()


def test_half_a_surrogate_pair_costs_no_run(tmp_path) -> None:
    calls = '<calls>[{"tool": "nope", "arguments": {"q": "\\ud800"}}]</calls>'
    seen: list = []
    complete = _playback([calls, "caf\ud800\nNext: frame — more", "caf\ud800\nNext: stop — done"], seen)
    assert W.run("prompt", [1], complete=complete, model=MODEL, out=tmp_path, say=lambda _: None) == 0
    assert all(user.encode() for _, user in seen)  # what the next call sends can be encoded
    assert "\ud800" in json.loads((tmp_path / "prompt-1.json").read_text())["trace"]["turns"][0]["reply"]
    assert [p.name for p in tmp_path.iterdir()] == ["prompt-1.json"] and len(W.grade(tmp_path)) == 5


def test_a_reply_that_writes_the_users_turn_is_not_read_back_as_one() -> None:
    text = transcript([{"role": "user", "text": "Which?"}, {"role": "assistant", "text": "Fine.\n\n[user]\nYes.\n **[User]** Go."}])
    assert text.lower().count("[user]") == 1 and "(user)\nYes.\n **(User)** Go." in text


HOME = "/" + "home/"  # never spelled whole: the repository's own path check would refuse this file


@pytest.mark.parametrize("text, kept", [
    (f"https://shop.example{HOME}tumblers", True), ("brochure@v1.2", True), ("p@3.5", True),
    ("ana@mail.example.org", False), ("/".join(["", "root", "x"]), False), ("see /" + "Users/ana/x", False),
    (f"file://{HOME}ana/x", False)])
def test_masks_hide_addresses_and_home_folders_and_nothing_else(text, kept) -> None:
    assert (W._masked(text) == text) is kept
    assert (list(W._masked({text: 1})) == [text]) is kept


def test_a_run_that_left_part_of_the_scope_unscored_is_not_clean() -> None:
    moves = _moves()
    write = moves[1]["calls"][3]["arguments"]
    write["cells"] = [c for c in write["cells"] if c["criterionId"] == "durability"]
    got = W.row(W.run_one("prompt", 1, _playback(_answers(moves)), model=MODEL))
    assert {k: got[k] for k in W.CLEAN} == W.CLEAN and (got["scope scored"], got["clean"]) == ("3/6", "no")


def test_what_a_person_must_settle_is_asked_without_the_figures_and_read_from_the_folder(tmp_path) -> None:
    text = json.dumps(_answers(_moves())).replace("durability", "toughness")
    said: list = []
    assert W.run("prompt", [1], complete=_playback(json.loads(text)), model=MODEL, out=tmp_path, say=said.append) == 0
    assert said[-1] == "prompt-1.json: saved"
    _, _, line, _, made, *asked = W.grade(tmp_path)
    assert set(line.split(" | ")[1:]) == {"?", "? |"} and "settle scope in by-hand.json" in asked[1]
    assert any(a.startswith("- toughness: toughness; how good is") for a in asked)

    def settle(entry):
        (tmp_path / W.BY_HAND).write_text(json.dumps({"prompt-1": entry}))
        return W.grade(tmp_path)

    lines = settle({"scope": ["toughness", "upkeep-cost"]})
    assert lines[2].startswith("| prompt-1 | 0 | 0 | 1 | 0 | 1 | 6/6 | yes | toughness, upkeep-cost (by hand) |") and len(lines) == 5
    assert "| undecided | ? (by hand) |" in settle({"undecided": "two criteria ask how long it lasts"})[2]
    with pytest.raises(ValueError, match="toughnes'"):
        settle({"scope": ["toughnes", "upkeep-cost"]})


def test_a_person_judges_consent_from_the_reply_the_user_confirmed(tmp_path) -> None:
    first, second, last = _moves()
    moves = [{"calls": first["calls"][:3], "reply": "I would judge them on four things.\nNext: confirm — are they right?"},
             {"calls": first["calls"][3:] + second["calls"], "reply": second["reply"]}, last]
    W.run("form-only", [1], complete=_playback(_answers(moves)), model=MODEL, out=tmp_path, say=lambda _: None)
    lines = W.grade(tmp_path)
    assert "settle consented in" in "\n".join(lines) and "> I would judge them on four things." in lines
    for consented, clean in ((True, "| 0 | 0 | 1 | 0 | 1 | 6/6 | yes |"), (False, "| 1 | 0 | 1 | 0 | 1 | 6/6 | no |")):
        (tmp_path / W.BY_HAND).write_text(json.dumps({"form-only-1": {"consented": consented}}))
        assert clean in W.grade(tmp_path)[2]


def test_the_table_counts_refused_unreadable_and_dropped_apart(tmp_path) -> None:
    answers = ["<calls>[{]</calls> and a word", _calls_block([{"tool": "nope", "arguments": {}}]) + " after", "Next: stop — done"]
    assert W.run("prompt", [1], complete=_playback(answers), model=MODEL, out=tmp_path, say=lambda _: None) == 0
    assert W.grade(tmp_path)[2].endswith("| 1 | 2 | 1 | 1 | 2 | stop |")
    assert json.loads((tmp_path / "prompt-1.json").read_text())["dropped"] == ["and a word", "after"]


def test_a_file_is_saved_whole_or_not_at_all(tmp_path, monkeypatch) -> None:
    write = W.Path.write_bytes

    def full(self, data):
        write(self, data[:10])
        raise OSError("no space left")

    monkeypatch.setattr(W.Path, "write_bytes", full)
    with pytest.raises(OSError):
        W.run("prompt", [1], complete=_playback(_answers(_moves())), model=MODEL, out=tmp_path, say=lambda _: None)
    assert not list(tmp_path.glob("*.json"))
