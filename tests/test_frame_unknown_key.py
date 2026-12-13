"""A frame stored with an unknown top-level key still takes writes (#365).

The ``additionalProperties`` problem at the top is raised on the whole document, so identifying it
by that instance made it differ from the stored one after any change and locked every write.
"""
from __future__ import annotations

import json

import pytest

from rubricator.clock import fixed_clock
from rubricator.compose import build_runtime
from rubricator.schema.source import SchemaSource
from rubricator.surface import bind


@pytest.fixture()
def runtime():
    rt = build_runtime(blobs={}, now=fixed_clock("2026-08-22T12:00:00Z"))
    bind(rt)["analysis_open"](analysis_id="a1", question="which kettle?", allow_skip_confirmation=True)
    return rt


def _edit(rt, **extra) -> None:
    key = rt.store.frame_key("a1")
    frame = json.loads(rt.store.blobs[key])
    frame.update(extra)
    rt.store.blobs[key] = json.dumps(frame).encode()


@pytest.mark.parametrize("key", ["zzz", "1", "0"])
def test_a_stored_unknown_top_level_key_does_not_lock_writes(runtime, key) -> None:
    _edit(runtime, **{key: "x"})
    bind(runtime)["alternatives_set"](analysis_id="a1", alternatives=[{"id": "k1", "label": "K"}])
    assert json.loads(runtime.store.blobs[runtime.store.frame_key("a1")])[key] == "x"


def test_a_write_cannot_add_a_second_unknown_key(runtime) -> None:
    _edit(runtime, zzz=1)
    key = runtime.store.frame_key("a1")
    frame = json.loads(runtime.store.blobs[key])
    frame["yyy"] = 2
    from rubricator.tools.analysis import _put_frame

    with pytest.raises(ValueError, match="yyy"):
        _put_frame(runtime.store, "a1", frame)


def test_identity_of_an_unknown_key_ignores_the_rest_of_the_document() -> None:
    src = SchemaSource.vendored()
    one = src.identified_refusals({"schemaVersion": 4, "zzz": 1, "id": "a"})
    two = src.identified_refusals({"schemaVersion": 4, "zzz": 1, "id": "b"})
    assert sorted(i for _, i in one) == sorted(i for _, i in two) != []


def _frame(rt) -> dict:
    return json.loads(rt.store.blobs[rt.store.frame_key("a1")])


def test_a_write_may_repair_one_of_two_stored_unknown_keys(runtime) -> None:
    from rubricator.tools.analysis import _put_frame

    _edit(runtime, zzz=1, yyy=2)
    frame = _frame(runtime)
    del frame["yyy"]
    _put_frame(runtime.store, "a1", frame)
    assert "yyy" not in _frame(runtime) and _frame(runtime)["zzz"] == 1


def test_changing_the_value_of_a_stored_unknown_key_is_a_new_problem(runtime) -> None:
    from rubricator.tools.analysis import _put_frame

    _edit(runtime, zzz=1)
    frame = _frame(runtime)
    frame["zzz"] = {"deep": True}
    with pytest.raises(ValueError, match="zzz"):
        _put_frame(runtime.store, "a1", frame)


def test_a_frame_stored_without_a_required_key_still_takes_writes_but_not_a_second_loss(runtime) -> None:
    from rubricator.tools.analysis import _put_frame

    key = runtime.store.frame_key("a1")
    frame = _frame(runtime)
    frame.pop("subject", None)
    runtime.store.blobs[key] = json.dumps(frame).encode()
    bind(runtime)["alternatives_set"](analysis_id="a1", alternatives=[{"id": "k1", "label": "K"}])
    frame = _frame(runtime)
    del frame["id"]
    with pytest.raises(ValueError, match="'id' is a required property"):
        _put_frame(runtime.store, "a1", frame)


def test_a_huge_int_is_refused_with_a_message_by_every_entry_point(runtime) -> None:
    """#371: not a raw ValueError from the validator, whichever way the document is checked."""
    huge = 10**5000
    source = SchemaSource.vendored()
    lines = source.refusals({"schemaVersion": 4, "zzz": huge})
    assert any("zzz" in line for line in lines)
    assert source.identified_refusals({"schemaVersion": 4, "zzz": huge})
    assert source.unknown_keys({"schemaVersion": 4, "zzz": huge}) == [((), "zzz")]
    with pytest.raises(ValueError, match="refused") as refused:
        bind(runtime)["alternatives_set"](analysis_id="a1", alternatives=[{"id": "k", "label": huge}])
    assert "4300" not in str(refused.value) and "digits>" in str(refused.value)
