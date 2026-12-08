"""Schema version 4 content: the agent-produced marker on a rendition (#200), page and fragment selectors (#173)."""

import pytest

from rubricator.clock import fixed_clock
from rubricator.compose import build_runtime
from rubricator.locators import MEDIA_FRAGMENTS, RFC_5147, RFC_8118, profile_problems
from rubricator.schema.source import vendored_schema
from rubricator.surface import bind
from rubricator.tools.corpus import agent_produced_names
from rubricator.tools.importing import analysis_import


def _runtime():
    runtime = build_runtime(blobs={}, now=fixed_clock("2026-12-08T12:00:00Z"))
    verbs = bind(runtime)
    verbs["analysis_open"](analysis_id="a1", question="q", allow_skip_confirmation=True)
    return runtime, verbs


def _add(verbs, text, **source):
    return verbs["corpus_add"](analysis_id="a1", sources=[{"text": text, "agentProduced": False, **source}])["documents"][0]["documentId"]


def test_a_marked_document_reads_with_the_marker_at_version_4_and_imports_marked():
    runtime, verbs = _runtime()
    plain = _add(verbs, "A fetched page.")
    assert runtime.store.read("a1")["schemaVersion"] == 1
    marked = _add(verbs, "A summary the agent wrote.", agentProduced=True)
    document = runtime.store.read("a1")
    renditions = {r["id"]: r for r in document["renditions"]}
    assert "agentProduced" not in renditions[plain]
    assert renditions[marked]["agentProduced"]["reasons"]
    assert document["schemaVersion"] == 4 and vendored_schema(4).validate(document).ok
    assert runtime.store.read_skipping("a1")[0]["renditions"] == document["renditions"]

    analysis_import(runtime.store, document=document, analysis_id="a2")
    assert runtime.store.corpus_record_ids("a2", "agent-produced") == {marked}
    assert agent_produced_names(runtime.store, "a2")[marked] == marked
    assert runtime.store.read("a2")["renditions"] == document["renditions"]


def test_a_page_selector_is_written_and_stamps_version_4():
    runtime, verbs = _runtime()
    verbs["frame_set"](analysis_id="a1", ambiguities=[])
    verbs["alternatives_set"](analysis_id="a1", alternatives=[{"id": "x", "label": "X"}])
    verbs["criteria_set"](analysis_id="a1", criteria=[{"id": "c", "label": "C", "anchors": [
        {"level": "1", "text": "a"}, {"level": "3", "text": "b"}, {"level": "5", "text": "c"}]}])
    written = verbs["measures_write"](
        analysis_id="a1", contributor_id="ana", author={"id": "ana", "displayName": "A", "kind": "human"},
        cells=[{"alternativeId": "x", "criterionId": "c", "justification": "j", "value": 5, "evidence": [
            {"id": "e1", "target": "r", "sourceType": "primary",
             "selectors": [{"type": "PageSelector", "index": 3, "label": "iv"}]}]}])
    assert written["written"] == 1
    assert runtime.store.read("a1")["schemaVersion"] == 4


def test_an_import_reports_a_primary_citation_of_a_marked_document_and_files_the_marker():
    runtime, verbs = _runtime()
    marked = _add(verbs, "A summary the agent wrote.", agentProduced=True)
    document = runtime.store.read("a1")
    document["alternatives"] = [{"id": "x", "label": "X"}]
    document["criteria"] = [{"id": "c", "label": "C"}]
    document["authors"] = [{"id": "ana", "displayName": "A", "kind": "human"}]
    document["cells"] = [{"alternativeId": "x", "criterionId": "c", "measure": "score", "assertions": [
        {"id": "s1", "authorId": "ana", "value": 5, "at": "2026-12-08T00:00:00Z", "justification": "j",
         "evidence": [{"id": "e1", "target": marked, "sourceType": "primary",
                       "selectors": [{"type": "TextQuoteSelector", "exact": "summary"}]}]}]}]
    out = analysis_import(runtime.store, document=document, analysis_id="a2")
    assert "WARNING" in out["summary"] and marked in out["summary"]
    assert runtime.store.corpus_records("a2")[marked]["agent-produced"]["reasons"]


@pytest.mark.parametrize("value, standard", [
    ("char=1,4", RFC_5147), ("char=9,4", f" {RFC_5147.upper()} "),
    ("page=0&pagelabel=i", RFC_8118), ("t=9,4", MEDIA_FRAGMENTS), (":~:text=hi", "urn:x"),
])
def test_a_fragment_meets_the_rules_of_what_it_spells(value, standard):
    selector = {"type": "FragmentSelector", "value": value, "conformsTo": standard}
    assert profile_problems([{"id": "e1", "selectors": [selector]}])


def test_a_marker_on_a_rendition_file_or_a_damaged_one_still_marks():
    runtime, verbs = _runtime()
    plain = _add(verbs, "A fetched page.")
    rendition = runtime.store.renditions("a1")[0]
    for held in ({"reasons": ["x"]}, True, {"reasons": 5}):
        runtime.store.put_rendition("a1", {**rendition, "agentProduced": held})
        assert runtime.store.corpus_record_ids("a1", "agent-produced") == {plain}
