"""``analysis_get`` returns every criterion field ``criteria_set`` takes, so sending the view back changes nothing."""

from __future__ import annotations

import pytest

from rubricator.clock import fixed_clock
from rubricator.compose import build_runtime
from rubricator.ids import sequential_ids
from rubricator.surface import bind
from rubricator.surface.frozen import CRITERION

ANCHORS = [{"level": "1", "text": "none"}, {"level": "3", "text": "some"}, {"level": "5", "text": "all"}]
FLOOR = {"threshold": 3, "rationale": "below 3 the shelf sags"}
#: Two criteria with every field of the frozen shape between them: a floor needs a direction,
#: so the one with a target has none (ADR-0019 clause 7).
AIMED = {"id": "depth", "label": "Depth", "scale": "ordinal-1-5-anchored", "preference": "target",
         "target": 4, "anchors": ANCHORS, "missingCodes": []}
FULL = {
    "id": "load", "label": "Load", "scale": "ordinal-1-5-anchored", "preference": "increasing",
    "anchors": ANCHORS,
    "missingCodes": [{"id": "lab-only", "broader": "not-evidenced", "means": "only in a lab"}],
    "definition": {"objective": "o", "question": "q", "evidenceRule": "e",
                   "missingRules": [{"when": "w", "code": "lab-only"}], "exclusions": ["x"]},
    "provenance": {"origin": "agent-proposed", "rationale": "shelves hold things"},
    "acceptability": FLOOR,
    "tombstoned": True, "supersededBy": ["span"],
}
CITED = [{"id": "e1", "target": "doc:spec", "sourceType": "primary",
          "selectors": [{"type": "TextQuoteSelector", "exact": "as stated"}]}]
AUTHOR = {"id": "ana", "displayName": "Ana", "kind": "human"}


@pytest.fixture()
def verbs():
    return bind(build_runtime(blobs={}, now=fixed_clock("2026-08-22T12:00:00Z"), new_id=sequential_ids("a")))


def _open(verbs, *criteria) -> None:
    verbs["analysis_open"](analysis_id="a1", question="which shelf?", allow_skip_confirmation=True)
    verbs["frame_set"](analysis_id="a1", ambiguities=[])
    verbs["alternatives_set"](analysis_id="a1", alternatives=[
        {"id": "oak", "label": "Oak"}, {"id": "pine", "label": "Pine"}])
    verbs["criteria_set"](analysis_id="a1", criteria=list(criteria))


def _criteria(verbs) -> dict:
    return verbs["analysis_get"](analysis_id="a1", view="criteria")


def test_every_field_of_the_frozen_criterion_comes_back(verbs) -> None:
    assert {*FULL, *AIMED} == set(CRITERION["properties"]), "a new field of the frozen shape goes in FULL"
    _open(verbs, FULL, AIMED, {"id": "span", "label": "Span", "anchors": ANCHORS})
    got = _criteria(verbs)
    assert got["criteria"][:2] == [FULL, AIMED]
    assert got["omitted"] == []


def test_adding_a_criterion_keeps_the_floors_and_the_scores(verbs) -> None:
    """The steps of the ``add-criterion`` prompt: read the criteria, send them back with one more."""
    _open(verbs, {"id": "load", "label": "Load", "anchors": ANCHORS, "acceptability": FLOOR})
    verbs["measures_write"](analysis_id="a1", contributor_id="ana", author=AUTHOR, cells=[
        {"alternativeId": "pine", "criterionId": "load", "value": 2, "justification": "j", "evidence": CITED}])
    before = _criteria(verbs)
    flags = verbs["report_weaknesses"](analysis_id="a1")["vetoFlags"]
    assert ("pine", "load") in [(f["alternativeId"], f["criterionId"]) for f in flags]

    added = verbs["criteria_set"](analysis_id="a1", criteria=[
        *before["criteria"], {"id": "span", "label": "Span", "anchors": ANCHORS}])

    assert added["revised"] == []
    after = _criteria(verbs)
    assert after["criteria"][0] == before["criteria"][0]
    assert after["criteria"][0]["acceptability"] == FLOOR
    assert after["counts"]["superseded"] == 0
    assert verbs["report_weaknesses"](analysis_id="a1")["vetoFlags"] == flags


def test_a_criterion_without_a_floor_reads_back_without_one(verbs) -> None:
    _open(verbs, {"id": "span", "label": "Span", "anchors": ANCHORS})
    assert "acceptability" not in _criteria(verbs)["criteria"][0]
