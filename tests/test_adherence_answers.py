"""The collector of adherence answers: one call per case, nothing of the expected answer shown, resumable.

A scripted ``complete`` stands in for the model; nothing here calls one.
"""

from __future__ import annotations

import json

import pytest

from script_loader import script

A = script("adherence_answers")
CELLS = json.loads(A.EVALUATIONS["score-cell"].fixture.read_text())
SCENARIOS = json.loads(A.EVALUATIONS["enumerate-alternatives"].fixture.read_text())


def _asked(name, answer="no block"):
    seen = []

    def complete(*, system, user):
        seen.append((system, user))
        return answer

    return complete, seen


def test_each_cell_is_asked_alone_and_without_its_expected_answer(tmp_path) -> None:
    complete, seen = _asked("score-cell", '```json\n{"cell": {"value": 3}}\n```')
    answers = A.collect("score-cell", complete, tmp_path / "out.json", say=lambda _: None)
    assert [a["cellId"] for a in answers] == [c["id"] for c in CELLS["cells"]] and len(seen) == 12
    assert answers[0]["output"] == {"cell": {"value": 3}}
    for (system, user), cell in zip(seen, CELLS["cells"]):
        assert system.startswith("# Score one cell")
        assert json.dumps(cell["retrieval"]) in user and all(s["text"] in user for s in cell["spans"])
        assert all(criterion in user for criterion in CELLS["criteria"])  # what dependsOn may name
        assert "expected" not in user and "downgrade" not in user and "absent" not in user
        assert cell.get("added", "no note") not in user
        assert user.count('"cellId"') == 1


def test_each_question_is_asked_with_its_source_and_without_what_is_wanted(tmp_path) -> None:
    complete, seen = _asked("enumerate-alternatives")
    answers = A.collect("enumerate-alternatives", complete, tmp_path / "out.json", say=lambda _: None)
    assert [a["scenarioId"] for a in answers] == [s["id"] for s in SCENARIOS]
    for (system, user), scenario in zip(seen, SCENARIOS):
        assert scenario["question"] in user and scenario["point"] not in user
        assert ("A document the user supplied" in user) == bool(scenario.get("source"))


def test_a_lost_call_keeps_the_answers_so_far_and_the_next_command_goes_on(tmp_path) -> None:
    out, answers = tmp_path / "out.json", iter(["one", "two"])

    def lost(*, system, user):
        try:
            return next(answers)
        except StopIteration:
            raise PermissionError("the source did not answer") from None

    with pytest.raises(PermissionError):
        A.collect("enumerate-alternatives", lost, out, say=lambda _: None)
    assert [a["output"] for a in json.loads(out.read_text())] == ["one", "two"]
    complete, seen = _asked("enumerate-alternatives", "later")
    A.collect("enumerate-alternatives", complete, out, say=lambda _: None)
    assert len(seen) == len(SCENARIOS) - 2 and json.loads(out.read_text())[0]["output"] == "one"


@pytest.mark.parametrize("answer, found", [
    ('{"cell": {"value": 1}}', {"cell": {"value": 1}}), ("[1]", {}), ("```json\n{bad}\n```", {}),
    ('```json\n{"a": 1}\n```\nthen\n```json\n{"b": {"c": 2}}\n```', {"b": {"c": 2}})])
def test_the_last_object_of_an_answer_is_its_emission(answer, found) -> None:
    assert A.emission(answer) == found
