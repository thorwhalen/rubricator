"""Schema version 4 content: the agent-produced marker on a rendition (#200), page and fragment selectors (#173)."""

from rubricator.clock import fixed_clock
from rubricator.compose import build_runtime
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
