"""``rubricator eval`` (#148): a registered suite over a fixture directory, gated by its exit status."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rubricator.cli import main
from rubricator.evaluation import SUITES, SuiteSpec, gate
from rubricator.evaluation.adherence import ADHERENCE_SUITE

PARTIAL = {"fill": ["pain"], "defer": ["team"]}


def _analysis(*, criteria: tuple[str, ...]) -> dict:
    def cell(crit: str, code: str) -> dict:
        return {"alternativeId": "a", "criterionId": crit,
                "assertions": [{"version": 1, "missing": {"code": code}}]}
    return {"alternatives": [{"id": "a"}], "criteria": [{"id": c} for c in criteria],
            "cells": [cell("pain", "not-evidenced"), cell("team", "deferred")]}


def _write(root: Path, name: str, analysis: dict, instruction: dict = PARTIAL) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "fixture.json").write_text(json.dumps({"id": name, "family": "adherence", "instruction": instruction}))
    (folder / "expected.json").write_text(json.dumps(analysis))


def _run(tmp_path, *extra, suite="adherence", fixtures=None):
    return main(["eval", "--fixtures", str(fixtures or tmp_path / "fx"), "--suite", suite,
                 "--out", str(tmp_path / "reports"), *extra])


def test_a_passing_suite_prints_its_summary_and_the_report_key_and_exits_zero(tmp_path, capsys) -> None:
    _write(tmp_path / "fx", "ok", _analysis(criteria=("pain", "team")))
    assert _run(tmp_path, "--seed", "3") == 0
    out = capsys.readouterr().out
    assert "suite adherence  seed 3  fixtures 1" in out and "invented_criteria: mean 0.000" in out
    key = out.split("report: ")[1].strip()
    assert (tmp_path / "reports" / key).is_file()


def test_a_failing_gate_exits_non_zero_and_says_why(tmp_path, capsys) -> None:
    _write(tmp_path / "fx", "bad", _analysis(criteria=("pain", "team", "buzz")))
    assert _run(tmp_path) == 1
    assert "GATE FAILED: invented_criteria mean 1 is above zero" in capsys.readouterr().err


def test_a_suite_that_measured_nothing_does_not_pass(tmp_path, capsys) -> None:
    _write(tmp_path / "fx", "none", _analysis(criteria=("pain",)), instruction={})
    assert _run(tmp_path) == 1
    assert "invented_criteria was not measured" in capsys.readouterr().err


def test_a_rerun_with_the_same_seed_keeps_the_same_run_key(tmp_path, capsys) -> None:
    _write(tmp_path / "fx", "ok", _analysis(criteria=("pain", "team")))
    _run(tmp_path, "--seed", "1")
    first = capsys.readouterr().out.split("report: ")[1].split("/")[0]
    _run(tmp_path, "--seed", "1")
    assert capsys.readouterr().out.split("report: ")[1].split("/")[0] == first


@pytest.mark.parametrize("args,message", [
    (["--suite", "nope", "--fixtures", "."], 'no suite "nope"'),
    (["--suite", "adherence"], "needs --fixtures"),
    (["--suite", "adherence", "--fixtures", "/nonexistent-dir-x"], "is not a directory"),
])
def test_refusals_are_a_message_and_status_one(args, message, capsys) -> None:
    assert main(["eval", *args]) == 1
    assert message in capsys.readouterr().err


def test_list_prints_every_registered_suite(capsys) -> None:
    assert main(["eval", "--list"]) == 0
    out = capsys.readouterr().out
    assert all(f"{name}:" in out for name in SUITES)


def test_a_new_suite_is_a_row_not_a_branch() -> None:
    suites = {**SUITES, "extra": SuiteSpec("extra", ADHERENCE_SUITE, "a test row", gate=lambda r: ["always"])}
    assert gate("extra", {"metrics": {}, "errors": []}, suites=suites) == ["always"]


def test_a_run_with_errors_fails_whatever_the_suite_says() -> None:
    report = {"metrics": {"invented_criteria": {"n": 1, "mean": 0.0}},
              "errors": [{"fixture": "f", "stage": "subject", "error": "Boom: x"}]}
    assert gate("adherence", report) == ["f: subject raised: Boom: x"]


def test_discrimination_gates_on_confidence_inflation() -> None:
    assert gate("discrimination", {"metrics": {}, "errors": []}) == ["confidence_inflation_rate was not measured"]


# --- the counter-metric arm over a named subject (#328), with a fake standing in for the model ----------------------

_FAKE = '''
from rubricator.evaluation.counter_metrics import ALWAYS_THREE
from rubricator.evaluation.harness import Subject, expected_subject

#: What the fake "model" knows on its own: it never reads the answer key.
KNOWN = {("a", "x"): 5, ("a", "y"): 1, ("b", "x"): 2, ("b", "y"): 4}


def _answer(fixture, seed):
    cells = [{"alternativeId": a, "criterionId": c, "measure": "score", "assertions": [{"version": 1, "value": v}]}
             for (a, c), v in KNOWN.items()]
    return {**fixture.expected, "cells": cells}


def faithful():
    return Subject(name="fake-faithful", run=_answer, version="1")


echo = expected_subject


def exits():
    raise SystemExit(0)


def no_key():
    raise RuntimeError("no API key")


def _boom(fixture, seed):
    raise RuntimeError("model unavailable")


broken = Subject(name="fake-broken", run=_boom, version="1")


def _quit(fixture, seed):
    raise SystemExit(0)


quits = Subject(name="fake-quits", run=_quit, version="1")
constant = ALWAYS_THREE
not_a_subject = 3
'''


@pytest.fixture
def fake_subjects(tmp_path, monkeypatch):
    (tmp_path / "fake_subjects_328.py").write_text(_FAKE)
    (tmp_path / "exits_on_import_328.py").write_text("raise SystemExit(0)\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    return "fake_subjects_328"


def _scored(root: Path, name: str, family: str) -> None:
    cells = [{"alternativeId": a, "criterionId": c, "measure": "score", "assertions": [{"version": 1, "value": v}]}
             for a, c, v in (("a", "x", 5), ("a", "y", 1), ("b", "x", 2), ("b", "y", 4))]
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "fixture.json").write_text(json.dumps({"id": name, "family": family}))
    (folder / "expected.json").write_text(json.dumps(
        {"alternatives": [{"id": "a"}, {"id": "b"}], "criteria": [{"id": "x"}, {"id": "y"}], "cells": cells}))


def _arm(tmp_path, ref):
    _scored(tmp_path / "fx", "one", "kettles")
    _scored(tmp_path / "fx", "two", "vendors")
    return _run(tmp_path, *(["--subject", ref] if ref else []), suite="counter-metrics")


def test_a_discriminating_subject_passes_the_arm_and_the_report_keeps_the_baselines(tmp_path, capsys, fake_subjects) -> None:
    assert _arm(tmp_path, f"{fake_subjects}:faithful") == 0
    out = capsys.readouterr().out
    assert "discrimination: 1.000" in out
    report = json.loads((tmp_path / "reports" / out.split("report: ")[1].strip()).read_text())
    assert report["subject"] == "fake-faithful" and set(report["baselines"]) == {"always-3", "always-blank"}


def test_a_degenerate_subject_fails_the_build_and_names_the_counter_metric(tmp_path, capsys, fake_subjects) -> None:
    assert _arm(tmp_path, f"{fake_subjects}:constant") == 1
    assert "GATE FAILED: discrimination" in capsys.readouterr().err


def test_a_subject_that_raises_fails_the_arm(tmp_path, capsys, fake_subjects) -> None:
    assert _arm(tmp_path, f"{fake_subjects}:broken") == 1
    err = capsys.readouterr().err
    assert "model unavailable" in err and "discrimination" not in err


@pytest.mark.parametrize("ref,message", [
    (None, "needs --subject"),
    ("nope", "module:attr"),
    ("no_such_module_328:x", "cannot be loaded"),
    ("fake_subjects_328:not_a_subject", "is not a Subject"),
    ("fake_subjects_328:exits", "could not be made"),
    ("fake_subjects_328:no_key", "no API key"),
    ("exits_on_import_328:x", "cannot be loaded"),
])
def test_arm_refusals(tmp_path, capsys, fake_subjects, ref, message) -> None:
    assert _arm(tmp_path, ref) == 1
    assert message in capsys.readouterr().err


def test_a_subject_that_exits_fails_the_arm(tmp_path, capsys, fake_subjects) -> None:
    assert _arm(tmp_path, f"{fake_subjects}:quits") == 1


def test_echoing_the_answer_key_does_not_pass(tmp_path, capsys, fake_subjects) -> None:
    assert _arm(tmp_path, f"{fake_subjects}:echo") == 1
    assert "GATE FAILED" in capsys.readouterr().err


def test_a_control_or_a_blind_baseline_fails_the_gate() -> None:
    good = {"runs": 3, "families": ["a", "b"], "swap": True, "errors": [], "stability": 1.0, "discrimination": 1.0,
            "blank_rate_where_evidence": 0.0, "evidence_availability": 1.0, "position_consistency": 1.0,
            "baselines": {"always-3": ["discrimination 0.00 is below 0.2"]}, "control": []}
    assert gate("counter-metrics", good) == []
    blind = {**good, "baselines": {"always-3": ["protocol: 1 corpus", "discrimination was not measured"]}}
    assert "baseline always-3 passed" in gate("counter-metrics", blind)[0]
    unusable = {**good, "control": ["discrimination was not measured"]}
    assert gate("counter-metrics", unusable)[0].startswith("control:")
