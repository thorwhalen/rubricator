"""``measures_write`` persists a cell's ``confidence`` on the assertion, and it survives a round trip (#126, ADR-0026).

``confidence`` is evidence quality (ADR-0006), comparanda schema v2's ``Assertion.confidence``: ``high``,
``medium`` or ``low``. A blank takes none, because its uncertainty is its missingness code.
"""

from __future__ import annotations

import pytest

from rubricator.compose import build_runtime
from rubricator.surface import FROZEN_TOOLS, bind
from script_loader import script

S = script("run_analysis_scenarios")


def _runtime():
    runtime = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": i, "label": label} for i, label in S.TUMBLERS])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    return runtime, verbs


def _write(verbs, **cell):
    base = {"alternativeId": "oriel", "criterionId": "capacity", "measure": "score", "value": 3,
            "justification": "the brochure states it", "evidence": [S.SPAN]}
    return verbs["measures_write"](analysis_id=S.ID, contributor_id="bot", author=S.BOT, at=S.AT,
                                   cells=[{**base, **cell}])


def test_the_cell_row_has_confidence_between_dependsOn_and_value() -> None:
    cell = next(t for t in FROZEN_TOOLS if t.name == "measures_write").input_schema["properties"]["cells"]["items"]
    order = list(cell["properties"])
    assert order.index("dependsOn") < order.index("confidence") < order.index("value")
    assert cell["properties"]["confidence"]["enum"] == ["high", "medium", "low"]


@pytest.mark.parametrize("level", ["high", "medium", "low"])
def test_a_confidence_is_stored_on_the_assertion_and_stamps_version_two(level) -> None:
    runtime, verbs = _runtime()
    _write(verbs, confidence=level)
    _write(verbs, alternativeId="fenwick")
    doc = runtime.store.read(S.ID)
    by = {c["alternativeId"]: c["assertions"][0] for c in doc["cells"]}
    assert by["oriel"]["confidence"] == level
    assert "confidence" not in by["fenwick"]
    assert doc["schemaVersion"] == 2 and runtime.schema.validate(doc).ok


def test_confidence_and_dependsOn_together_stamp_version_three() -> None:
    runtime, verbs = _runtime()
    _write(verbs, confidence="low", dependsOn=["durability"])
    doc = runtime.store.read(S.ID)
    assert doc["cells"][0]["assertions"][0]["confidence"] == "low" and doc["schemaVersion"] == 3


def test_a_confidence_survives_an_export_and_an_import() -> None:
    from rubricator.tools.importing import analysis_import

    runtime, verbs = _runtime()
    _write(verbs, confidence="medium")
    doc = runtime.store.read(S.ID)
    other = build_runtime(blobs={}, now=lambda: S.AT)
    analysis_import(other.store, document=doc, analysis_id="copy")
    assert other.store.read("copy")["cells"][0]["assertions"][0]["confidence"] == "medium"


BLANK = {"value": None, "evidence": [], "missing": {"code": "not-evidenced", "note": "nothing found"}}


@pytest.mark.parametrize("cell,message", [
    ({"confidence": "certain"}, "is not one of"),
    ({"confidence": 0.9}, "is not of type"),
    ({"confidence": "high", **BLANK}, "takes no confidence"),
])
def test_a_confidence_that_breaks_the_contract_is_refused_with_nothing_written(cell, message) -> None:
    runtime, verbs = _runtime()
    cell = {k: v for k, v in cell.items() if v is not None}
    base = {"alternativeId": "oriel", "criterionId": "capacity", "measure": "score", "value": 3,
            "justification": "the brochure states it", "evidence": [S.SPAN]}
    if "missing" in cell:
        base.pop("value")
    with pytest.raises(ValueError, match=message):
        verbs["measures_write"](analysis_id=S.ID, contributor_id="bot", author=S.BOT, at=S.AT, cells=[{**base, **cell}])
    assert runtime.store.read(S.ID).get("cells", []) == []


def test_a_re_score_keeps_the_old_grade_on_the_superseded_claim() -> None:
    runtime, verbs = _runtime()
    first = _write(verbs, confidence="high")
    old = runtime.store.read(S.ID)["cells"][0]["assertions"][0]["id"].split(":", 1)[1]
    _write(verbs, confidence="low", supersedes=old)
    assertions = {a["id"]: a for a in runtime.store.read(S.ID)["cells"][0]["assertions"]}
    assert sorted(a["confidence"] for a in assertions.values()) == ["high", "low"]
    assert first["written"] == 1


def test_two_contributors_grades_both_survive_the_merge() -> None:
    runtime, verbs = _runtime()
    _write(verbs, confidence="high")
    other = {**S.BOT, "id": "other", "displayName": "Other"}
    verbs["measures_write"](analysis_id=S.ID, contributor_id="other", author=other, at=S.AT, cells=[{
        "alternativeId": "oriel", "criterionId": "capacity", "measure": "score", "value": 2,
        "justification": "the datasheet disagrees", "evidence": [S.SPAN], "confidence": "low",
        "independence": "resampled"}])
    assert sorted(a["confidence"] for a in runtime.store.read(S.ID)["cells"][0]["assertions"]) == ["high", "low"]


def test_an_import_applies_the_blank_rule_to_a_document_made_elsewhere() -> None:
    from rubricator.tools.importing import analysis_import

    runtime, verbs = _runtime()
    _write(verbs, confidence="medium")
    doc = runtime.store.read(S.ID)
    assertion = doc["cells"][0]["assertions"][0]
    assertion["missing"] = {"code": "not-evidenced", "note": "n"}
    del assertion["value"]
    with pytest.raises(ValueError, match="takes no confidence"):
        analysis_import(build_runtime(blobs={}, now=lambda: S.AT).store, document=doc, analysis_id="copy")
