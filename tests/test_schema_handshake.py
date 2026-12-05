"""The version handshake (#127): EMITS is a vendored, pinned set; emission is lowest-first; drift only warns."""

from __future__ import annotations

import pytest

from rubricator.schema.drift import drift
from rubricator.schema.pins import PINS
from rubricator.schema.source import EMITS, SUPPORTED_SCHEMA_VERSIONS, emit_version, published_schema_text


def test_emits_is_a_set_and_every_member_is_vendored_pinned_and_servable():
    assert isinstance(EMITS, frozenset) and EMITS
    assert SUPPORTED_SCHEMA_VERSIONS == tuple(sorted(EMITS))
    for version in EMITS:
        assert f"comparanda.v{version}.json" in PINS
        assert published_schema_text(version)


def test_a_version_outside_emits_is_refused_even_if_a_file_were_present():
    with pytest.raises(ValueError, match="supports"):
        published_schema_text(max(EMITS) + 1)


def test_emission_picks_the_lowest_version_that_expresses_the_document():
    assert emit_version({"id": "x", "subject": {"question": "q"}}) == min(EMITS)


def test_a_document_no_version_expresses_is_refused_naming_each_attempt():
    with pytest.raises(ValueError, match="no emittable schema version"):
        emit_version({"id": "x", "subject": {"question": "q"}, "bogus": 1})


def test_drift_reports_a_newer_published_version_and_a_changed_file_and_is_silent_when_equal():
    pin = PINS["comparanda.v1.json"].sha256
    assert drift({v: PINS[f"comparanda.v{v}.json"].sha256 for v in EMITS}) == []
    assert any("not vendored" in line for line in drift({1: pin, 4: "a" * 64}))
    assert any("different file" in line for line in drift({1: "b" * 64}))


def _merged(**assertion_extra):
    from rubricator.merge import merge_contributions, stamp_version

    frame = {"id": "a1", "schemaVersion": 1, "subject": {"question": "which?"},
             "alternatives": [], "criteria": [], "authors": [], "cells": []}
    ana = {"authors": [{"id": "ana", "displayName": "Ana", "kind": "human"}],
           "cells": [{"alternativeId": "a", "criterionId": "c", "measure": "score",
                      "assertions": [{"id": "s1", "authorId": "ana", "value": 4, "at": "2026-12-05T00:00:00Z", **assertion_extra}]}]}
    return stamp_version(merge_contributions(frame, [("ana", ana)]))


def test_a_merged_document_is_stamped_with_the_lowest_version_that_expresses_it():
    """#308: nothing added since v1 stays v1; a later field says which version it needs."""
    assert _merged()["schemaVersion"] == 1
    assert _merged(confidence="high")["schemaVersion"] == 2
    assert _merged(dependsOn=["other"])["schemaVersion"] == 3


def test_a_document_no_version_expresses_keeps_its_frame_declaration():
    assert _merged(bogus=1)["schemaVersion"] == 1


def test_a_boolean_or_float_declaration_is_not_a_version_and_one_point_zero_is_one():
    from rubricator.merge import stamp_version
    from rubricator.schema.source import declared_version

    assert declared_version({"schemaVersion": 1.0}) == 1 and declared_version({"schemaVersion": 1.5}) is None
    assert declared_version({"schemaVersion": True}) is None and declared_version({"schemaVersion": "1"}) is None
    doc = {"id": "x", "subject": {"question": "q"}, "bogus": 1, "schemaVersion": True}
    assert stamp_version(doc)["schemaVersion"] == max(EMITS)  # no usable declaration to keep


def test_the_vendored_source_is_shared_and_judges_a_whole_document_by_its_declared_version():
    from rubricator.schema.source import SchemaSource

    assert SchemaSource.vendored() is SchemaSource.vendored()
    doc = _merged(dependsOn=["other"])
    assert SchemaSource.vendored().validate(doc).ok
    older = {**doc, "schemaVersion": 1}
    assert not SchemaSource.vendored().validate(older).ok  # a v1 declaration does not excuse a v3 field
    assert SchemaSource.vendored().validate({**_merged(), "schemaVersion": 1.0}).ok


def test_the_store_stamps_only_what_it_hands_out(tmp_path):
    from rubricator.compose import build_runtime
    from rubricator.surface import bind

    runtime = build_runtime(blobs={})
    bind(runtime)["analysis_open"](analysis_id="a1", question="which?")
    assert runtime.store.frame("a1")["schemaVersion"] == 1
    assert runtime.store.read("a1")["schemaVersion"] == 1
    assert runtime.store.read_skipping("a1")[0]["schemaVersion"] == 1


def test_an_import_is_judged_by_the_version_it_declares():
    """A v1 document carrying a v3 field is refused, not excused by the newer contract."""
    from rubricator.compose import build_runtime
    from rubricator.tools.importing import analysis_import

    ok = {**_merged(dependsOn=["other"])}
    analysis_import(build_runtime(blobs={}).store, document=ok)  # declares 3, carries dependsOn
    bad = {**ok, "schemaVersion": 1}
    with pytest.raises(ValueError, match="dependsOn"):
        analysis_import(build_runtime(blobs={}).store, document=bad)


def test_the_vocabularies_are_the_same_in_every_vendored_version():
    """VOCABULARY_VERSION can stay 1 because v2 and v3 change no code or flag, only the version number."""
    import json

    from rubricator.schema.pins import read_pinned

    docs = {v: json.loads(read_pinned(f"vocabularies.v{v}.json")) for v in EMITS}
    assert len({json.dumps({k: x for k, x in d.items() if k != "schemaVersion"}, sort_keys=True) for d in docs.values()}) == 1
