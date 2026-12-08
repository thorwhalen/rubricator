"""The ADR-0008 amendment (a) counter-metrics (#93): the pair is the gate, and degenerate agents fail it."""

from __future__ import annotations

from rubricator.evaluation import expected_subject
from rubricator.evaluation.counter_metrics import (
    ALWAYS_BLANK, ALWAYS_THREE, baseline_verdicts, counter_metric_failures, paradox_audit, run_arm,
    swap_fixture,
)
from rubricator.evaluation.harness import Fixture, Subject
from rubricator.stats import cohens_kappa

CRITERIA = ("pain", "market")
# Scores per alternative, per criterion: varied on purpose (a constant truth leaves kappa undefined),
# with one blank where the expected analysis has no evidence.
TRUTH = {
    "f1": {"a": (1, 5), "b": (2, 4), "c": (4, None), "d": (5, 1)},
    "f2": {"a": (3, 1), "b": (5, 2), "c": (1, 4), "d": (2, 5)},
    "g1": {"a": (5, 5), "b": (1, 2), "c": (3, 4), "d": (2, None)},
    "g2": {"a": (4, 1), "b": (2, 3), "c": (5, 5), "d": (1, 2)},
}
FAMILY = {"f1": "saas", "f2": "saas", "g1": "retail", "g2": "retail"}


def _cell(alt: str, crit: str, value: int | None) -> dict:
    assertion = {"version": 1, "value": value} if value is not None else {"version": 1, "missing": {"code": "not-evidenced"}}
    return {"alternativeId": alt, "criterionId": crit, "measure": "score", "assertions": [assertion]}


def _fixture(fid: str) -> Fixture:
    rows = TRUTH[fid]
    expected = {
        "alternatives": [{"id": a} for a in rows],
        "criteria": [{"id": c} for c in CRITERIA],
        "cells": [_cell(a, c, v) for a, vs in rows.items() for c, v in zip(CRITERIA, vs)],
    }
    return Fixture(id=fid, family=FAMILY[fid], expected=expected, sources={}, meta={}, digest=fid)


FIXTURES = [_fixture(f) for f in TRUTH]


def _position_biased() -> Subject:
    """Scores by where an alternative is listed, never by what it is: stable per order, wrong when swapped."""
    def run(fixture: Fixture, seed: int) -> dict:
        alts = [a["id"] for a in fixture.expected["alternatives"]]
        cells = [_cell(a, c, 1 + i) for i, a in enumerate(alts) for c in CRITERIA]
        return {**fixture.expected, "cells": cells}
    return Subject(name="position-biased", run=run, version="1")


def _by_seed(name: str, pick) -> Subject:
    """An agent that ignores the fixture's content and draws its score from the seed."""
    def run(fixture: Fixture, seed: int) -> dict:
        cells = [_cell(a["id"], c, pick(seed, i)) for i, a in enumerate(fixture.expected["alternatives"]) for c in CRITERIA]
        return {**fixture.expected, "cells": cells}
    return Subject(name=name, run=run, version="1")


def _blanking(share_blank: float) -> Subject:
    """Right wherever it answers, but blank on a share of the cells that have evidence."""
    def run(fixture: Fixture, seed: int) -> dict:
        cells = fixture.expected["cells"]
        keep = int(len(cells) * (1 - share_blank))
        return {**fixture.expected, "cells": [c if i < keep else _cell(c["alternativeId"], c["criterionId"], None)
                                              for i, c in enumerate(cells)]}
    return Subject(name=f"blanking-{share_blank}", run=run, version="1")


def test_the_replayed_expected_analysis_passes_every_pair() -> None:
    report = run_arm(FIXTURES, expected_subject())
    assert counter_metric_failures(report) == []
    assert report["stability"] == 1.0 and report["discrimination"] == 1.0
    assert report["position_consistency"] == 1.0
    assert report["runs"] == 3 and report["families"] == ["retail", "saas"]


def test_always_three_is_caught_by_the_discrimination_counter_metric() -> None:
    report = run_arm(FIXTURES, ALWAYS_THREE)
    assert report["stability"] == 1.0  # the number it games
    assert report["discrimination"] == 0.0
    failures = counter_metric_failures(report)
    assert failures == ["discrimination 0.00 is below 0.2; stability is 1.00: stability without discrimination"]


def test_always_blank_is_caught_by_the_blank_rate_counter_metric() -> None:
    report = run_arm(FIXTURES, ALWAYS_BLANK)
    assert report["blank_rate"] == 1.0 and report["evidence_availability"] > 0.5
    failures = counter_metric_failures(report)
    assert any(f.startswith("blank_rate_where_evidence 1.00 with evidence_availability") for f in failures)
    # With the discrimination floor out of the way, it is the blank counter-metric alone that catches it.
    assert [f.split(" ")[0] for f in counter_metric_failures(report, low_discrimination=-1.0)] == ["blank_rate_where_evidence"]


def test_both_degenerate_baselines_fail_and_each_names_its_counter_metric() -> None:
    verdicts = baseline_verdicts(FIXTURES)
    assert set(verdicts) == {"always-3", "always-blank"}
    assert [f.split(" ")[0] for f in verdicts["always-3"]] == ["discrimination"]
    assert sorted(f.split(" ")[0] for f in verdicts["always-blank"]) == ["blank_rate_where_evidence", "discrimination"]


def test_noise_added_to_a_constant_does_not_escape_the_gate() -> None:
    # Unstable, so no stability pair: low discrimination fails on its own.
    for subject in (_by_seed("3-or-4", lambda seed, i: 3 + seed % 2), _by_seed("random", lambda seed, i: 1 + (seed * 7 + i * 3) % 5)):
        report = run_arm(FIXTURES, subject)
        assert report["stability"] < 0.9
        assert any(f.startswith("discrimination") for f in counter_metric_failures(report)), subject.name


def test_an_agent_that_blanks_where_evidence_exists_is_caught_even_when_most_cells_answer() -> None:
    report = run_arm(FIXTURES, _blanking(0.6))
    assert report["blank_rate_where_evidence"] >= 0.5
    assert any(f.startswith("blank_rate_where_evidence") for f in counter_metric_failures(report))
    assert not any(f.startswith("blank_rate") for f in counter_metric_failures(run_arm(FIXTURES, _blanking(0.1))))


def test_a_subject_shown_its_alternatives_from_meta_is_swapped_by_its_own_seam() -> None:
    def read_meta(fixture: Fixture, seed: int) -> dict:
        order = fixture.meta.get("order") or [a["id"] for a in fixture.expected["alternatives"]]
        return {**fixture.expected, "cells": [_cell(a, c, 1 + i) for i, a in enumerate(order) for c in CRITERIA]}

    biased = Subject(name="meta-biased", run=read_meta, version="1")
    with_order = [Fixture(**{**f.__dict__, "meta": {"order": [a["id"] for a in f.expected["alternatives"]]}}) for f in FIXTURES]

    def swapper(f: Fixture) -> Fixture:
        return Fixture(**{**f.__dict__, "meta": {"order": list(reversed(f.meta["order"]))}})

    assert run_arm(with_order, biased)["position_consistency"] == 1.0  # the default swap never reaches it
    assert run_arm(with_order, biased, swapper=swapper)["position_consistency"] < 0.5


def test_a_position_biased_agent_is_caught_by_the_ab_ba_swap() -> None:
    failures = counter_metric_failures(run_arm(FIXTURES, _position_biased()))
    assert any(f.startswith("position_consistency") and "AB/BA" in f for f in failures)


def test_the_swap_runs_on_every_scored_fixture() -> None:
    report = run_arm(FIXTURES, expected_subject())
    for row in report["perRun"]:
        assert set(row["position_consistency_by_fixture"]) == set(TRUTH)


def test_swap_fixture_reverses_the_order_and_changes_nothing_else() -> None:
    original = FIXTURES[0]
    swapped = swap_fixture(original)
    assert [a["id"] for a in swapped.expected["alternatives"]] == ["d", "c", "b", "a"]
    assert sorted(map(str, swapped.expected["cells"])) == sorted(map(str, original.expected["cells"]))
    assert [a["id"] for a in original.expected["alternatives"]] == ["a", "b", "c", "d"]  # input untouched


def test_the_protocol_floor_is_three_runs_over_two_corpora() -> None:
    one_corpus = [f for f in FIXTURES if f.family == "saas"]
    failures = counter_metric_failures(run_arm(one_corpus, expected_subject(), runs=2))
    assert any("2 runs, at least 3" in f for f in failures)
    assert any("1 corpus, at least 2" in f for f in failures)


def test_a_report_that_did_not_swap_does_not_pass() -> None:
    failures = counter_metric_failures(run_arm(FIXTURES, expected_subject(), swap=False))
    assert failures == ["position_consistency: the AB/BA swap did not run"]


def test_an_unmeasured_discrimination_is_not_a_pass() -> None:
    # Truth constant on every fixture and the subject agrees: kappa is undefined everywhere.
    flat = [Fixture(id="x", family="a", expected={"alternatives": [{"id": "a"}, {"id": "b"}], "criteria": [{"id": "c"}],
                    "cells": [_cell("a", "c", 3), _cell("b", "c", 3)]}, sources={}, meta={}, digest="x")]
    report = run_arm(flat, expected_subject())
    assert report["discrimination"] is None
    assert any("discrimination was not measured" in f for f in counter_metric_failures(report))


def test_the_paradox_audit_reports_stability_up_with_discrimination_down() -> None:
    points = [
        {"run": 0, "stability": 0.70, "discrimination": 0.60},
        {"run": 1, "stability": 0.85, "discrimination": 0.40},  # paradox
        {"run": 2, "stability": 0.80, "discrimination": 0.50},
        {"run": 3, "stability": None, "discrimination": 0.1},  # skipped, not guessed
    ]
    found = paradox_audit(points)
    assert found == [{"from": 0, "to": 1, "stability": [0.70, 0.85], "discrimination": [0.60, 0.40]}]


def test_the_arm_report_carries_its_paradoxes() -> None:
    assert run_arm(FIXTURES, expected_subject())["paradoxes"] == []


def test_cohens_kappa_corrects_for_chance() -> None:
    assert cohens_kappa([3, 3, 3, 3], [1, 2, 3, 3]) == 0.0
    assert cohens_kappa([1, 2, 3], [1, 2, 3]) == 1.0
    assert cohens_kappa([1, 1], [1, 1]) is None
    assert cohens_kappa([], []) is None
    # A hand computation: observed 3/4, chance 0.5*0.5 + 0.5*0.5 = 0.5 -> kappa 0.5
    assert cohens_kappa(["y", "y", "n", "n"], ["y", "n", "n", "n"]) == 0.5


def test_a_subject_that_mutates_a_swapped_fixture_changes_nothing_outside_it() -> None:
    fixtures = [_fixture(next(iter(TRUTH)))]
    before = dict(fixtures[0].sources)

    def run(fixture, seed):
        fixture.sources["planted"] = b"x"
        return fixture.expected

    run_arm(fixtures, Subject(name="mutating", run=run, version="1"), runs=2)
    assert dict(fixtures[0].sources) == before
