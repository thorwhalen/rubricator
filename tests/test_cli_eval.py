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
