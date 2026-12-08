"""The citation metric table, with explicit tiers (ADR-0008 amendment (c), #89).

One produced analysis, one number per metric, each on the tier the ADR gives it:

**Tier 1, CI, deterministic, no model.** Every cited span with a ``TextQuoteSelector`` is run through
the deterministic ladder (:func:`~rubricator.tools.citations.check_citation`) against the fixture
source its ``target`` names, so the ladder's verdicts are the floor under everything else:

- ``citation_resolvability`` -- share of cited spans whose target is a source of the fixture;
- ``quote_verbatim_rate`` -- share whose quote is found verbatim (verdict ``exact`` or ``normalised``);
- ``numeric_support_rate`` -- share of the numbers a justification states that appear in the quotes the
  ladder found verbatim (no model: :func:`numeric_claims`). Gated at 1.0 where measured; a fixture
  set whose justifications state no number does not measure it, and that is not a failure;
- ``unsupported_high_confidence_rate`` -- share of ``high``-confidence valued cells whose evidence the
  ladder does not back: no cited text span found verbatim, or a stated number absent from the verbatim
  quotes. ADR-0006 broken, so the gate is **0**, not 1.0 (:data:`CITATION_CEILINGS`). It is the
  verified counterpart of the discrimination suite's structural ``confidence_inflation_rate``
  (which only asks that a span exist). Not measured where no cell is ``high``.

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

**Nightly, labelled provenance, no model.** ``source_type_accuracy`` is the share of cited spans whose
``sourceType`` equals the label the fixture gives its source (``fixture.meta["source_types"]``, source name
to ``primary``, ``secondary``...). It moves with the agent's reading of provenance, so it is a delta
(:func:`citation_regressions`), not a level.

**Report-only.** ``counter_evidence_missed@k`` retrieves a second time with a query built against the
asserted direction (a :data:`CounterProbe`; by default the lexical
:func:`~rubricator.evaluation.counter_probe.lexical_counter_probe`) and asks the checker whether any of the first ``k``
passages contradicts the claim without the cell citing it. It is the only probe that catches confident
cherry-picking and the noisiest check in the suite, so it is reported and **never gated**
(:func:`is_report_only`; :func:`citation_gate` ignores it by construction).

Nothing here calls a model: the checker and the probe are arguments.
"""

from __future__ import annotations

from typing import Any, Callable, Mapping, Protocol, Sequence

from rubricator.evaluation.counter_probe import lexical_counter_probe
from rubricator.evaluation.discrimination import cell_levels, has_value, live_cells
from rubricator.evaluation.harness import Fixture, Metric
from rubricator.tools.citations import VERDICTS_VERBATIM, check_citation, numeric_claims, polarity_mismatch

__all__ = [
    "CITATION_CEILINGS", "CITATION_TIER1", "DEFAULT_K", "POLARITY_MISMATCH_RATE", "REGRESSION_TOLERANCE", "SOURCE_TYPE_ACCURACY", "Checker", "CounterProbe",
    "citation_gate", "citation_regressions", "citation_suite", "counter_evidence_metric", "is_report_only",
    "tier2_metrics",
]

#: How many counter-retrieved passages ``counter_evidence_missed@k`` examines by default.
DEFAULT_K = 5
#: A tier-2 metric may move this much between releases before it is a regression. Small on purpose: the
#: checker's published ceiling is about 80% macro-F1, so deltas, not levels, carry the signal.
REGRESSION_TOLERANCE = 0.02

_REPORT_ONLY_PREFIXES = ("counter_evidence_missed@",)
#: The tier-1 metrics every run must measure.
_REQUIRED_TIER1 = ("citation_resolvability", "quote_verbatim_rate")
#: A tier-1 metric that gates only where a fixture gives it something to measure (a justification stating a number).
_OPTIONAL_TIER1 = ("numeric_support_rate", "unsupported_high_confidence_rate")
#: Tier-1 metrics where lower is better: the gate is a ceiling, not 1.0. ADR-0006: an unsupported ``high`` is a break.
CITATION_CEILINGS = {"unsupported_high_confidence_rate": 0.0}


def is_report_only(name: str) -> bool:
    """Whether a metric is reported and never gated (ADR-0008 amendment (c)): the counter-evidence probe."""
    return name.startswith(_REPORT_ONLY_PREFIXES)


class Checker(Protocol):
    """Whether cited passages support, or contradict, a claim. A regression detector, not an oracle."""

    def supports(self, claim: str, passages: Sequence[str]) -> bool: ...

    def contradicts(self, claim: str, passage: str) -> bool: ...


#: ``probe(fixture, claim, k)``: at most ``k`` passages retrieved with a query built against the claim's direction.
CounterProbe = Callable[[Fixture, str, int], Sequence[str]]

_SCORE = "score"
#: A reference with this source type cites nothing checkable (the agent's own inference).
_UNCHECKABLE = "agent-inference"


def _source_key(fixture: Fixture, target: str | None) -> str | None:
    """The key of the fixture source a ref's ``target`` (``"rendition:name"``, optionally ``#fragment``) names.

    An exact key wins; otherwise a name matches a key by its extension-less stem **only when exactly
    one does**: two files sharing a stem make the target ambiguous, which is unresolvable, not a guess.
    """
    name = (target or "").split(":", 1)[-1].split("#", 1)[0]
    if not name:
        return None
    if name in fixture.sources:
        return name
    stems = [k for k in fixture.sources if k.rsplit(".", 1)[0] == name]
    return stems[0] if len(stems) == 1 else None


def _source_text(fixture: Fixture, target: str | None) -> str | None:
    """The text of the fixture source a ref's ``target`` names (see :func:`_source_key`)."""
    key = _source_key(fixture, target)
    return None if key is None else fixture.sources[key].decode("utf-8", errors="replace")


def _quote(ref: Mapping[str, Any]) -> str:
    for selector in ref.get("selectors") or ():
        if selector.get("type") == "TextQuoteSelector":
            return selector.get("exact") or ""
    return ""


def _checkable(ref: Mapping[str, Any]) -> bool:
    """A cited text span: not the agent's inference, and not a span of a non-text source (page region, time range)."""
    selectors = ref.get("selectors") or ()
    non_text = bool(selectors) and all(s.get("type") != "TextQuoteSelector" for s in selectors)
    return ref.get("sourceType") != _UNCHECKABLE and not non_text


def _refs(produced: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Every checkable evidence ref. A missing or empty quote is **kept**: it is a citation that fails, not one to skip."""
    return [r for a in live_cells(produced, _SCORE).values() if a for r in a.get("evidence") or ()
            if _checkable(r)]


def _share(hits: int, total: int) -> float | None:
    return hits / total if total else None


def _verdict(fixture: Fixture, ref: Mapping[str, Any]) -> str:
    """The ladder's verdict for a ref against its fixture source; ``unresolvable`` when either is missing."""
    text = _source_text(fixture, ref.get("target"))
    if text is None:
        return "unresolvable"
    return check_citation(_quote(ref), text).status


def _resolvability(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    refs = _refs(produced)
    return _share(sum(_source_text(fixture, r.get("target")) is not None and bool(_quote(r)) for r in refs), len(refs))


def _verbatim(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    refs = _refs(produced)
    return _share(sum(_verdict(fixture, r) in VERDICTS_VERBATIM for r in refs), len(refs))


def _statements(fixture: Fixture, produced: Mapping[str, Any]) -> list[tuple[str, list[str], Mapping[str, Any]]]:
    """``(claim, verified passages, assertion)`` for **every** valued cell with a justification.

    The passages are the cited quotes the ladder found verbatim in their source and that are not
    marked as contradicting: the checker never sees a quote the tier-1 check rejected, so a made-up
    quote cannot support a claim. A cell with none has recall 0 and no citations to be precise.
    """
    out = []
    for assertion in live_cells(produced, _SCORE).values():
        if not assertion or not has_value(assertion) or not assertion.get("justification"):
            continue
        passages = [_quote(r) for r in assertion.get("evidence") or ()
                    if _checkable(r) and r.get("stance") != "contradicts" and _verdict(fixture, r) in VERDICTS_VERBATIM]
        out.append((assertion["justification"], passages, assertion))
    return out

def _numeric_support(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    """Share of the numbers the justifications state that occur in the cell's verified quotes.

    A design limit, stated: a number is supported when its value occurs anywhere in the cell's verified
    quotes, not at the same place or the same number of times, so "30 days" is supported by a quote saying
    "30 June" (unless it carries a unit: "30 days" is 2,592,000 seconds, see ``UNITS``). Numbers in names or ordinals are not claims (:func:`~rubricator.tools.citations.numeric_claims`),
    and one the agent derives itself ("3 sources agree") is unsupported, which is what a 1.0 gate on
    fixtures whose justifications state only quoted numbers asks for.
    """
    claims = supported = 0
    for claim, passages, _ in _statements(fixture, produced):
        stated = numeric_claims(claim)
        shown = set(numeric_claims(" ".join(passages)))
        claims += len(stated)
        supported += sum(n in shown for n in stated)
    return _share(supported, claims)


def _unsupported_high_confidence(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    """Share of valued ``high``-confidence cells whose evidence fails the deterministic check.

    A cell is unsupported when none of its checkable cited spans is found verbatim in its source (a
    cell citing only the agent's inference, or nothing, included), or when a number its justification
    states is not in those verbatim quotes (:func:`_numeric_support`'s rule). Stricter than the
    discrimination suite's ``confidence_inflation_rate``, which asks only that a citable span exists:
    here the span must also be real.
    """
    levels = cell_levels(produced)
    high = [(k, a) for k, a in live_cells(produced, _SCORE).items() if a and has_value(a) and levels.get(k) == 3]

    def supported(assertion: Mapping[str, Any]) -> bool:
        passages = [_quote(r) for r in assertion.get("evidence") or ()
                    if _checkable(r) and _verdict(fixture, r) in VERDICTS_VERBATIM]
        if not passages:
            return False
        shown = set(numeric_claims(" ".join(passages)))
        return all(n in shown for n in numeric_claims(assertion.get("justification") or ""))

    return _share(sum(not supported(a) for _, a in high), len(high))


CITATION_TIER1 = (
    Metric("citation_resolvability", version=1, tier="ci", measure=_resolvability,
           description="Share of cited text spans with a quote whose target is a source of the fixture. Gate: 1.0."),
    Metric("quote_verbatim_rate", version=1, tier="ci", measure=_verbatim,
           description="Share of cited text spans the deterministic ladder finds verbatim (exact or normalised). Gate: 1.0."),
    Metric("numeric_support_rate", version=2, tier="ci", measure=_numeric_support,
           description="Share of the numbers a justification states that appear in its verbatim-found quotes. Gate: 1.0 where measured."),
    Metric("unsupported_high_confidence_rate", version=1, tier="ci", measure=_unsupported_high_confidence,
           description="Share of high-confidence cells with no verbatim-found cited span, or a stated number the quotes lack. Gate: 0 where measured (ADR-0006)."),
)


def _recall(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(fixture, produced)
        return _share(sum(bool(ps) and checker.supports(c, ps) for c, ps, _ in statements), len(statements))
    return measure


def _precision(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        precise = total = 0
        for claim, passages, _ in _statements(fixture, produced):
            supported = checker.supports(claim, passages) if passages else False
            for i, passage in enumerate(passages):
                rest = passages[:i] + passages[i + 1:]
                irrelevant = (not checker.supports(claim, [passage])) and bool(rest) and checker.supports(claim, rest)
                precise += supported and not irrelevant
                total += 1
        return _share(precise, total)
    return measure


def _contradiction(checker: Checker):
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(fixture, produced)
        return _share(sum(any(checker.contradicts(c, p) for p in ps) for c, ps, _ in statements), len(statements))
    return measure


def _source_type_accuracy(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    """Share of the refs naming a labelled source whose ``sourceType`` is that source's label.

    The labels are ``fixture.meta["source_types"]`` (source name, or its extension-less stem as in a
    ``target``, to type); a fixture without them, and a ref whose target is no labelled source, are not measured. Every ref counts, the agent's own
    inference included: calling a primary source an inference is exactly the error measured.
    """
    labels = {_source_key(fixture, name) or name: label for name, label in (fixture.meta.get("source_types") or {}).items()}
    hits = total = 0
    for assertion in live_cells(produced, _SCORE).values():
        for ref in (assertion or {}).get("evidence") or ():
            label = labels.get(_source_key(fixture, ref.get("target")) or "")
            if label is not None:
                total += 1
                hits += ref.get("sourceType") == label
    return _share(hits, total)


SOURCE_TYPE_ACCURACY = Metric(
    "source_type_accuracy", version=1, tier="nightly", measure=_source_type_accuracy,
    description="Share of cited spans whose sourceType matches the fixture's label for the source. No regression vs the previous release.")


def _polarity_mismatch(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
    """Share of statements with a verified cited passage whose polarity opposes the justification.

    Deterministic (:func:`~rubricator.tools.citations.polarity_mismatch`), so it sits beneath the checker's
    ``contradiction_rate`` the way the ladder sits beneath its precision: a cheap, lexical trap for the
    contradiction family. Lower is better; nightly, in the regression delta, never a release gate.
    """
    statements = _statements(fixture, produced)
    return _share(sum(any(polarity_mismatch(c, p) for p in ps) for c, ps, _ in statements), len(statements))


POLARITY_MISMATCH_RATE = Metric(
    "polarity_mismatch_rate", version=1, tier="nightly", measure=_polarity_mismatch,
    description="Share of statements with a verbatim cited passage of opposite polarity to the claim (lexical trap). No rise vs the previous release.")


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


def counter_evidence_metric(checker: Checker, probe: CounterProbe, *, k: int = DEFAULT_K) -> Metric:
    """``counter_evidence_missed@k``: share of statements a counter-retrieved passage contradicts, uncited.

    The probe is given the fixture (it may search its sources), the claim and ``k``; only its first ``k``
    passages count. A passage is *cited* when a cited quote of the cell is found in it, or it is found in a
    cited quote (a sentence of a longer quote), whatever the cited stance: a contradiction the cell already
    discloses is not missed. Report-only by construction (:func:`is_report_only`). The name carries ``k``.
    """
    def measure(fixture: Fixture, produced: Mapping[str, Any]) -> float | None:
        statements = _statements(fixture, produced)
        missed = 0
        for claim, _, assertion in statements:
            cited = [q for r in assertion.get("evidence") or () if (q := _quote(r))]
            for passage in list(probe(fixture, claim, k))[:k]:
                if any(check_citation(q, passage).status in VERDICTS_VERBATIM
                       or check_citation(passage, q).status in VERDICTS_VERBATIM for q in cited):
                    continue
                if checker.contradicts(claim, passage):
                    missed += 1
                    break
        return _share(missed, len(statements))
    return Metric(f"counter_evidence_missed@{k}", version=2, tier="release", measure=measure,
                  description=f"Share of statements the top {k} counter-retrieved passages contradict while uncited. Report only, never gated.")


def citation_suite(
    *, checker: Checker | None = None, probe: CounterProbe | None = lexical_counter_probe, k: int = DEFAULT_K,
) -> tuple[Metric, ...]:
    """The tier-1 floor and ``source_type_accuracy`` always; the checker's tier-2 metrics and the report-only counter probe when ``checker`` is given (``probe=None`` leaves the probe out)."""
    metrics = [*CITATION_TIER1, SOURCE_TYPE_ACCURACY, POLARITY_MISMATCH_RATE]
    if checker is not None:
        metrics += tier2_metrics(checker)
        if probe is not None:
            metrics.append(counter_evidence_metric(checker, probe, k=k))
    return tuple(metrics)


def citation_gate(report: Mapping[str, Any]) -> list[str]:
    """Why ``report`` must not release; ``[]`` if it may. Reads tier 1 only.

    Both tier-1 metrics must be measured, and every metric the report carries at tier ``ci`` must be
    1.0 (or at most its ceiling, :data:`CITATION_CEILINGS`). Tier-2 (nightly) and release-tier metrics are never read, and a report-only metric
    (:func:`is_report_only`) is exempt whatever tier it declares: the checker "never gates a release
    without a deterministic check underneath it", and ``counter_evidence_missed@k`` is reported, never gated.

    >>> citation_gate({"metrics": {}})
    ['citation_resolvability was not measured', 'quote_verbatim_rate was not measured']
    >>> ok = {"n": 2, "mean": 1.0, "tier": "ci"}
    >>> citation_gate({"metrics": {"citation_resolvability": ok, "quote_verbatim_rate": ok,
    ...                            "counter_evidence_missed@5": {"n": 2, "mean": 0.0, "tier": "ci"}}})
    []
    """
    metrics = report.get("metrics") or {}
    names = list(_REQUIRED_TIER1) + sorted(
        n for n, m in metrics.items() if m.get("tier") == "ci" and n not in _REQUIRED_TIER1)
    failures = []
    for name in names:
        if is_report_only(name):
            continue
        found = metrics.get(name) or {}
        if not found.get("n"):
            if name not in _OPTIONAL_TIER1:
                failures.append(f"{name} was not measured")
        elif name in CITATION_CEILINGS:
            if found["mean"] > CITATION_CEILINGS[name]:
                failures.append(f"{name} {found['mean']:.3f} exceeds the ceiling {CITATION_CEILINGS[name]:g}")
        elif found["mean"] < 1.0:
            failures.append(f"{name} {found['mean']:.3f} is below 1.0")
    return failures


def citation_regressions(
    report: Mapping[str, Any], previous: Mapping[str, Any], *, tolerance: float = REGRESSION_TOLERANCE,
) -> list[str]:
    """Nightly metrics that fell by more than ``tolerance`` since ``previous`` (higher is better, bar the contradiction and polarity-mismatch rates).

    The nightly gate is "no regression vs the previous release": a delta, never an absolute bar,
    because the checker's own ceiling is about 80% macro-F1. Report-only metrics are skipped.

    >>> m = lambda v: {"n": 3, "mean": v}
    >>> citation_regressions({"metrics": {"citation_recall": m(0.7)}}, {"metrics": {"citation_recall": m(0.9)}})
    ['citation_recall fell from 0.900 to 0.700']
    >>> citation_regressions({"metrics": {"contradiction_rate": m(0.1)}}, {"metrics": {"contradiction_rate": m(0.3)}})
    []
    """
    lower_is_better = {"contradiction_rate", "polarity_mismatch_rate"}
    failures = []
    for name in ("citation_precision", "citation_recall", "contradiction_rate", "polarity_mismatch_rate", "source_type_accuracy"):
        now = ((report.get("metrics") or {}).get(name) or {})
        before = ((previous.get("metrics") or {}).get(name) or {})
        if not now.get("n") or not before.get("n"):
            continue
        delta = now["mean"] - before["mean"]
        if (delta > tolerance) if name in lower_is_better else (delta < -tolerance):
            failures.append(f"{name} {'rose' if name in lower_is_better else 'fell'} from {before['mean']:.3f} to {now['mean']:.3f}")
    return failures
