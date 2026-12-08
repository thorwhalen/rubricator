"""The named suites ``rubricator eval`` can run, as data (#148).

A suite is a row: its metrics, a one-line description and, where a suite gates a
release, the function that says why a report must not pass. A check from #88-#94
adds a row here, never a branch in the CLI (a row with its own ``run`` is a report of its own shape). The registry is a plain mapping so a
host can extend a copy and hand it to :func:`gate`.

Every suite gates on two things beyond its own rule. A subject or metric that
raised on a fixture is an error, and a run with errors does not pass; a suite
that measured nothing (``n = 0`` on every metric) does not pass either, because
an unmeasured gate is not a passed one (the stance of ``gate_failures``).

>>> sorted(SUITES)
['adherence', 'citations', 'counter-metrics', 'discrimination']
>>> gate("adherence", {"metrics": {}, "errors": []})
['invented_criteria was not measured']
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Callable, Mapping, Sequence

from rubricator.clock import Clock, system_clock
from rubricator.evaluation.counter_metrics import MIN_RUNS, baseline_verdicts, counter_metric_failures, run_arm
from rubricator.evaluation.harness import Fixture, Subject, expected_subject, run_key, version_inputs
from rubricator.evaluation.adherence import ADHERENCE_SUITE
from rubricator.evaluation.citations import CITATION_TIER1, citation_gate
from rubricator.evaluation.discrimination import DISCRIMINATION_SUITE, gate_failures
from rubricator.evaluation.harness import Metric

__all__ = ["SuiteSpec", "SUITES", "gate"]

Report = Mapping[str, Any]


#: The numbers an arm report prints, in order.
_ARM_NUMBERS = (
    "stability", "discrimination", "blank_rate_where_evidence", "evidence_availability", "position_consistency",
)


def _metric_lines(report: Report) -> list[str]:
    lines = []
    for name, m in (report.get("metrics") or {}).items():
        mean = "n/a" if m["mean"] is None else f"{m['mean']:.3f}"
        interval = "" if m["interval"] is None else f"  [{m['interval'][0]:.3f}, {m['interval'][1]:.3f}]"
        lines.append(f"  {name}: mean {mean}{interval}  n={m['n']} not-applicable={m['notApplicable']} errors={m['errors']}")
    return lines


def _arm_lines(report: Report) -> list[str]:
    return [f"  {n}: {'n/a' if report.get(n) is None else format(report[n], '.3f')}" for n in _ARM_NUMBERS]


@dataclass(frozen=True)
class SuiteSpec:
    """One named suite: metrics, what it is, and its release gate (``None``: it only reports).

    A suite that is not a set of per-analysis metrics gives ``run(fixtures, subject, seed=)``, its
    own report. ``needs_subject`` requires a named subject, for a check the replayed expected analysis
    would pass by construction. ``summary(report)`` is the lines ``eval`` prints.
    """

    name: str
    metrics: Sequence[Metric]
    description: str
    gate: Callable[[Report], list[str]] | None = None
    run: Callable[..., Report] | None = None
    needs_subject: bool = False
    summary: Callable[[Report], list[str]] = _metric_lines


def _unanswered(fixture: Fixture) -> Fixture:
    """``fixture`` with the expected analysis' cells kept and their assertions removed: no answer key."""
    cells = [{**cell, "assertions": []} for cell in fixture.expected.get("cells") or ()]
    return replace(fixture, expected={**fixture.expected, "cells": cells})


def _run_counter_metrics(
    fixtures: Sequence[Fixture], subject: Subject, *, seed: int = 0, now: Clock = system_clock,
) -> Report:
    """The AB/BA arm over ``subject``, with the controls run over the same fixtures (#328).

    The subject is shown each fixture without the expected answers, so echoing them is not a way
    to pass. The arm seeds each run by its index, so ``seed`` changes nothing. A subject that raises
    is recorded in ``errors`` and nothing is measured.
    """
    versions = version_inputs(
        subject=subject, seed=0, fixtures=fixtures, suite=(), resamples=0, level=0.0, min_analyses=0)
    versions["arm"] = {"runs": MIN_RUNS, "swap": True}
    head = {"runKey": run_key(versions), "at": now(), "versions": versions}
    blind = replace(subject, run=lambda fixture, run_seed: subject.run(_unanswered(fixture), run_seed))
    try:
        arm = run_arm(fixtures, blind)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - recorded, and fails the gate; an exit must not pass
        error = {"fixture": "(arm)", "stage": "arm", "error": f"{type(exc).__name__}: {exc}"}
        return {**head, "fixtures": [f.id for f in fixtures], "errors": [error]}
    return {
        **head, **arm, "errors": [],
        "baselines": baseline_verdicts(fixtures),
        "control": counter_metric_failures(run_arm(fixtures, expected_subject())),
    }


def _counter_metrics_gate(report: Report) -> list[str]:
    """The pair checks, and the checks on the checks: the right answer passes, each degenerate one is caught.

    The protocol floor (too few runs or corpora) is not counted for the controls, and a baseline
    caught only because something "was not measured" was not caught.
    """
    if report.get("errors"):
        return []  # already failed: nothing was measured
    unusable = [
        f"control: the expected analyses themselves fail on these fixtures ({failure})"
        for failure in report.get("control") or () if not failure.startswith("protocol:")
    ]
    blind = [
        f"baseline {name} passed every counter-metric: the check cannot see it on these fixtures"
        for name, failures in (report.get("baselines") or {}).items()
        if all(f.startswith("protocol:") or "was not measured" in f for f in failures)
    ]
    return counter_metric_failures(report) + unusable + blind


def _adherence_gate(report: Report) -> list[str]:
    """``invented_criteria`` is a count where zero is the only good value (ADR-0008, #94)."""
    found = (report.get("metrics") or {}).get("invented_criteria") or {}
    if not found.get("n"):
        return ["invented_criteria was not measured"]
    if found["mean"] > 0:
        return [f"invented_criteria mean {found['mean']:g} is above zero"]
    return []


SUITES: Mapping[str, SuiteSpec] = {
    spec.name: spec
    for spec in (
        SuiteSpec(
            "discrimination", DISCRIMINATION_SUITE,
            "Accuracy, and whether confidence and blanks discriminate (ADR-0012); gates on confidence_inflation_rate.",
            gate=gate_failures,
        ),
        SuiteSpec(
            "citations", CITATION_TIER1,
            "Are the cited spans there, and the numbers a justification states in them (the deterministic ladder, tier 1, #89); gates on each being 1.0. "
            "Tier-2 precision/recall and the report-only counter-evidence probe need a checker: citation_suite(checker=...).",
            gate=citation_gate,
        ),
        SuiteSpec(
            "adherence", ADHERENCE_SUITE,
            "Did the analysis do what it was told about the frame (#94); gates on invented_criteria.",
            gate=_adherence_gate,
        ),
        SuiteSpec(
            "counter-metrics", (),
            "The paired checks a degenerate agent fails (#93): stability with discrimination, blanks with evidence, AB/BA order. "
            "Needs --subject, which is shown each fixture without its expected answers.",
            gate=_counter_metrics_gate, run=_run_counter_metrics, needs_subject=True, summary=_arm_lines,
        ),
    )
}


def gate(name: str, report: Report, *, suites: Mapping[str, SuiteSpec] = SUITES) -> list[str]:
    """Why ``report`` of suite ``name`` must not pass; ``[]`` if it may.

    Errors in the run fail it first: a crash on one fixture is not a pass.
    """
    spec = suites[name]
    failures = [f"{e['fixture']}: {e['stage']} raised: {e['error']}" for e in report.get("errors") or ()]
    return failures + (spec.gate(report) if spec.gate else [])
