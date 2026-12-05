"""``measures_write`` takes ``dependsOn`` per cell, with the contract's referential checks (#170, ADR-0026)."""

from __future__ import annotations

import pytest

from rubricator.compose import build_runtime
from rubricator.surface import FROZEN_TOOLS, bind
from script_loader import script

S = script("run_analysis_scenarios")


@pytest.fixture
def ready():
    verbs = bind(build_runtime(blobs={}, now=lambda: S.AT))
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": i, "label": label} for i, label in S.TUMBLERS])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    return verbs


def _write(verbs, **cell):
    base = {"alternativeId": "oriel", "criterionId": "capacity", "measure": "score", "value": 3,
            "justification": "the brochure states it", "evidence": [S.SPAN]}
    return verbs["measures_write"](analysis_id=S.ID, contributor_id="bot", author=S.BOT, at=S.AT,
                                   cells=[{**base, **cell}])


def test_the_cell_row_has_dependsOn_between_evidence_and_value():
    cell = next(t for t in FROZEN_TOOLS if t.name == "measures_write").input_schema["properties"]["cells"]["items"]
    order = list(cell["properties"])
    assert order.index("evidence") < order.index("dependsOn") < order.index("value")


def test_a_dependsOn_is_stored_on_the_assertion_and_stamps_the_document_version_three():
    runtime = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": i, "label": label} for i, label in S.TUMBLERS])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs, dependsOn=["durability"])
    _write(verbs, alternativeId="fenwick", dependsOn=[])
    _write(verbs, alternativeId="brackwater")
    doc = runtime.store.read(S.ID)
    by = {c["alternativeId"]: c["assertions"][0] for c in doc["cells"]}
    assert by["oriel"]["dependsOn"] == ["durability"]
    assert by["fenwick"]["dependsOn"] == []  # asked, none
    assert "dependsOn" not in by["brackwater"]  # not asked
    assert doc["schemaVersion"] == 3 and runtime.schema.validate(doc).ok


def test_a_document_that_never_uses_it_stays_at_version_one():
    runtime = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": "oriel", "label": "Oriel"}])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs)
    assert runtime.store.read(S.ID)["schemaVersion"] == 1


@pytest.mark.parametrize("depends,message", [
    (["capacity"], "own criterion"),
    (["nonsense"], "does not have: nonsense"),
    (["durability", "durability"], "more than once"),
])
def test_a_dependsOn_that_breaks_the_contract_is_refused_with_nothing_written(ready, depends, message):
    with pytest.raises(ValueError, match=message):
        _write(ready, dependsOn=depends)
    assert ready["analysis_get"](analysis_id=S.ID, view="summary")["counts"]["byKind"].get("scored", 0) == 0


def test_a_dependsOn_that_is_not_a_list_of_strings_is_refused_by_the_row(ready):
    with pytest.raises(Exception):
        _write(ready, dependsOn="durability")
