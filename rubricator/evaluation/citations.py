"""The citation metric table, with explicit tiers (ADR-0008 amendment (c), #89).

One produced analysis, one number per metric, each on the tier the ADR gives it:

**Tier 1, CI, deterministic, no model.** Every cited span with a ``TextQuoteSelector`` is run through
the deterministic ladder (:func:`~rubricator.tools.citations.check_citation`) against the fixture
source its ``target`` names, so the ladder's verdicts are the floor under everything else:

- ``citation_resolvability`` -- share of cited spans whose target is a source of the fixture;
- ``quote_verbatim_rate`` -- share whose quote is found verbatim (verdict ``exact`` or ``normalised``).

**Tier 2, nightly, a checker.** A :class:`Checker` (a small NLI model in the nightly run, a stub in
tests) says whether passages support or contradict a claim. These are a regression detector, never an
oracle: :func:`citation_gate` does not read them, and :func:`citation_regressions` compares two
reports. Precision and recall are **separate numbers**, ALCE's definitions: a statement (a cell's
justification) is *supported* when its cited passages, concatenated, entail it (this is the recall,
binary per statement); a citation is *precise* when its statement is supported and the citation is
not irrelevant, where irrelevant means it alone does not support the statement while the other
citations do (precision, binary per citation). The statement here is the cell, not an atomic claim:
decomposing a justification into atomic claims is the checker's job, not this module's.

- ``citation_recall``, ``citation_precision``, ``contradiction_rate`` (statements with a cited passage
  the checker finds contradicting the claim).

**Report-only.** ``counter_evidence_missed@k`` retrieves a second time with a query built against the
asserted direction (a :data:`CounterProbe`) and asks the checker whether any of the first ``k``
passages contradicts the claim without being cited. It is the only probe that catches confident
cherry-picking and the noisiest check in the suite, so it is reported and **never gated**
(:data:`REPORT_ONLY`; :func:`citation_gate` ignores it by construction).

Nothing here calls a model: the checker and the probe are arguments.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Protocol, Sequence

from rubricator.evaluation.discrimination import has_value, live_cells
from rubricator.evaluation.harness import Fixture, Metric
from rubricator.tools.citations import VERDICTS_VERBATIM, check_citation

__all__ = [
    "CITATION_TIER1", "REPORT_ONLY", "Checker", "CounterProbe", "citation_gate", "citation_regressions",
    "citation_suite", "counter_evidence_metric", "tier2_metrics",
]

#: Metrics that are reported and never gate a release (ADR-0008 amendment (c)).
REPORT_ONLY = frozenset({"counter_evidence_missed@k"})


class Checker(Protocol):
    """Whether cited passages support, or contradict, a claim. A regression detector, not an oracle."""

    def supports(self, claim: str, passages: Sequence[str]) -> bool: ...

    def contradicts(self, claim: str, passage: str) -> bool: ...


#: ``probe(claim, k)``: the first ``k`` passages retrieved with a query built against the claim's direction.
CounterProbe = Callable[[str, int], Sequence[str]]

_SCORE = "score"


def _source_text(fixture: Fixture, target: str | None) -> str | None:
    """The fixture source a ref's ``target`` (``"rendition:name"``) names, or ``None``."""
    name = (target or "").split(":", 1)[-1]
    for key, data in fixture.sources.items():
        if key == name or key.rsplit(".", 1)[0] == name:
            return data.decode("utf-8", errors="replace")
    return None


def _quote(ref: Mapping[str, Any]) -> str | None:
    for selector in ref.get("selectors") or ():
        if selector.get("type") == "TextQuoteSelector" and selector.get("exact"):
            return selector["exact"]
    return None


def _refs(produced: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [r for a in live_cells(produced, _SCORE).values() if a for r in a.get("evidence") or ()
            if _quote(r) is not None]


def _share(hits: int, total: int) -> float | None:
    return hits / total if total else None


def _resolvability(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    refs = _refs(produced)
    return _share(sum(_source_text(fixture, r.get("target")) is not None for r in refs), len(refs))


def _verbatim(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    refs = _refs(produced)
    ok = 0
    for r in refs:
        text = _source_text(fixture, r.get("target"))
        ok += text is not None and check_citation(_quote(r) or "", text).status in VERDICTS_VERBATIM
    return _share(ok, len(refs))


CITATION_TIER1 = (
    Metric("citation_resolvability", version=1, tier="ci", measure=_resolvability,
           description="Share of cited text spans whose target is a source of the fixture. Gate: 1.0."),
    Metric("quote_verbatim_rate", version=1, tier="ci", measure=_verbatim,
           description="Share of cited text spans the deterministic ladder finds verbatim (exact or normalised). Gate: 1.0."),
)


def _statements(produced: Mapping[str, Any]) -> list[tuple[str, list[str], Mapping[str, Any]]]:
    """``(claim, cited passages, assertion)`` for each valued cell that has a justification and a cited span."""
    out = []
    for assertion in live_cells(produced, _SCORE).values():
        if not assertion or not has_value(assertion) or not assertion.get("justification"):
            continue
        passages = [q for r in assertion.get("evidence") or () if r.get("stance") != "contradicts"
                    if (q := _quote(r)) is not None]
        if passages:
            out.append((assertion["justification"], passages, assertion))
    return out


def _recall(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(produced)
        return _share(sum(checker.supports(c, ps) for c, ps, _ in statements), len(statements))
    return measure


def _precision(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        precise = total = 0
        for claim, passages, _ in _statements(produced):
            supported = checker.supports(claim, passages)
            for i, passage in enumerate(passages):
                rest = passages[:i] + passages[i + 1:]
                irrelevant = (not checker.supports(claim, [passage])) and bool(rest) and checker.supports(claim, rest)
                precise += supported and not irrelevant
                total += 1
        return _share(precise, total)
    return measure


def _contradiction(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(produced)
        return _share(sum(any(checker.contradicts(c, p) for p in ps) for c, ps, _ in statements), len(statements))
    return measure


def tier2_metrics(checker: Checker) -> tuple[Metric, ...]:
    """Precision, recall and contradiction rate, each its own number, over ``checker`` (nightly)."""
    return (
        Metric("citation_precision", version=1, tier="nightly", measure=_precision(checker),
               description="Share of citations that are precise (ALCE): the statement is supported and the citation is not irrelevant."),
        Metric("citation_recall", version=1, tier="nightly", measure=_recall(checker),
               description="Share of statements whose cited passages, together, support them (ALCE)."),
        Metric("contradiction_rate", version=1, tier="nightly", measure=_contradiction(checker),
               description="Share of statements with a cited passage the checker finds contradicting the claim."),
    )


def counter_evidence_metric(checker: Checker, probe: CounterProbe, *, k: int = 5) -> Metric:
    """``counter_evidence_missed@k``: share of statements the probe's top ``k`` passages contradict, uncited.

    Report-only by construction (:data:`REPORT_ONLY`). The name carries ``k``.
    """
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(produced)
        missed = 0
        for claim, _, assertion in statements:
            # Cited at all, whatever its stance: a contradiction the cell already discloses is not missed.
            cited = {q for r in assertion.get("evidence") or () if (q := _quote(r)) is not None}
            missed += any(p not in cited and checker.contradicts(claim, p) for p in probe(claim, k))
        return _share(missed, len(statements))
    return Metric(f"counter_evidence_missed@{k}", version=1, tier="release", measure=measure,
                  description=f"Share of statements the top {k} counter-retrieved passages contradict while uncited. Report only, never gated.")


def citation_suite(
    *, checker: Checker | None = None, probe: CounterProbe | None = None, k: int = 5,
) -> tuple[Metric, ...]:
    """The tier-1 floor always; the checker's tier-2 metrics when ``checker`` is given; the counter probe when both are."""
    metrics = list(CITATION_TIER1)
    if checker is not None:
        metrics += tier2_metrics(checker)
        if probe is not None:
            metrics.append(counter_evidence_metric(checker, probe, k=k))
    return tuple(metrics)


def citation_gate(report: Mapping[str, Any]) -> list[str]:
    """Why ``report`` must not release; ``[]`` if it may. Reads tier 1 only.

    Every tier-1 metric must be measured and 1.0. Tier-2 and report-only metrics are never read here:
    the checker "never gates a release without a deterministic check underneath it", and
    ``counter_evidence_missed@k`` is reported, never gated.

    >>> citation_gate({"metrics": {}})
    ['citation_resolvability was not measured', 'quote_verbatim_rate was not measured']
    >>> ok = {"n": 2, "mean": 1.0}
    >>> citation_gate({"metrics": {"citation_resolvability": ok, "quote_verbatim_rate": ok,
    ...                            "counter_evidence_missed@5": {"n": 2, "mean": 1.0}}})
    []
    """
    failures = []
    for metric in CITATION_TIER1:
        found = (report.get("metrics") or {}).get(metric.name) or {}
        if not found.get("n"):
            failures.append(f"{metric.name} was not measured")
        elif found["mean"] < 1.0:
            failures.append(f"{metric.name} {found['mean']:.3f} is below 1.0")
    return failures


def citation_regressions(
    report: Mapping[str, Any], previous: Mapping[str, Any], *, tolerance: float = 0.02,
) -> list[str]:
    """Tier-2 metrics that fell by more than ``tolerance`` since ``previous`` (higher is better, bar the contradiction rate).

    The nightly gate is "no regression vs the previous release": a delta, never an absolute bar,
    because the checker's own ceiling is about 80% macro-F1. Report-only metrics are skipped.

    >>> m = lambda v: {"n": 3, "mean": v}
    >>> citation_regressions({"metrics": {"citation_recall": m(0.7)}}, {"metrics": {"citation_recall": m(0.9)}})
    ['citation_recall fell from 0.900 to 0.700']
    >>> citation_regressions({"metrics": {"contradiction_rate": m(0.1)}}, {"metrics": {"contradiction_rate": m(0.3)}})
    []
    """
    lower_is_better = {"contradiction_rate"}
    failures = []
    for name in ("citation_precision", "citation_recall", "contradiction_rate"):
        now = ((report.get("metrics") or {}).get(name) or {})
        before = ((previous.get("metrics") or {}).get(name) or {})
        if not now.get("n") or not before.get("n"):
            continue
        delta = now["mean"] - before["mean"]
        if (delta > tolerance) if name in lower_is_better else (delta < -tolerance):
            failures.append(f"{name} {'rose' if name in lower_is_better else 'fell'} from {before['mean']:.3f} to {now['mean']:.3f}")
    return failures
