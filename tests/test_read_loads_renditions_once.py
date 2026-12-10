"""A read loads each rendition file once, markers included (#342)."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from rubricator.clock import fixed_clock
from rubricator.store import AnalysisStore


class _Counting(dict):
    def __init__(self) -> None:
        super().__init__()
        self.reads: Counter = Counter()

    def __getitem__(self, key):
        self.reads[key] += 1
        return super().__getitem__(key)


@pytest.mark.parametrize("verb", ["read", "read_skipping"])
def test_a_marked_analysis_reads_each_rendition_and_marker_once(verb) -> None:
    blobs = _Counting()
    store = AnalysisStore(blobs, now=fixed_clock("2026-01-01T00:00:00Z"))
    store.put_frame("a1", {"id": "a1", "subject": {"question": "which?"}})
    for i in range(3):
        rendition = {"id": f"r{i}", "originalLocator": f"doc-{i}", "originalSha256": "0" * 64,
                     "normaliserId": "n-1", "content": "t"}
        if i == 0:
            rendition["agentProduced"] = {"reasons": ["declared"]}
        blobs[f"analyses/a1/renditions/r{i}.json"] = json.dumps(rendition).encode()
    store.put_corpus_record("a1", "r1", store.AGENT_PRODUCED, {"renditionId": "r1", "reasons": ["filed"]})
    store.put_corpus_record("a1", "r1", "other", {"renditionId": "r1"})
    blobs.reads.clear()
    out = getattr(store, verb)("a1")
    document = out[0] if verb == "read_skipping" else out
    marks = {r["id"]: r.get("agentProduced") for r in document["renditions"]}
    assert marks == {"r0": {"reasons": ["declared"]}, "r1": {"reasons": ["filed"]}, "r2": None}
    renditions = {k: n for k, n in blobs.reads.items() if "/renditions/" in k}
    assert renditions == {f"analyses/a1/renditions/r{i}.json": 1 for i in range(3)}
    assert {k for k in blobs.reads if "/corpus/" in k} == {"analyses/a1/corpus/r1/agent-produced.json"}


@pytest.mark.parametrize("damage", [{"content": float("nan")}, {"unknown": 1}, {}])
def test_a_left_out_rendition_still_marks_the_frame_s_in_both_reads(damage) -> None:
    store = AnalysisStore({}, now=fixed_clock("2026-01-01T00:00:00Z"))
    rendition = {"id": "r1", "originalLocator": "d", "originalSha256": "0" * 64, "normaliserId": "n-1"}
    store.put_frame("a1", {"id": "a1", "subject": {"question": "which?"}, "renditions": [rendition]})
    shadowed = {**rendition, "agentProduced": {"reasons": ["file"]}, **damage}
    store.blobs["analyses/a1/renditions/r1.json"] = json.dumps(shadowed).encode()
    expected = [{"reasons": ["file"]}]
    for document in (store.read("a1"), store.read_skipping("a1")[0]):
        assert [r.get("agentProduced") for r in document["renditions"]] == expected
