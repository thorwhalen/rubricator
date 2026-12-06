"""The citation metric table (#89): the ladder is tier 1, precision and recall are separate, the probe is report-only."""

from __future__ import annotations

from rubricator.evaluation import (
    REPORT_ONLY, citation_gate, citation_regressions, citation_suite, expected_subject, run_suite, SUITES, gate,
)
from rubricator.evaluation.harness import Fixture

SOURCE = "Alpha is supported until 30 June 2029. Beta ships monthly. Gamma was retired."
QUOTE_OK = "supported until 30 June 2029"
QUOTE_PARAPHRASE = "alpha has vendor support through mid 2029"


def _ref(quote, *, target="rendition:doc", stance="supports"):
    return {"id": "e", "target": target, "sourceType": "primary", "stance": stance,
            "selectors": [{"type": "TextQuoteSelector", "exact": quote}]}


def _cell(alt, evidence, *, justification="Alpha is supported until 30 June 2029"):
    return {"alternativeId": alt, "criterionId": "c", "measure": "score",
            "assertions": [{"version": 1, "value": 4, "justification": justification, "evidence": evidence}]}


def _fixture(*cells) -> Fixture:
    expected = {"alternatives": [{"id": c["alternativeId"]} for c in cells], "criteria": [{"id": "c"}], "cells": list(cells)}
    return Fixture(id="f", family="k", expected=expected, sources={"doc.txt": SOURCE.encode()}, meta={}, digest="d")


class StubChecker:
    """Supports a claim when some passage contains 'supported until'; contradicts on 'retired'."""

    def supports(self, claim, passages):
        return any("supported until" in p for p in passages)

    def contradicts(self, claim, passage):
        return "retired" in passage


def _value(fixture, metrics, name):
    report = run_suite([fixture], metrics, subject=expected_subject())
    return report["metrics"][name]["mean"], report


def test_tier1_is_the_ladders_verdicts_against_the_fixture_sources() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]), _cell("b", [_ref(QUOTE_PARAPHRASE)]),
                  _cell("c", [_ref(QUOTE_OK, target="rendition:missing")]))
    assert _value(fx, citation_suite(), "citation_resolvability")[0] == 2 / 3
    assert _value(fx, citation_suite(), "quote_verbatim_rate")[0] == 1 / 3  # the paraphrase is not verbatim


def test_a_folded_punctuation_quote_counts_as_verbatim() -> None:
    fx = _fixture(_cell("a", [_ref("Supported until 30 June, 2029!")]))
    assert _value(fx, citation_suite(), "quote_verbatim_rate")[0] == 1.0


def test_the_citations_suite_gates_on_tier1_and_is_registered() -> None:
    bad = _fixture(_cell("a", [_ref(QUOTE_PARAPHRASE)]))
    _, report = _value(bad, citation_suite(), "quote_verbatim_rate")
    assert gate("citations", report) == ["quote_verbatim_rate 0.000 is below 1.0"]
    good = _fixture(_cell("a", [_ref(QUOTE_OK)]))
    _, report = _value(good, citation_suite(), "quote_verbatim_rate")
    assert gate("citations", report) == []
    assert "citations" in SUITES


def test_precision_and_recall_are_separate_numbers() -> None:
    # One statement cites two spans: one carries the claim, one is beside the point.
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), _ref("Beta ships monthly")]))
    suite = citation_suite(checker=StubChecker())
    recall, report = _value(fx, suite, "citation_recall")
    precision = report["metrics"]["citation_precision"]["mean"]
    assert recall == 1.0 and precision == 0.5  # the cell is supported, one citation of two is irrelevant
    assert {"citation_precision", "citation_recall", "contradiction_rate"} <= set(report["metrics"])


def test_an_unsupported_statement_has_neither_recall_nor_precision() -> None:
    fx = _fixture(_cell("a", [_ref("Beta ships monthly")]))
    suite = citation_suite(checker=StubChecker())
    recall, report = _value(fx, suite, "citation_recall")
    assert recall == 0.0 and report["metrics"]["citation_precision"]["mean"] == 0.0


def test_contradiction_rate_counts_statements_with_a_contradicting_cited_passage() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), _ref("Gamma was retired")]), _cell("b", [_ref(QUOTE_OK)]))
    assert _value(fx, citation_suite(checker=StubChecker()), "contradiction_rate")[0] == 0.5


def test_counter_evidence_is_reported_and_never_gated() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]))
    probe = lambda claim, k: ["Gamma was retired", "Beta ships monthly"][:k]  # noqa: E731
    suite = citation_suite(checker=StubChecker(), probe=probe, k=2)
    value, report = _value(fx, suite, "counter_evidence_missed@2")
    assert value == 1.0  # the contradicting passage was retrievable and uncited
    assert report["metrics"]["counter_evidence_missed@2"]["tier"] == "release"
    assert gate("citations", report) == []  # tier 1 is clean; the probe at 1.0 does not gate
    assert citation_gate(report) == [] and "counter_evidence_missed@k" in REPORT_ONLY


def test_a_counter_passage_the_cell_already_cites_is_not_missed() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), _ref("Gamma was retired", stance="contradicts")]))
    probe = lambda claim, k: ["Gamma was retired"]  # noqa: E731
    value, _ = _value(fx, citation_suite(checker=StubChecker(), probe=probe, k=1), "counter_evidence_missed@1")
    assert value == 0.0


def test_tier2_alone_never_gates() -> None:
    assert citation_gate({"metrics": {"citation_recall": {"n": 3, "mean": 0.0}}}) == [
        "citation_resolvability was not measured", "quote_verbatim_rate was not measured"]


def test_the_nightly_gate_is_no_regression_against_the_previous_release() -> None:
    m = lambda v: {"metrics": {"citation_precision": {"n": 3, "mean": v}}}  # noqa: E731
    assert citation_regressions(m(0.70), m(0.90)) == ["citation_precision fell from 0.900 to 0.700"]
    assert citation_regressions(m(0.89), m(0.90)) == []
    assert citation_regressions(m(0.1), {"metrics": {}}) == []  # nothing to compare to
