"""``criteria_reject`` records rejected criteria with ADR-0016's closed reason (#259, ADR-0026).

Schema v2's ``reasonCode`` carries the ADR codes (``merged`` for ``merged-into``), so
each entry is stored with its code and the reason as given (#311); the frame is stamped
for v2. Entries stored before v2 (``other`` plus a code prefix on ``reason``) are migrated.
"""

from __future__ import annotations

import pytest

from rubricator.compose import build_runtime
from rubricator.ladder import REJECT_REASON_CODES, REJECT_REASONS, reject_code_of, rejection_record
from rubricator.tools.analysis import alternatives_set, analysis_open, criteria_reject, criteria_set, frame_set
from rubricator.tools.views import analysis_get

ANCHORS = {"1": "none", "3": "some", "5": "all"}
AT = "2026-10-30T12:00:00Z"


@pytest.fixture()
def store():
    s = build_runtime(blobs={}).store
    analysis_open(s, analysis_id="a", question="which?", allow_skip_confirmation=True, at="2026-08-22T12:00:00Z")
    frame_set(s, analysis_id="a", ambiguities=[])
    alternatives_set(s, analysis_id="a", alternatives=[{"id": "x", "label": "X"}])
    criteria_set(s, analysis_id="a", criteria=[
        {"id": "speed", "label": "Speed", "anchors": ANCHORS, "provenance": {"origin": "user-stated"}}])
    return s


def test_every_adr_code_has_a_stored_spelling() -> None:
    assert set(REJECT_REASON_CODES) == set(REJECT_REASONS)
    assert {r["reasonCode"] for r in (rejection_record("l", c, "why", merged_into="m") for c in REJECT_REASONS)} == {"merged", "means-objective", "not-controllable", "no-discrimination-expected", "user-rejected"}


def test_a_reject_is_stored_with_its_v2_code_and_survives_criteria_set(store) -> None:
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[
        {"label": "Brand", "code": "means-objective", "reason": "it serves reliability"},
        {"label": "Pace", "code": "merged-into", "reason": "the same as speed", "mergedIntoId": "speed", "proposedBy": "agent"},
    ])
    assert (out["written"], out["total"]) == (2, 2)
    assert out["byCode"] == [{"code": "means-objective", "count": 1}, {"code": "merged-into", "count": 1}]
    assert store.frame("a")["rejectedCriteria"] == [
        {"label": "Brand", "reason": "it serves reliability", "reasonCode": "means-objective", "at": AT},
        {"label": "Pace", "reason": "the same as speed", "reasonCode": "merged", "mergedIntoId": "speed",
         "proposedBy": "agent", "at": AT},
    ]
    assert store.frame("a")["schemaVersion"] == 2
    criteria_set(store, analysis_id="a", criteria=[{"id": "speed", "label": "Speed", "anchors": ANCHORS}])
    assert len(store.frame("a")["rejectedCriteria"]) == 2


def test_a_merge_alone_needs_no_v2(store) -> None:
    criteria_reject(store, analysis_id="a", at=AT, rejected=[
        {"label": "Pace", "code": "merged-into", "reason": "same", "mergedIntoId": "speed"}])
    assert store.frame("a")["schemaVersion"] == 1


def test_pre_v2_entries_are_migrated_and_still_counted(store) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = [
        {"label": "Brand", "reason": "means-objective: it serves reliability", "reasonCode": "other"},
        {"label": "Pace", "reason": "merged-into: same", "reasonCode": "merged", "mergedIntoId": "speed"},
        {"label": "Odd", "reason": "just a note", "reasonCode": "other"},
    ]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[
        {"label": "Brand", "code": "means-objective", "reason": "it serves reliability"}])
    assert out["written"] == 0  # the migrated entry is the same record
    assert store.frame("a")["rejectedCriteria"] == [
        {"label": "Brand", "reason": "it serves reliability", "reasonCode": "means-objective"},
        {"label": "Pace", "reason": "same", "reasonCode": "merged", "mergedIntoId": "speed"},
        {"label": "Odd", "reason": "just a note", "reasonCode": "other"},
    ]
    assert out["byCode"] == [
        {"code": "means-objective", "count": 1}, {"code": "merged-into", "count": 1}, {"code": "unspecified", "count": 1}]


def test_the_same_reject_is_not_recorded_twice_and_later_ones_add(store) -> None:
    one = {"label": "Brand", "code": "means-objective", "reason": "it serves reliability"}
    criteria_reject(store, analysis_id="a", at=AT, rejected=[one])
    again = criteria_reject(store, analysis_id="a", at=AT, rejected=[one, {"label": "Colour", "code": "user-rejected", "reason": "no one cares"}])
    assert (again["written"], again["total"]) == (1, 2)
    assert "already recorded" in again["summary"]


@pytest.mark.parametrize("entry, why", [
    ({"label": "B", "code": "bogus", "reason": "r"}, "unknown reason"),
    ({"label": " ", "code": "user-rejected", "reason": "r"}, "needs a label"),
    ({"label": "B", "code": "user-rejected", "reason": ""}, "needs a label"),
    ({"label": "B", "code": "merged-into", "reason": "r"}, "must be one of the criteria now declared"),
    ({"label": "B", "code": "merged-into", "reason": "r", "mergedIntoId": "ghost"}, "must be one of the criteria"),
    ({"label": "B", "code": "user-rejected", "reason": "r", "mergedIntoId": "speed"}, "only \"merged-into\""),
    ({"label": "speed", "code": "user-rejected", "reason": "r"}, "is a criterion of this analysis"),
    ({"label": "B", "code": "user-rejected", "reason": "r", "url": "u"}, "url"),
])
def test_a_bad_entry_is_refused_and_nothing_is_written(store, entry, why) -> None:
    with pytest.raises(ValueError, match=why):
        criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "Fine", "code": "user-rejected", "reason": "ok"}, entry])
    assert store.frame("a")["rejectedCriteria"] == []


def test_a_criterion_provenance_is_kept_and_read_back_as_criteria_set_takes_it(store) -> None:
    assert store.frame("a")["criteria"][0]["provenance"] == {"origin": "user-stated"}
    view = analysis_get(store, analysis_id="a", view="criteria")
    assert view["criteria"][0]["provenance"] == {"origin": "user-stated"}


def test_an_unknown_provenance_origin_is_refused(store) -> None:
    with pytest.raises(ValueError):
        criteria_set(store, analysis_id="a", criteria=[
            {"id": "speed", "label": "Speed", "anchors": ANCHORS, "provenance": {"origin": "a-guess"}}])


@pytest.mark.parametrize("declared", [3, 3.0])
def test_a_frame_declared_above_v2_keeps_its_version(store, declared) -> None:
    frame = store.frame("a")
    frame["schemaVersion"] = declared
    store.put_frame("a", frame)
    criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert store.frame("a")["schemaVersion"] == 3


def test_a_reason_that_starts_like_a_code_is_stored_and_deduplicated_as_given(store) -> None:
    one = {"label": "B", "code": "user-rejected", "reason": "user-rejected: nobody"}
    criteria_reject(store, analysis_id="a", at=AT, rejected=[one])
    again = criteria_reject(store, analysis_id="a", at=AT, rejected=[one])
    assert again["written"] == 0
    assert [e["reason"] for e in store.frame("a")["rejectedCriteria"]] == ["user-rejected: nobody"]


def test_an_old_and_a_new_copy_of_one_reject_are_one_entry(store) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = [
        {"label": "Brand", "reason": "means-objective: why", "reasonCode": "other"},
        {"label": "Brand", "reason": "why", "reasonCode": "means-objective"},
    ]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "Colour", "code": "user-rejected", "reason": "r"}])
    assert out["total"] == 2 and out["byCode"] == [{"code": "means-objective", "count": 1}, {"code": "user-rejected", "count": 1}]


def test_an_old_entry_is_migrated_and_the_frame_stamped_even_when_nothing_new_is_written(store) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = [{"label": "Brand", "reason": "means-objective: why", "reasonCode": "other"}]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "Brand", "code": "means-objective", "reason": "why"}])
    assert out["written"] == 0 and store.frame("a")["schemaVersion"] == 2


def test_a_v2_code_is_recorded_on_a_frame_holding_a_tolerated_problem(store) -> None:
    frame = store.frame("a")
    frame["alternatives"][0]["url"] = "http://x"  # a problem stored before its check, tolerated on write
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert out["written"] == 1 and store.frame("a")["schemaVersion"] >= 2


def test_stored_rejects_that_differ_in_any_field_are_all_kept(store) -> None:
    criteria_set(store, analysis_id="a", criteria=[
        {"id": "speed", "label": "Speed", "anchors": ANCHORS}, {"id": "tempo", "label": "Tempo", "anchors": ANCHORS}])
    frame = store.frame("a")
    frame["rejectedCriteria"] = [
        {"label": "Pace", "reason": "same", "reasonCode": "merged", "mergedIntoId": "speed", "proposedBy": "alice"},
        {"label": "Pace", "reason": "same", "reasonCode": "merged", "mergedIntoId": "tempo", "proposedBy": "bob"},
    ]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "Z", "code": "user-rejected", "reason": "z"}])
    assert out["total"] == 3
    assert [e.get("mergedIntoId") for e in store.frame("a")["rejectedCriteria"]] == ["speed", "tempo", None]


def test_a_merge_whose_reason_starts_like_its_code_is_recorded_once(store) -> None:
    one = {"label": "Pace", "code": "merged-into", "reason": "merged-into: speed, really", "mergedIntoId": "speed"}
    criteria_reject(store, analysis_id="a", at=AT, rejected=[one])
    first = store.frame("a")["rejectedCriteria"]
    again = criteria_reject(store, analysis_id="a", at=AT, rejected=[one])
    assert again["written"] == 0 and store.frame("a")["rejectedCriteria"] == first


def test_a_stored_entry_that_is_not_an_object_is_kept_and_counted_as_unspecified(store) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = ["junk"]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert out["total"] == 2 and {"code": "unspecified", "count": 1} in out["byCode"]


@pytest.mark.parametrize("value", [["x"], {"x": 1}, "bogus"])
def test_a_hand_edited_reason_code_does_not_lock_out_later_rejects(store, value) -> None:
    entry = {"label": "Z", "reason": "r", "reasonCode": value}
    frame = store.frame("a")
    frame["rejectedCriteria"] = [entry]
    store.put_frame("a", frame)
    # The write raises the frame to v2; the stored problem is still the stored one, not a new one.
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert out["total"] == 2 and store.frame("a")["rejectedCriteria"][0] == entry
    assert {"code": "unspecified", "count": 1} in out["byCode"]
    assert reject_code_of(entry) == "unspecified"


@pytest.mark.parametrize("value", [["x"], {"x": 1}])
def test_a_hand_edited_unhashable_reason_is_kept_and_counted(store, value) -> None:
    entry = {"label": "Z", "reason": value, "reasonCode": "other"}
    frame = store.frame("a")
    frame["rejectedCriteria"] = [entry]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert out["total"] == 2 and store.frame("a")["rejectedCriteria"][0] == entry


@pytest.mark.parametrize("value", ["abc", {"a": 1}, 3])
def test_a_rejected_criteria_that_is_not_a_list_is_refused_by_name_and_left_as_found(store, value) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = value
    store.put_frame("a", frame)
    with pytest.raises(ValueError, match="stored rejectedCriteria .* not a list"):
        criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "r"}])
    assert store.frame("a")["rejectedCriteria"] == value


def test_a_stored_non_string_reason_never_swallows_the_same_text_given_as_a_string(store) -> None:
    frame = store.frame("a")
    frame["rejectedCriteria"] = [{"label": "B", "reason": ["r"], "reasonCode": "user-rejected"}]
    store.put_frame("a", frame)
    out = criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "user-rejected", "reason": "['r']"}])
    assert out["written"] == 1


def test_a_write_that_lowers_the_version_does_not_count_later_content_as_stored(store) -> None:
    frame = store.frame("a")
    frame["schemaVersion"] = "abc"
    frame["criteria"][0]["defaultMeasurement"] = {"level": "ordinal", "range": {"min": 1, "max": 5}, "neutral": 3}
    frame["rejectedCriteria"] = [{"label": "Z", "reason": "r", "reasonCode": "bogus"}]
    store.put_frame("a", frame)
    with pytest.raises(ValueError, match="refused"):
        criteria_reject(store, analysis_id="a", at=AT, rejected=[{"label": "B", "code": "merged-into", "reason": "r", "mergedIntoId": "speed"}])
    assert store.frame("a")["schemaVersion"] == "abc"
