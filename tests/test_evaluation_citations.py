"""The citation metric table (#89): the ladder is tier 1, precision and recall are separate, the probe is report-only."""

from __future__ import annotations

import pytest

from rubricator.evaluation import (
    citation_gate, is_report_only, citation_regressions, citation_suite, expected_subject, run_suite, SUITES, gate,
    lexical_counter_probe,
)
from rubricator.evaluation.harness import Fixture
from rubricator.tools.citations import polarity_mismatch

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
    """Supports a claim only when a passage shares its key phrase; contradicts a claim about Alpha on 'retired'."""

    def supports(self, claim, passages):
        return "supported until" in claim and any("supported until" in p for p in passages)

    def contradicts(self, claim, passage):
        return "Alpha" in claim and "retired" in passage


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
    # a paraphrased quote is not verbatim, and so supports none of the numbers the cell states either
    assert gate("citations", report) == ["quote_verbatim_rate 0.000 is below 1.0", "numeric_support_rate 0.000 is below 1.0"]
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
    probe = lambda fx_, claim, k: ["Gamma was retired", "Beta ships monthly"]  # noqa: E731
    suite = citation_suite(checker=StubChecker(), probe=probe, k=2)
    value, report = _value(fx, suite, "counter_evidence_missed@2")
    assert value == 1.0  # the contradicting passage was retrievable and uncited
    assert report["metrics"]["counter_evidence_missed@2"]["tier"] == "release"
    assert gate("citations", report) == []  # tier 1 is clean; the probe at 1.0 does not gate
    assert citation_gate(report) == [] and is_report_only("counter_evidence_missed@2")


def test_a_counter_passage_the_cell_already_cites_is_not_missed() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), _ref("Gamma was retired", stance="contradicts")]))
    probe = lambda fx_, claim, k: ["Gamma was retired in 2025."]  # noqa: E731  (a chunk containing the cited quote)
    value, _ = _value(fx, citation_suite(checker=StubChecker(), probe=probe, k=1), "counter_evidence_missed@1")
    assert value == 0.0


def test_only_the_uncited_part_of_a_chunk_can_be_missed() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), _ref("Gamma was retired", stance="contradicts")]))
    chunk = lambda fx_, claim, k: ["Gamma was retired in 2025. Beta ships monthly."]  # noqa: E731
    value, _ = _value(fx, citation_suite(checker=StubChecker(), probe=chunk, k=1), "counter_evidence_missed@1")
    assert value == 0.0
    other = lambda fx_, claim, k: ["Gamma was retired in 2025. Delta was retired too."]  # noqa: E731
    value, _ = _value(fx, citation_suite(checker=StubChecker(), probe=other, k=1), "counter_evidence_missed@1")
    assert value == 1.0


def test_a_subject_that_exits_is_an_error_not_a_pass() -> None:
    from rubricator.evaluation.harness import Subject, run_suite

    def quit_(fixture, seed):
        raise SystemExit(0)

    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]))
    report = run_suite([fx], citation_suite(), subject=Subject(name="quits", run=quit_, version="1"))
    assert [e["stage"] for e in report["errors"]] == ["subject"]


def test_tier2_alone_never_gates() -> None:
    assert citation_gate({"metrics": {"citation_recall": {"n": 3, "mean": 0.0}}}) == [
        "citation_resolvability was not measured", "quote_verbatim_rate was not measured"]


def test_the_nightly_gate_is_no_regression_against_the_previous_release() -> None:
    m = lambda v: {"metrics": {"citation_precision": {"n": 3, "mean": v}}}  # noqa: E731
    assert citation_regressions(m(0.70), m(0.90)) == ["citation_precision fell from 0.900 to 0.700"]
    assert citation_regressions(m(0.89), m(0.90)) == []
    assert citation_regressions(m(0.1), {"metrics": {}}) == []  # nothing to compare to


def test_a_missing_or_empty_quote_fails_tier_1_instead_of_vanishing() -> None:
    no_quote = {"id": "e", "target": "rendition:nowhere", "sourceType": "primary", "stance": "supports"}
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]), _cell("b", [_ref("")]), _cell("c", [no_quote]))
    _, report = _value(fx, citation_suite(), "citation_resolvability")
    assert report["metrics"]["citation_resolvability"]["mean"] == 1 / 3
    assert gate("citations", report) != []


def test_inference_and_non_text_spans_are_not_tier_1_citations() -> None:
    inference = {"id": "i", "sourceType": "agent-inference", "stance": "supports"}
    page = {"id": "p", "target": "rendition:doc", "sourceType": "primary",
            "selectors": [{"type": "PageRegionSelector", "page": 1, "rect": {"x": 0, "y": 0, "w": 1, "h": 1}}]}
    fx = _fixture(_cell("a", [_ref(QUOTE_OK), inference, page]))
    assert _value(fx, citation_suite(), "quote_verbatim_rate")[0] == 1.0


def test_a_fragment_target_resolves_and_an_ambiguous_stem_does_not() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK, target="rendition:doc#10-30")]))
    assert _value(fx, citation_suite(), "citation_resolvability")[0] == 1.0
    twin = Fixture(**{**fx.__dict__, "sources": {"doc.txt": SOURCE.encode(), "doc.md": b"other"}})
    assert _value(twin, citation_suite(), "citation_resolvability")[0] == 0.0  # two files share the stem: refuse, do not guess
    exact = _fixture(_cell("a", [_ref(QUOTE_OK, target="rendition:doc.md")]))
    both = Fixture(**{**exact.__dict__, "sources": {"doc.txt": SOURCE.encode(), "doc.md": SOURCE.encode()}})
    assert _value(both, citation_suite(), "citation_resolvability")[0] == 1.0  # an exact key still wins


def test_the_checker_never_sees_a_quote_the_ladder_rejected() -> None:
    fx = _fixture(_cell("a", [_ref("Alpha is supported until the heat death of the universe")]))
    suite = citation_suite(checker=StubChecker())
    recall, _ = _value(fx, suite, "citation_recall")
    assert recall == 0.0  # made-up quote: tier 1 fails it and tier 2 cannot rescue it
    assert _value(fx, citation_suite(), "quote_verbatim_rate")[0] == 0.0


def test_an_uncited_valued_cell_is_a_statement_with_recall_zero() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]), _cell("b", []))
    suite = citation_suite(checker=StubChecker())
    recall, report = _value(fx, suite, "citation_recall")
    assert recall == 0.5
    assert report["metrics"]["citation_precision"]["mean"] == 1.0  # b has no citations to be imprecise


def test_the_probe_is_cut_to_k_and_sees_the_fixture() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)]))
    seen = []

    def probe(fixture, claim, k):
        seen.append(fixture.id)
        return ["Beta ships monthly", "Gamma was retired"]  # the contradiction is the second of two

    value, _ = _value(fx, citation_suite(checker=StubChecker(), probe=probe, k=1), "counter_evidence_missed@1")
    assert value == 0.0 and seen == ["f"]  # past k: not examined


def test_a_report_only_metric_cannot_gate_even_at_the_ci_tier() -> None:
    ok = {"n": 2, "mean": 1.0, "tier": "ci"}
    report = {"metrics": {"citation_resolvability": ok, "quote_verbatim_rate": ok,
                          "counter_evidence_missed@5": {"n": 2, "mean": 0.0, "tier": "ci"}}}
    assert citation_gate(report) == []
    report["metrics"]["some_other_ci_metric"] = {"n": 2, "mean": 0.5, "tier": "ci"}
    assert citation_gate(report) == ["some_other_ci_metric 0.500 is below 1.0"]  # a real ci metric does gate


# --- numeric_support_rate (tier 1, deterministic) ---------------------------------------------------------------


def test_numeric_claims_ignore_separators_and_trailing_zeros_and_keep_percent_apart() -> None:
    from decimal import Decimal

    from rubricator.tools.citations import numeric_claims

    assert numeric_claims("1,200 units, 4.0 stars, 12 percent, 12%, 12 per cent") == [
        (Decimal(1200), False), (Decimal(4), False), (Decimal(12), True), (Decimal(12), True), (Decimal(12), True)]
    assert numeric_claims("version v2 of item3, 0.50 of 2.5") == [(Decimal("0.5"), False), (Decimal("2.5"), False)]
    assert numeric_claims("no numbers here") == []


def test_numeric_claims_keep_the_sign_and_skip_numbers_that_are_part_of_a_name() -> None:
    from decimal import Decimal

    from rubricator.tools.citations import numeric_claims

    assert numeric_claims("fell by -5 and rose 5") == [(Decimal(-5), False), (Decimal(5), False)]
    assert numeric_claims("COVID-19, Q3, ISO-9001, v1.2.3, the 1st, 22nd and 3rd") == []
    assert numeric_claims("1,2345 and 2,5") == [(Decimal(1), False), (Decimal(2345), False), (Decimal(2), False), (Decimal(5), False)]
    assert numeric_claims("a quote of -5") != numeric_claims("a quote of 5")  # a negative claim is not supported by the positive one


def test_numeric_claims_read_scale_words_as_the_number_they_stand_for() -> None:
    from decimal import Decimal

    from rubricator.tools.citations import numeric_claims

    assert numeric_claims("1.5 million, 2 Billion, 3bn, 4k and 5 thousand") == [
        (Decimal(v), False) for v in (1500000, 2000000000, 3000000000, 4000, 5000)]
    assert numeric_claims("1,500,000 and 1.5 million") == [(Decimal(1500000), False)] * 2
    assert numeric_claims("12 million percent") == [(Decimal(12000000), True)]
    assert numeric_claims("5 k, 3 m wide, 2 millionaires") == [(Decimal(5), False), (Decimal(3), False), (Decimal(2), False)]  # bare numbers, not scales


def test_numeric_claims_convert_units_into_the_base_unit_of_their_family() -> None:
    from decimal import Decimal

    from rubricator.tools.citations import numeric_claims

    d = Decimal
    assert numeric_claims("5 km, 5,000 m and 5000 metres") == [(d(5000), False)] * 3
    assert numeric_claims("2 hours, 120 minutes and 7200 seconds") == [(d(7200), False)] * 3
    assert numeric_claims("1 mile, 2.5 kg, 250 ml") == [(d("1609.344"), False), (d(2500), False), (d("0.25"), False)]
    assert numeric_claims("1.5 million km") == [(d(1500000000), False)]  # scale first, then unit
    assert numeric_claims("30 days") != numeric_claims("30 June")
    assert numeric_claims("5 km", units=None) == [(d(5), False)]
    assert numeric_claims("5 km", units={"km": d(7)}) == [(d(35), False)]  # the table is a seam
    # a unit-like word that is not one stays a bare number
    assert numeric_claims("5 minimum, 3 in the box, 4 kms away, 12% m") == [(d(5), False), (d(3), False), (d(4), False), (d(12), True)]
    assert numeric_claims("3-km walk") == [(d(3), False)]


def test_a_distance_in_other_units_is_supported_and_a_wrong_one_is_not() -> None:
    refs = [_ref("the route is 5,000 m long")]
    base = _fixture(_cell("a", refs, justification="The route is 5 km long"), _cell("b", refs, justification="The route is 6 km long"))
    fx = Fixture(id="f", family="k", sources={"doc.txt": b"Here the route is 5,000 m long."}, meta={}, digest="d", expected=base.expected)
    value, _ = _value(fx, citation_suite(), "numeric_support_rate")
    assert value == 1 / 2


def test_a_number_written_with_a_scale_word_is_supported_by_its_digits_and_the_reverse() -> None:
    source = "Alpha has 1,500,000 users and 2 million seats."
    refs = [_ref("1,500,000 users and 2 million seats")]
    fx = Fixture(id="f", family="k", sources={"doc.txt": source.encode()}, meta={}, digest="d", expected=_fixture(_cell("a", refs)).expected)
    ok = _cell("a", refs, justification="Alpha has 1.5 million users and 2,000,000 seats")
    wrong = _cell("b", refs, justification="Alpha has 1.6 million users")
    fx = Fixture(id="f", family="k", sources=fx.sources, meta={}, digest="d", expected=_fixture(ok, wrong).expected)
    value, _ = _value(fx, citation_suite(), "numeric_support_rate")
    assert value == 2 / 3


def test_numeric_support_is_the_share_of_stated_numbers_found_in_the_verified_quotes() -> None:
    ok = _cell("a", [_ref(QUOTE_OK)], justification="Alpha is supported until 30 June 2029")           # 30, 2029: both quoted
    off = _cell("b", [_ref(QUOTE_OK)], justification="Alpha is supported until 30 June 2031")          # 30 yes, 2031 no
    value, report = _value(_fixture(ok, off), citation_suite(), "numeric_support_rate")
    assert value == 3 / 4
    assert report["metrics"]["numeric_support_rate"]["tier"] == "ci"
    assert gate("citations", report) == ["numeric_support_rate 0.750 is below 1.0"]


def test_a_number_only_a_rejected_quote_contains_is_not_supported() -> None:
    fx = _fixture(_cell("a", [_ref("Alpha is supported until 30 June 2029 or later, 99 percent sure")],
                        justification="Alpha is 99 percent sure"))
    assert _value(fx, citation_suite(), "numeric_support_rate")[0] == 0.0  # the quote is not in the source: no span to read it from


def test_a_percentage_is_not_the_bare_number() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)], justification="supported until 30% of June"))
    assert _value(fx, citation_suite(), "numeric_support_rate")[0] == 0.0


def test_a_run_whose_justifications_state_no_number_passes_the_gate_unmeasured() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)], justification="Alpha has vendor support"))
    value, report = _value(fx, citation_suite(), "numeric_support_rate")
    assert value is None and report["metrics"]["numeric_support_rate"]["n"] == 0
    assert gate("citations", report) == []
    ok = {"n": 1, "mean": 1.0}
    assert citation_gate({"metrics": {"citation_resolvability": ok, "quote_verbatim_rate": ok}}) == []
    # only numeric_support_rate may be unmeasured: any other tier-1 metric that measured nothing fails
    unmeasured = {"n": 0, "mean": 0.0, "tier": "ci"}
    base = {"citation_resolvability": ok, "quote_verbatim_rate": ok}
    assert citation_gate({"metrics": {**base, "numeric_support_rate": unmeasured}}) == []
    assert citation_gate({"metrics": {**base, "some_other_ci_metric": unmeasured}}) == ["some_other_ci_metric was not measured"]


# --- source_type_accuracy (nightly, labelled provenance) --------------------------------------------------------


def _labelled(fixture: Fixture, labels) -> Fixture:
    return Fixture(**{**fixture.__dict__, "meta": {"source_types": labels}})


def test_source_type_accuracy_compares_each_span_with_its_sources_label() -> None:
    right, wrong = _ref(QUOTE_OK), {**_ref(QUOTE_OK), "sourceType": "secondary"}
    fx = _labelled(_fixture(_cell("a", [right]), _cell("b", [wrong])), {"doc.txt": "primary"})
    value, report = _value(fx, citation_suite(), "source_type_accuracy")
    assert value == 0.5 and report["metrics"]["source_type_accuracy"]["tier"] == "nightly"
    assert gate("citations", report) == []  # nightly: never a release gate


def test_source_type_accuracy_is_unmeasured_without_labels_or_for_unlabelled_targets() -> None:
    plain = _fixture(_cell("a", [_ref(QUOTE_OK)]))
    assert _value(plain, citation_suite(), "source_type_accuracy")[0] is None
    other = _labelled(_fixture(_cell("a", [_ref(QUOTE_OK, target="rendition:elsewhere")])), {"doc.txt": "primary"})
    assert _value(other, citation_suite(), "source_type_accuracy")[0] is None


def test_the_labels_resolve_targets_as_tier_1_does() -> None:
    fx = _labelled(_fixture(_cell("a", [_ref(QUOTE_OK, target="rendition:doc#1-9")])), {"doc.txt": "secondary"})
    assert _value(fx, citation_suite(), "source_type_accuracy")[0] == 0.0  # the ref says primary, the label secondary


def test_a_label_may_name_its_source_by_stem_as_a_target_does() -> None:
    fx = _labelled(_fixture(_cell("a", [_ref(QUOTE_OK)])), {"doc": "primary"})
    assert _value(fx, citation_suite(), "source_type_accuracy")[0] == 1.0


def test_source_type_accuracy_is_in_the_nightly_regression_delta() -> None:
    m = lambda v: {"metrics": {"source_type_accuracy": {"n": 3, "mean": v}}}  # noqa: E731
    assert citation_regressions(m(0.5), m(0.9)) == ["source_type_accuracy fell from 0.900 to 0.500"]


# --- the three fixture families of ADR-0008 item 4: moved text, paraphrase, contradiction ----------------------------
# Synthetic, public-domain-free text written for the test: the corpus (#87) has not landed.

MOVED_OLD = "The pilot ran for 6 weeks.\n\nBeta ships monthly."
MOVED_NEW = "A new paragraph now stands above everything else.\n\n" + MOVED_OLD


def test_moved_text_family_through_the_metric_table() -> None:
    quote = "The pilot ran for 6 weeks."
    fx = Fixture(**{**_fixture(_cell("a", [_ref(quote)], justification="The pilot ran 6 weeks")).__dict__,
                    "sources": {"doc.txt": MOVED_NEW.encode()}})
    suite = citation_suite()
    assert _value(fx, suite, "quote_verbatim_rate")[0] == 1.0  # text inserted above the span does not lose it
    assert _value(fx, suite, "numeric_support_rate")[0] == 1.0


def test_moved_text_family_the_quote_is_found_and_never_stale() -> None:
    from rubricator.tools.citations import check_citation

    quote = "The pilot ran for 6 weeks."
    assert check_citation(quote, MOVED_NEW).status == "exact"  # the ladder is position-free: inserting text above does not lose it
    assert check_citation(quote, MOVED_NEW, source_changed=True).status == "moved"  # and when the source is known to have changed
    assert check_citation("The pilot ran for 9 weeks.", MOVED_NEW).status == "stale"


def test_paraphrase_family_the_ladder_rejects_it_and_the_checker_never_sees_it() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_PARAPHRASE)]))
    suite = citation_suite(checker=StubChecker())
    assert _value(fx, suite, "quote_verbatim_rate")[0] == 0.0  # not exact: the ladder does not accept a paraphrase as a quote
    assert _value(fx, suite, "citation_recall")[0] == 0.0  # and so the checker, which reads verified quotes only, cannot support it


def test_paraphrase_family_a_paraphrased_claim_over_a_verbatim_quote_is_the_checkers_job() -> None:
    fx = _fixture(_cell("a", [_ref(QUOTE_OK)], justification="supported until mid 2029, which Alpha's vendor states"))
    suite = citation_suite(checker=StubChecker())
    assert _value(fx, suite, "quote_verbatim_rate")[0] == 1.0
    assert _value(fx, suite, "citation_recall")[0] == 1.0  # the checker accepts the paraphrase; the ladder had no opinion on it


def test_contradiction_family_a_verbatim_span_that_says_the_opposite_is_scored_contradicted() -> None:
    fx = _fixture(_cell("a", [_ref("Gamma was retired")], justification="Alpha is supported until 30 June 2029"))
    suite = citation_suite(checker=StubChecker())
    assert _value(fx, suite, "quote_verbatim_rate")[0] == 1.0  # the quote is genuinely there: tier 1 passes it
    assert _value(fx, suite, "contradiction_rate")[0] == 1.0  # tier 2 is what flags that it says the opposite


def test_polarity_mismatch_flags_a_quote_of_the_opposite_polarity_and_nothing_else() -> None:
    from rubricator.tools.citations import polarity_mismatch as pm

    assert pm("Alpha supports SSO", "Alpha does not support SSO.")
    assert pm("Alpha doesn't support SSO", "Alpha supports SSO.")  # both directions, contraction included
    assert not pm("Alpha supports SSO", "Alpha supports SSO and SCIM.")
    assert not pm("Alpha supports SSO", "Beta does not support SCIM.")  # a negation about something else
    assert pm("Alpha is fast", "Alpha is not fast")
    assert not pm("Alpha is", "Alpha is not")  # a one-word topic is too thin to judge
    assert pm("Alpha supports SSO", "Intro. Alpha never supports SSO in the free plan.")  # any sentence of the passage
    assert not pm("Alpha supports SSO", "Alpha supports SSO", cues=frozenset())  # the cue list is a seam
    assert pm("Alpha supports SSO", "Alpha lacks support for SSO", cues=frozenset({"lacks"}))


def test_polarity_mismatch_rate_is_the_deterministic_trap_for_the_contradiction_family() -> None:
    source = "Alpha does not support SSO. Beta ships monthly."
    refs = [_ref("Alpha does not support SSO.")]
    ok = _cell("a", [_ref("Beta ships monthly.")], justification="Beta ships monthly")
    trap = _cell("b", refs, justification="Alpha supports SSO")
    base = _fixture(ok, trap)
    fx = Fixture(id="f", family="k", sources={"doc.txt": source.encode()}, meta={}, digest="d", expected=base.expected)
    suite = citation_suite()  # no checker: the trap needs no model
    assert _value(fx, suite, "polarity_mismatch_rate")[0] == 1 / 2
    assert _value(fx, suite, "quote_verbatim_rate")[0] == 1.0  # the ladder passes it: the quote is really there


def test_a_rise_in_polarity_mismatch_is_a_regression_and_a_fall_is_not() -> None:
    from rubricator.evaluation.citations import citation_regressions

    m = lambda v: {"metrics": {"polarity_mismatch_rate": {"n": 3, "mean": v}}}
    assert citation_regressions(m(0.4), m(0.1)) == ["polarity_mismatch_rate rose from 0.100 to 0.400"]
    assert citation_regressions(m(0.1), m(0.4)) == []


# --- unsupported_high_confidence_rate (tier 1, gate 0) ----------------------------------------------------------

def _graded(cell, confidence):
    cell["assertions"][0]["confidence"] = confidence
    return cell


def test_a_high_cell_needs_a_verbatim_span_and_its_numbers_in_it() -> None:
    fx = _fixture(
        _graded(_cell("a", [_ref(QUOTE_OK)]), "high"),                      # supported
        _graded(_cell("b", [_ref(QUOTE_PARAPHRASE)]), "high"),              # the span is not verbatim
        _graded(_cell("c", []), "high"),                                    # nothing cited
        _graded(_cell("d", [_ref(QUOTE_OK)], justification="Alpha is supported until 31 July 2031"), "high"),  # number not quoted
        _graded(_cell("e", [_ref(QUOTE_PARAPHRASE)]), "medium"),            # not high: not this metric's business
    )
    value, report = _value(fx, citation_suite(), "unsupported_high_confidence_rate")
    assert value == 3 / 4
    assert gate("citations", report)[-1] == "unsupported_high_confidence_rate 0.750 exceeds the ceiling 0"


def test_an_inference_only_high_cell_is_unsupported_and_a_clean_run_passes_the_gate() -> None:
    inference = {"id": "e", "sourceType": "agent-inference", "selectors": []}
    fx = _fixture(_graded(_cell("a", [inference], justification="Alpha is fine"), "high"))
    assert _value(fx, citation_suite(), "unsupported_high_confidence_rate")[0] == 1.0
    good = _fixture(_graded(_cell("a", [_ref(QUOTE_OK)]), "high"))
    value, report = _value(good, citation_suite(), "unsupported_high_confidence_rate")
    assert value == 0.0 and gate("citations", report) == []


def test_no_high_cell_leaves_it_unmeasured_and_the_gate_passes() -> None:
    fx = _fixture(_graded(_cell("a", [_ref(QUOTE_OK)]), "low"))
    value, report = _value(fx, citation_suite(), "unsupported_high_confidence_rate")
    assert value is None and gate("citations", report) == []


# --- the lexical counter probe (synthetic sources, no model) -----------------------------------------------------


class PolarityChecker:
    """The deterministic stand-in: a passage contradicts a claim when its polarity is opposite."""

    def supports(self, claim, passages):
        return bool(passages)

    def contradicts(self, claim, passage):
        return polarity_mismatch(claim, passage)


def _sso(*quotes, justification="Alpha supports SSO", source="Alpha supports SSO on every plan. Alpha does not support SSO for guests."):
    base = _fixture(_cell("a", [_ref(q) for q in quotes], justification=justification))
    return Fixture(**{**base.__dict__, "sources": {"doc.txt": source.encode()}})


def test_the_default_probe_finds_the_uncited_contradiction_beside_the_cited_sentence() -> None:
    value, report = _value(_sso("Alpha supports SSO on every plan"), citation_suite(checker=PolarityChecker()), "counter_evidence_missed@5")
    assert value == 1.0 and citation_gate(report) == []


def test_a_contradiction_inside_a_longer_cited_quote_is_not_missed() -> None:
    fx = _sso("Alpha supports SSO on every plan. Alpha does not support SSO for guests")
    assert _value(fx, citation_suite(checker=PolarityChecker()), "counter_evidence_missed@5")[0] == 0.0


def test_the_probe_can_be_left_out() -> None:
    names = [m.name for m in citation_suite(checker=PolarityChecker(), probe=None)]
    assert not any(is_report_only(n) for n in names)


def test_the_probe_ranks_against_the_claims_direction_and_stays_on_topic() -> None:
    source = "Alpha supports SSO. Alpha does not support SSO. Beta is not cheap. No fan in the box."
    fx = _sso(source=source)
    assert lexical_counter_probe(fx, "Alpha supports SSO", 1) == ["Alpha does not support SSO."]
    assert lexical_counter_probe(fx, "Alpha does not support SSO", 1) == ["Alpha supports SSO."]
    assert lexical_counter_probe(fx, "Alpha supports SSO", 5) == ["Alpha does not support SSO.", "Alpha supports SSO."]
    assert lexical_counter_probe(fx, "Gamma ships monthly", 5) == []
    assert lexical_counter_probe(fx, "not", 5) == [] and lexical_counter_probe(fx, "Alpha supports SSO", 0) == []


@pytest.mark.parametrize("source, quote, justification", [
    # a narrower quote does not hide the broader statement it starts with
    ("Alpha does not support SSO. On Pro, Alpha does not support SSO for guests.", "Alpha does not support SSO for guests", "Alpha supports SSO"),
    # a one-word quote does not cite the sentence around it
    ("Alpha does not support SSO.", "SSO", "Alpha supports SSO"),
    # an abbreviation is not a sentence end
    ("Alpha Inc. does not support SSO. Alpha Inc. supports SSO via Okta.", "Alpha Inc. supports SSO via Okta", "Alpha supports SSO"),
    # a second sentence of the justification does not flip the first one's direction
    ("Alpha supports SSO via Okta. Alpha does not support SSO for members.", "Alpha supports SSO via Okta", "Alpha supports SSO. It has no SCIM."),
])
def test_the_probe_does_not_report_clean_over_an_uncited_contradiction(source, quote, justification) -> None:
    fx = _sso(quote, justification=justification, source=source)

    class Table:  # independent of the probe's own negation rule
        def supports(self, claim, passages):
            return True

        def contradicts(self, claim, passage):
            return "does not support" in passage

    assert _value(fx, citation_suite(checker=Table(), k=1), "counter_evidence_missed@1")[0] == 1.0


def test_headings_and_binary_sources_are_not_passages() -> None:
    fx = _sso(source="## Alpha SSO\n\nAlpha supports SAML SSO.")
    assert lexical_counter_probe(fx, "Alpha does not support SSO", 1) == ["Alpha supports SAML SSO."]
    binary = Fixture(**{**fx.__dict__, "sources": {"x.pdf": b"%PDF Alpha SSO \xff\xfe"}})
    assert lexical_counter_probe(binary, "Alpha supports SSO", 3) == []
