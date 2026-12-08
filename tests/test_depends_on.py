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


@pytest.mark.parametrize("bad", ["durability", {}, None, [1], [{}]])
def test_a_dependsOn_that_is_not_a_list_of_strings_is_refused_by_the_row(ready, bad):
    with pytest.raises(Exception, match="array|string|type"):
        _write(ready, dependsOn=bad)


def test_a_bad_cell_in_a_batch_writes_nothing_even_for_the_good_ones(ready):
    good = {"alternativeId": "oriel", "criterionId": "capacity", "measure": "score", "value": 3,
            "justification": "stated", "evidence": [S.SPAN], "dependsOn": ["durability"]}
    with pytest.raises(ValueError, match="own criterion"):
        ready["measures_write"](analysis_id=S.ID, contributor_id="bot", author=S.BOT, at=S.AT,
                                cells=[good, {**good, "alternativeId": "fenwick", "dependsOn": ["capacity"]}])
    assert ready["analysis_get"](analysis_id=S.ID, view="summary")["counts"]["byKind"].get("scored", 0) == 0


def test_a_blank_takes_no_dependsOn(ready):
    with pytest.raises(ValueError, match="blank asks no preference question"):
        ready["measures_write"](analysis_id=S.ID, contributor_id="bot", author=S.BOT, at=S.AT, cells=[{
            "alternativeId": "oriel", "criterionId": "capacity", "measure": "score",
            "missing": {"code": "not-evidenced", "note": "silent"}, "dependsOn": ["durability"]}])


def test_a_tombstoned_criterion_may_be_named_but_a_named_criterion_cannot_be_dropped(ready):
    _write(ready, dependsOn=["ease-of-turning"])
    keep = [S._criterion(c) for c in S.CRITERIA if c != "ease-of-turning"]
    with pytest.raises(ValueError, match="ease-of-turning"):
        ready["criteria_set"](analysis_id=S.ID, criteria=keep)  # only a dependsOn names it, and it is still referenced
    ready["criteria_set"](analysis_id=S.ID, criteria=[
        *keep, {**S._criterion("ease-of-turning"), "tombstoned": True}])
    _write(ready, alternativeId="fenwick", dependsOn=["ease-of-turning"])  # a tombstoned criterion is still one


def test_an_empty_list_alone_stamps_the_document_version_three():
    runtime = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": "oriel", "label": "Oriel"}])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs, dependsOn=[])
    assert runtime.store.read(S.ID)["schemaVersion"] == 3


def test_an_import_applies_the_same_rule():
    from rubricator.tools.importing import analysis_import

    source = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(source)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": "oriel", "label": "Oriel"}])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs, dependsOn=["durability"])
    exported = source.store.read(S.ID)
    analysis_import(build_runtime(blobs={}).store, document=exported, analysis_id="ok")
    for bad in (["capacity"], ["ghost"]):
        exported["cells"][0]["assertions"][0]["dependsOn"] = bad
        with pytest.raises(ValueError, match="dependsOn"):
            analysis_import(build_runtime(blobs={}).store, document=exported, analysis_id="bad")


def test_an_import_says_which_refusals_are_rubricators_own():
    """A blank carrying dependsOn is refused at import, but as rubricator's rule:
    comparanda's own validateAnalysis accepts it."""
    from rubricator.tools.importing import analysis_import

    source = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(source)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": "oriel", "label": "Oriel"}])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs, dependsOn=["durability"])
    exported = source.store.read(S.ID)
    assertion = exported["cells"][0]["assertions"][0]
    assertion.pop("value", None)
    assertion["missing"] = {"code": "not-evidenced", "note": "n"}
    assertion["dependsOn"] = []
    with pytest.raises(ValueError) as refused:
        analysis_import(build_runtime(blobs={}).store, document=exported, analysis_id="blank")
    message = str(refused.value)
    assert "rubricator's rules" in message and "comparanda accepts" not in message


def test_an_empty_unknown_id_is_shown():
    from rubricator.tools.analysis import _depends_on_problems

    out = _depends_on_problems({"criterionId": "a", "dependsOn": [""]}, {"a": {}}, "cell x/a")
    assert out == ['cell x/a: dependsOn names criteria this analysis does not have: ""']


@pytest.mark.parametrize("stored", [
    "ease-of-turning", {"ease-of-turning": True}, [{"id": "ease-of-turning"}], [["ease-of-turning"]]])
def test_a_hand_edited_dependsOn_still_guards_the_criterion_it_may_name(stored):
    runtime = build_runtime(blobs={}, now=lambda: S.AT)
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id=S.ID, question="which?", allow_skip_confirmation=True, at=S.AT)
    verbs["alternatives_set"](analysis_id=S.ID, alternatives=[{"id": i, "label": label} for i, label in S.TUMBLERS])
    verbs["criteria_set"](analysis_id=S.ID, criteria=[S._criterion(c) for c in S.CRITERIA])
    _write(verbs, dependsOn=["ease-of-turning"])
    store = runtime.store
    file = store.contribution_key(S.ID, "bot")
    doc = store._read(file)
    doc["cells"][0]["assertions"][0]["dependsOn"] = stored
    store._write(file, doc)
    keep = [S._criterion(c) for c in S.CRITERIA if c != "ease-of-turning"]
    with pytest.raises(ValueError):
        verbs["criteria_set"](analysis_id=S.ID, criteria=keep)
