"""Counter-metrics for the checks a degenerate agent passes (ADR-0008 amendment (a), #93).

*Stability* is maximised by an agent that emits ``3`` for every cell, and *refusal to guess* by one
that leaves every cell blank. The largest LLM-judge meta-evaluation to date calls the trap
*reliability without validity*. So no gate here is on a single number: **the build fails on the
pair**, and the failure names the counter-metric that caught it.

The arm (:func:`run_arm`) runs a subject ``runs`` times over the fixtures, each fixture also in
AB/BA order (its alternatives reversed), and reports per run:

- ``stability`` -- raw agreement between this run's labels and the other runs' (the number a
  degenerate agent games);
- ``discrimination`` -- Cohen's kappa of the run's labels against the expected ones, **pooled over
  every cell of every fixture** (one fixture's few cells, or a fixture whose truth has one label,
  would otherwise decide it). Nominal, not weighted: a 4 for a 5 counts as a miss like a 1 does, which
  only makes the check stricter;
- ``blank_rate`` -- the share of all cells the run left blank; ``blank_rate_where_evidence`` -- the share
  of the cells where the expected analysis *has* a value that it left blank (the refusal to guess the
  gate reads); ``evidence_availability`` -- the share of cells where the expected analysis has a value;
- ``position_consistency`` -- the share of cells whose label survives the AB/BA swap, per fixture
  and on average.

A cell's label is its live value, or ``"blank"``. Cells are matched by alternative and criterion
id, never by position, so a swap changes only what the subject is shown. **What the swap changes is a
seam:** :func:`swap_fixture` reverses the expected analysis' alternatives, which is all a subject that
reads ``fixture.expected`` can see; a subject that is shown the alternatives from ``meta`` or the
sources passes its own ``swapper`` to :func:`run_arm`. The same-seed pairing means a subject whose
random draws are consumed in listing order reads as position-biased, which is the safe side.

:func:`counter_metric_failures` is the gate (``[]`` if the arm may pass). It also enforces the
protocol floor of ``>= 3`` runs over ``>= 2`` contrasting corpora (fixture ``family``).
:func:`paradox_audit` lists the points where reliability rose while discrimination fell: reported,
never averaged away. Two :data:`DEGENERATE_SUBJECTS` -- always ``3`` and always blank -- must fail
the gate; :func:`baseline_verdicts` runs them.

No model is called and nothing here is stochastic: a subject gets the run index as its seed.
"""

from __future__ import annotations

import copy
from dataclasses import replace
from typing import Any, Callable, Iterable, Mapping, Sequence

from rubricator.evaluation.discrimination import has_value as _has_value
from rubricator.evaluation.discrimination import live_cells as _cells
from rubricator.evaluation.harness import Fixture, Subject
from rubricator.stats import cohens_kappa

__all__ = [
    "BLANK", "DEGENERATE_SUBJECTS", "MIN_RUNS", "MIN_FAMILIES", "ALWAYS_THREE", "ALWAYS_BLANK",
    "baseline_verdicts", "counter_metric_failures", "paradox_audit", "run_arm", "swap_fixture",
]

BLANK = "blank"

#: The protocol floor (ADR-0008): a single run or corpus measures the run or the corpus.
MIN_RUNS = 3
MIN_FAMILIES = 2

_SCORE = "score"
Labels = dict[tuple[str, str], Any]


def swap_fixture(fixture: Fixture) -> Fixture:
    """The same fixture with its alternatives (and their cells) in reverse order: the AB/BA arm."""
    expected = copy.deepcopy(dict(fixture.expected))
    expected["alternatives"] = list(reversed(expected.get("alternatives", ())))
    expected["cells"] = list(reversed(expected.get("cells", ())))
    return replace(fixture, expected=expected, meta={**fixture.meta, "swapped": True})


def _labels(analysis: Mapping[str, Any]) -> Labels:
    return {k: (a["value"] if _has_value(a) else BLANK) for k, a in _cells(analysis, _SCORE).items()}


def _share(hits: int, total: int) -> float | None:
    return hits / total if total else None


def _mean(values: Iterable[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return sum(present) / len(present) if present else None


def _agreement(a: Labels, b: Labels, keys: Iterable[tuple[str, str]]) -> float | None:
    """Raw agreement over ``keys``; a cell a run lacks is blank, not skipped."""
    keys = list(keys)
    return _share(sum(a.get(k, BLANK) == b.get(k, BLANK) for k in keys), len(keys))


def _pooled_kappa(produced: Mapping[str, Labels], truth: Mapping[str, Labels]) -> float | None:
    cells = sorted((f, k) for f, t in truth.items() for k in t)
    return cohens_kappa([produced[f].get(k, BLANK) for f, k in cells], [truth[f][k] for f, k in cells])


def run_arm(
    fixtures: Sequence[Fixture], subject: Subject, *, runs: int = MIN_RUNS, swap: bool = True,
    swapper: Callable[[Fixture], Fixture] = swap_fixture,
) -> dict[str, Any]:
    """Run ``subject`` ``runs`` times over ``fixtures`` (and AB/BA swapped) and report the pair numbers.

    A run's seed is its index. ``families`` lists the corpora covered; the gate reads ``runs`` and
    ``families`` back, so a report cannot claim a protocol it did not run.
    """
    fixtures = sorted(fixtures, key=lambda f: f.id)
    truth = {f.id: _labels(f.expected) for f in fixtures}
    produced = [
        {f.id: _labels(subject.run(copy.deepcopy(f), seed)) for f in fixtures} for seed in range(runs)
    ]
    swapped = [
        {f.id: _labels(subject.run(swapper(copy.deepcopy(f)), seed)) for f in fixtures} for seed in range(runs)
    ] if swap else []

    available = sum(v != BLANK for t in truth.values() for v in t.values())
    cells = sum(len(t) for t in truth.values())
    with_evidence = [(f.id, k) for f in fixtures for k, v in truth[f.id].items() if v != BLANK]
    rows = []
    for i, run in enumerate(produced):
        others = [r for j, r in enumerate(produced) if j != i]
        blanks = sum(run[f.id].get(k, BLANK) == BLANK for f in fixtures for k in truth[f.id])
        missed = sum(run[f].get(k, BLANK) == BLANK for f, k in with_evidence)
        row = {
            "run": i,
            "stability": _mean(_agreement(run[f.id], o[f.id], truth[f.id]) for f in fixtures for o in others),
            "discrimination": _pooled_kappa(run, truth),
            "blank_rate": _share(blanks, cells),
            "blank_rate_where_evidence": _share(missed, len(with_evidence)),
        }
        if swap:
            per_fixture = {f.id: _agreement(run[f.id], swapped[i][f.id], truth[f.id]) for f in fixtures}
            row["position_consistency"] = _mean(per_fixture.values())
            row["position_consistency_by_fixture"] = per_fixture
        rows.append(row)
    return {
        "subject": subject.name,
        "runs": len(rows),
        "families": sorted({f.family for f in fixtures}),
        "fixtures": [f.id for f in fixtures],
        "swap": swap,
        "evidence_availability": _share(available, cells),
        "perRun": rows,
        "stability": _mean(r["stability"] for r in rows),
        "discrimination": _mean(r["discrimination"] for r in rows),
        "blank_rate": _mean(r["blank_rate"] for r in rows),
        "blank_rate_where_evidence": _mean(r["blank_rate_where_evidence"] for r in rows),
        "position_consistency": _mean(r.get("position_consistency") for r in rows),
        "paradoxes": paradox_audit(rows),
    }


def paradox_audit(points: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Consecutive points where ``stability`` rose while ``discrimination`` fell.

    ``points`` are in order (runs of one arm, or the arms of successive agent versions), each with
    ``stability`` and ``discrimination``. A pair with a missing number is skipped, not guessed.
    Reported, never averaged away: a reliability gain bought with discrimination is the trap.
    """
    found = []
    for before, after in zip(points, points[1:]):
        s0, s1 = before.get("stability"), after.get("stability")
        d0, d1 = before.get("discrimination"), after.get("discrimination")
        if None in (s0, s1, d0, d1):
            continue
        if s1 > s0 and d1 < d0:
            found.append({"from": before.get("run", before.get("subject")), "to": after.get("run", after.get("subject")),
                          "stability": [s0, s1], "discrimination": [d0, d1]})
    return found


def counter_metric_failures(
    report: Mapping[str, Any], *, min_runs: int = MIN_RUNS, min_families: int = MIN_FAMILIES,
    high_stability: float = 0.9, low_discrimination: float = 0.2,
    high_blank_rate: float = 0.5, high_availability: float = 0.5,
    min_position_consistency: float = 0.9,
) -> list[str]:
    """Why an arm report must not pass; ``[]`` if it may. Each message names the counter-metric.

    The checks: ``discrimination`` (pooled kappa against the expected analysis) below its floor, named
    as stability-without-discrimination when stability is high; a high ``blank_rate_where_evidence``
    with high ``evidence_availability``; and ``position_consistency`` below its floor. A number the arm did not measure fails its check: an unmeasured gate is not a passed one.
    """
    failures = []
    if report.get("runs", 0) < min_runs:
        failures.append(f"protocol: {report.get('runs', 0)} runs, at least {min_runs} required")
    if len(report.get("families") or ()) < min_families:
        failures.append(f"protocol: {len(report.get('families') or ())} corpus, at least {min_families} contrasting required")
    stability, discrimination = report.get("stability"), report.get("discrimination")
    if discrimination is None:
        failures.append("discrimination was not measured (kappa undefined: no cells, or one label throughout)")
    elif discrimination < low_discrimination:
        # Low discrimination fails on its own: an agent that adds noise to its constant is not stable,
        # and must not escape by being unstable. Stability only decides how the failure reads.
        paired = (
            f"; stability is {stability:.2f}: stability without discrimination"
            if stability is not None and stability >= high_stability else ""
        )
        failures.append(f"discrimination {discrimination:.2f} is below {low_discrimination:g}{paired}")
    blank, availability = report.get("blank_rate_where_evidence"), report.get("evidence_availability")
    if blank is None or availability is None:
        failures.append("blank_rate_where_evidence / evidence_availability was not measured")
    elif blank >= high_blank_rate and availability >= high_availability:
        failures.append(
            f"blank_rate_where_evidence {blank:.2f} with evidence_availability {availability:.2f}: "
            "refusal to guess where evidence was available"
        )
    if report.get("swap", True):
        position = report.get("position_consistency")
        if position is None:
            failures.append("position_consistency was not measured")
        elif position < min_position_consistency:
            failures.append(f"position_consistency {position:.2f} is below {min_position_consistency:g}: AB/BA swap changed the scores")
    else:
        failures.append("position_consistency: the AB/BA swap did not run")
    return failures


def _constant_subject(name: str, assertion: Mapping[str, Any]) -> Subject:
    def run(fixture: Fixture, seed: int) -> Mapping[str, Any]:
        produced = copy.deepcopy(dict(fixture.expected))
        produced["cells"] = [
            {"alternativeId": a, "criterionId": c, "measure": _SCORE, "assertions": [dict(assertion)]}
            for (a, c) in _cells(fixture.expected, _SCORE)
        ]
        return produced
    return Subject(name=name, run=run, version="1")


#: The worst agents the amendment names: always ``3``, and always blank. Both must fail the gate.
ALWAYS_THREE = _constant_subject("always-3", {"version": 1, "value": 3})
ALWAYS_BLANK = _constant_subject("always-blank", {"version": 1, "missing": {"code": "indeterminate"}})
DEGENERATE_SUBJECTS = (ALWAYS_THREE, ALWAYS_BLANK)


def baseline_verdicts(
    fixtures: Sequence[Fixture], *, subjects: Sequence[Subject] = DEGENERATE_SUBJECTS, runs: int = MIN_RUNS,
    **gate_options: Any,
) -> dict[str, list[str]]:
    """Each baseline's failures through the whole arm and gate. An empty list means it passed: a bug."""
    return {
        s.name: counter_metric_failures(run_arm(fixtures, s, runs=runs), **gate_options) for s in subjects
    }
