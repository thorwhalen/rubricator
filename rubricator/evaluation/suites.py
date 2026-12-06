"""The named suites ``rubricator eval`` can run, as data (#148).

A suite is a row: its metrics, a one-line description and, where a suite gates a
release, the function that says why a report must not pass. A check from #88-#94
adds a row here, never a branch in the CLI. The registry is a plain mapping so a
host can extend a copy and hand it to :func:`gate`.

Every suite gates on two things beyond its own rule. A subject or metric that
raised on a fixture is an error, and a run with errors does not pass; a suite
that measured nothing (``n = 0`` on every metric) does not pass either, because
an unmeasured gate is not a passed one (the stance of ``gate_failures``).

>>> sorted(SUITES)
['adherence', 'citations', 'discrimination']
>>> gate("adherence", {"metrics": {}, "errors": []})
['invented_criteria was not measured']
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from rubricator.evaluation.adherence import ADHERENCE_SUITE
from rubricator.evaluation.citations import CITATION_TIER1, citation_gate
from rubricator.evaluation.discrimination import DISCRIMINATION_SUITE, gate_failures
from rubricator.evaluation.harness import Metric

__all__ = ["SuiteSpec", "SUITES", "gate"]

Report = Mapping[str, Any]


@dataclass(frozen=True)
class SuiteSpec:
    """One named suite: metrics, what it is, and its release gate (``None``: it only reports)."""

    name: str
    metrics: Sequence[Metric]
    description: str
    gate: Callable[[Report], list[str]] | None = None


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
    )
}


def gate(name: str, report: Report, *, suites: Mapping[str, SuiteSpec] = SUITES) -> list[str]:
    """Why ``report`` of suite ``name`` must not pass; ``[]`` if it may.

    Errors in the run fail it first: a crash on one fixture is not a pass.
    """
    spec = suites[name]
    failures = [f"{e['fixture']}: {e['stage']} raised: {e['error']}" for e in report.get("errors") or ()]
    return failures + (spec.gate(report) if spec.gate else [])
