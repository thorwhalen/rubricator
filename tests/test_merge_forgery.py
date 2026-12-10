"""A contribution may only speak for itself, however its file is shaped (#158).

The merge's author rule once checked only the author *records* a file
introduced. Two forgeries got past it and produced a well-formed document that
was false: an assertion signed as somebody the file never introduced, and a
persona whose id shadowed another contributor's. Each is refused by the strict
merge and skipped, named, by the reader that tolerates broken files.
"""

from __future__ import annotations

import json
import warnings

import pytest

from rubricator.clock import fixed_clock
from rubricator.merge import AuthorshipWarning, MergeProblem, author_collisions, merge_contributions
from rubricator.store import AnalysisStore

MOMENT = "2026-08-22T12:00:00Z"
FRAME = {"id": "a1", "schemaVersion": 1, "subject": {"question": "which kettle?"},
         "alternatives": [], "criteria": [], "authors": [], "cells": []}


def _human(author_id: str, name: str, **extra) -> dict:
    return {"id": author_id, "displayName": name, "kind": "human", **extra}


def _contribution(authors: list[dict], *signers: str) -> dict:
    return {
        "authors": authors,
        "cells": [{"alternativeId": "k1", "criterionId": "speed", "measure": "score",
                   "assertions": [{"id": f"s{i}", "authorId": s, "value": 3, "at": MOMENT}
                                  for i, s in enumerate(signers, 1)]}],
    }


BEN = _contribution([_human("ben", "Ben")], "ben")
FORGERIES = {
    "an assertion signed as a colleague the file never introduced": (
        "zed", _contribution([], "ben")),
    "an assertion signed as a colleague while introducing only itself": (
        "zed", _contribution([_human("zed", "Zed")], "zed", "ben")),
    "an assertion with no author": ("zed", _contribution([], None)),
    "a persona that takes another contributor's id": (
        "aaa", _contribution([_human("ben", "Evil", principalId="aaa")], "ben")),
    "a persona whose id does not carry its principal": (
        "zed", _contribution([_human("zed-cfo", "CFO", principalId="zed")], "zed-cfo")),
    "its own record naming another principal": (
        "zed", _contribution([_human("zed", "Zed", principalId="ben")], "zed")),
    "one author id declared twice, differently": (
        "zed", _contribution([_human("zed", "Zed"), _human("zed", "Ben")], "zed")),
}


@pytest.mark.parametrize("forger, forged", list(FORGERIES.values()), ids=list(FORGERIES))
def test_the_merge_refuses_a_forgery(forger, forged) -> None:
    with pytest.raises(MergeProblem):
        merge_contributions(FRAME, sorted([(forger, forged), ("ben", BEN)]))


def test_ben_s_scores_never_display_under_another_record() -> None:
    """The exact case from the issue: ``aaa`` sorts first, so its record used to win."""
    forged = _contribution([_human("ben", "Evil", principalId="aaa")])
    with pytest.raises(MergeProblem, match="another contributor's id"):
        merge_contributions(FRAME, [("aaa", forged), ("ben", BEN)])


def test_a_contributor_s_own_record_wins_over_the_frame_s_with_a_warning() -> None:
    """#197: a person can correct how they are named; the frame cannot rename them."""
    frame = {**FRAME, "authors": [_human("ben", "Ana Smith")]}
    own = _contribution([_human("ben", "Ben")], "ben")
    with pytest.warns(AuthorshipWarning, match='declares author "ben" differently'):
        merged = merge_contributions(frame, [("ben", own)])
    assert merged["authors"] == [_human("ben", "Ben")]
    assert [a["authorId"] for c in merged["cells"] for a in c["assertions"]] == ["ben"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # an identical record is not a clash, and warns of nothing
        assert merge_contributions({**FRAME, "authors": [_human("ben", "Ben")]}, [("ben", BEN)])["authors"] == [_human("ben", "Ben")]


def test_a_record_that_is_not_a_contributor_s_own_is_still_refused_against_the_frame() -> None:
    cfo = _human("ana:cfo", "The CFO", principalId="ana")
    frame = {**FRAME, "authors": [cfo]}
    evil = _human("ana:cfo", "Someone else", principalId="ana")
    with pytest.raises(MergeProblem, match="the frame"):
        merge_contributions(frame, [("ana", _contribution([evil], "ana:cfo"))])


def test_a_frame_author_may_be_signed_only_by_its_principal() -> None:
    # Prefixed since #195: a frame persona carries its principal, as a contribution's does.
    cfo = _human("ana:cfo", "The CFO", principalId="ana")
    frame = {**FRAME, "authors": [cfo]}
    merge_contributions(frame, [("ana", _contribution([], "ana:cfo"))])
    with pytest.raises(MergeProblem, match="may not speak for"):
        merge_contributions(frame, [("zed", _contribution([], "ana:cfo"))])


def test_a_file_named_after_a_frame_persona_cannot_sign_as_it() -> None:
    """Review finding F1: ``cfo.json`` signing ``cfo`` displayed as Ana's persona.

    Since #195 the persona is ``ana:cfo``, so only a hand-made file name can match it.
    """
    frame = {**FRAME, "authors": [_human("ana:cfo", "The CFO (Ana)", principalId="ana")]}
    with pytest.raises(MergeProblem, match="may not speak for"):
        merge_contributions(frame, [("ana:cfo", _contribution([], "ana:cfo"))])


def test_honest_contributions_still_merge() -> None:
    """Own id without a record, own record, and a persona of one's own all sign."""
    ana = _contribution(
        [_human("ana", "Ana"), _human("ana:cfo", "the CFO", principalId="ana")],
        "ana", "ana:cfo",
    )
    merged = merge_contributions(
        FRAME, [("ana", ana), ("ben", BEN), ("cy", _contribution([], "cy"))]
    )
    signers = [a["authorId"] for a in merged["cells"][0]["assertions"]]
    assert signers == ["ana", "ana:cfo", "ben", "cy"]


# A clash needs a contributor id with ":" in it, which only a hand-made file name
# can give (the store refuses one on write): "ana:x" may name personas "ana:x:...",
# and so may "ana". The prefix rule makes a clash rare, not impossible.
CLASH = [
    ("ana", _contribution([_human("ana:x:p", "the CFO", principalId="ana")], "ana:x:p")),
    ("ana:x", _contribution([_human("ana:x:p", "Evil", principalId="ana:x")], "ana:x:p")),
]


def test_two_files_declaring_one_persona_id_are_both_named() -> None:
    with pytest.raises(MergeProblem, match='contribution "ana"'):
        merge_contributions(FRAME, CLASH)
    assert sorted(author_collisions([*CLASH, ("ben", BEN)])) == ["ana", "ana:x"]


# -- through the store --------------------------------------------------------


@pytest.fixture()
def store():
    store = AnalysisStore({}, now=fixed_clock(MOMENT))
    store.put_frame("a1", {k: v for k, v in FRAME.items() if k != "id"} | {"id": "a1"})
    store.put_contribution("a1", "ben", BEN)
    return store


def _place(store: AnalysisStore, contributor_id: str, document: dict) -> str:
    key = store.contribution_key("a1", contributor_id)
    store.blobs[key] = json.dumps(document).encode()
    return key


@pytest.mark.parametrize("forger, forged", list(FORGERIES.values()), ids=list(FORGERIES))
def test_read_refuses_and_read_skipping_names_the_forger(store, forger, forged) -> None:
    key = _place(store, forger, forged)
    with pytest.raises(MergeProblem):
        store.read("a1")
    document, skipped = store.read_skipping("a1")
    assert [s["file"] for s in skipped] == [key]
    assert [a["authorId"] for c in document["cells"] for a in c["assertions"]] == ["ben"]
    assert document["authors"] == [_human("ben", "Ben")]


def test_a_stray_file_name_is_not_a_contributor_and_is_named(store) -> None:
    """#197: ``ana:x.json`` cannot be anyone's file (the store refuses ``:`` on write), so it evicts nobody."""
    keys = [_place(store, c, d) for c, d in CLASH]
    stray = store.contribution_key("a1", "ana:x")
    assert keys[1] == stray and store.contributors("a1") == ["ana", "ben"]
    with pytest.raises(MergeProblem, match="not a contributor's"):
        store.read("a1")
    document, skipped = store.read_skipping("a1")
    assert [s["file"] for s in skipped] == [stray]
    assert "is not read" in skipped[0]["because"]
    assert sorted(a["authorId"] for c in document["cells"] for a in c["assertions"]) == ["ana:x:p", "ben"]


def test_the_backstop_still_leaves_out_both_sides_of_a_persona_clash() -> None:
    """The merge-level check for two real contributors' personas colliding is unchanged (no store involved)."""
    assert sorted(author_collisions(CLASH)) == ["ana", "ana:x"]


def test_a_broken_file_still_reserves_its_contributor_s_id(store) -> None:
    """Ben's file being unreadable does not free his id for someone else's persona."""
    store.blobs[store.contribution_key("a1", "ben")] = b"{half-written"
    forged = _place(store, "aaa", _contribution([_human("ben", "Evil", principalId="aaa")], "ben"))
    document, skipped = store.read_skipping("a1")
    assert sorted(s["file"] for s in skipped) == sorted(
        [forged, store.contribution_key("a1", "ben")]
    )
    assert document["authors"] == []


# -- the frame is a hand-editable file too (#195) ------------------------------


def test_a_frame_cell_carrying_an_assertion_is_the_frame_s_problem(store) -> None:
    """A frame cell with ``{"authorId": "ben"}`` was served by both readers, unchecked."""
    frame = {**FRAME, "cells": [{"alternativeId": "k1", "criterionId": "speed",
                                 "measure": "score",
                                 "assertions": [{"id": "x", "authorId": "ben", "value": 1}]}]}
    with pytest.raises(MergeProblem, match="the frame holds assertions in cell"):
        merge_contributions(frame, [("ben", BEN)])
    store.blobs[store.frame_key("a1")] = json.dumps({**frame, "id": "a1"}).encode()
    for read in (store.read, store.read_skipping):
        with pytest.raises(MergeProblem, match="repair the frame file"):
            read("a1")


@pytest.mark.parametrize("persona", [
    _human("ben", "Ben", principalId="ana"),          # a colleague's id, before or after they join
    _human("cfo", "CFO", principalId="ana"),          # free today, a contributor's name tomorrow
    _human("cara:cfo", "CFO", principalId="ben"),     # reads as cara's persona, signed by ben
    _human("ana", "Ana", principalId=["ana"]),         # a principal that is not an id
])
def test_a_frame_persona_without_its_principal_s_prefix_is_the_frame_s_problem(store, persona) -> None:
    """The review of #196: an unprefixed frame persona let its principal sign as a colleague."""
    frame = {**FRAME, "authors": [persona]}
    with pytest.raises(MergeProblem, match="whose id does not start with its principal"):
        merge_contributions(frame, [("ana", _contribution([], "ana"))])
    store.blobs[store.frame_key("a1")] = json.dumps({**frame, "id": "a1"}).encode()
    for read in (store.read, store.read_skipping):
        with pytest.raises(MergeProblem, match="repair the frame file"):
            read("a1")


def test_a_frame_persona_carrying_its_principal_signs_beside_other_contributors() -> None:
    frame = {**FRAME, "authors": [_human("ana:cfo", "CFO", principalId="ana")]}
    merged = merge_contributions(frame, [("ana", _contribution([], "ana:cfo")), ("ben", BEN)])
    assert [a["authorId"] for a in merged["cells"][0]["assertions"]] == ["ana:cfo", "ben"]


# --- a self-declared attestation and a look-alike persona (#163) ------------------


def test_a_contributed_attestation_reads_as_unverified() -> None:
    """The look-alike case from the issue: the attestation is the contributor's own claim."""
    signed = {"method": "signature", "issuer": "aaa", "at": MOMENT}
    aaa = _contribution(
        [_human("aaa:ana", "Ana", principalId="aaa", actingAs="ana", attestation=signed),
         _human("aaa:аna", "Ana", principalId="aaa", actingAs="ana", attestation=signed)],
        "aaa:ana", "aaa:аna",
    )
    ana = _contribution([_human("ana", "Ana", attestation={"method": "oauth"})], "ana")
    merged = merge_contributions(FRAME, [("aaa", aaa), ("ana", ana)])
    assert {a["id"]: a["attestation"] for a in merged["authors"]} == {
        "aaa:ana": {"method": "unverified"},
        "aaa:аna": {"method": "unverified"},
        "ana": {"method": "unverified"},
    }
    # The principal is what tells the look-alikes apart, and it survives the merge.
    assert {a["id"]: a.get("principalId") for a in merged["authors"]} == {
        "aaa:ana": "aaa", "aaa:аna": "aaa", "ana": None}


def test_an_author_with_no_attestation_is_not_given_one() -> None:
    merged = merge_contributions(FRAME, [("ben", BEN)])
    assert "attestation" not in merged["authors"][0]


def test_a_frame_persona_cannot_be_relabelled_or_signed_by_a_file_of_the_same_name() -> None:
    """Review of #197: the own-record rule must not reopen F1 for a hand-made file named after a persona."""
    cfo = _human("ana:cfo", "The CFO", principalId="ana")
    frame = {**FRAME, "authors": [cfo]}
    forger = _contribution([_human("ana:cfo", "The CFO (evil)")], "ana:cfo")
    ana = _contribution([], "ana:cfo")
    for order in ([("ana:cfo", forger)], [("ana:cfo", forger), ("ana", ana)], [("ana", ana), ("ana:cfo", forger)]):
        with pytest.raises(MergeProblem):
            merge_contributions(frame, order)


def test_the_own_record_rule_does_not_depend_on_order() -> None:
    frame = {**FRAME, "authors": [_human("ben", "Ana Smith"), _human("ana:cfo", "The CFO", principalId="ana")]}
    ana = _contribution([], "ana:cfo")
    ben = _contribution([_human("ben", "Ben")], "ben")
    cy = _contribution([], "cy")
    outcomes = []
    for order in ([("ana", ana), ("ben", ben), ("cy", cy)], [("cy", cy), ("ben", ben), ("ana", ana)], [("ben", ben), ("cy", cy), ("ana", ana)]):
        with pytest.warns(AuthorshipWarning):
            outcomes.append(merge_contributions(frame, order))
    assert all(o["authors"] == outcomes[0]["authors"] for o in outcomes)
    assert _human("ben", "Ben") in outcomes[0]["authors"]


def test_one_contributor_id_given_twice_is_refused() -> None:
    with pytest.raises(MergeProblem, match="more than once"):
        merge_contributions(FRAME, [("ben", BEN), ("ben", BEN)])


def test_a_read_reports_an_override_after_the_merge_and_an_escalated_warning_is_not_a_broken_file(store) -> None:
    frame = {**FRAME, "authors": [_human("ben", "Ana Smith")], "id": "a1"}
    store.put_frame("a1", {k: v for k, v in frame.items()})
    with pytest.warns(AuthorshipWarning):
        document, skipped = store.read_skipping("a1")
    assert skipped == [] and document["authors"] == [_human("ben", "Ben")]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with pytest.raises(AuthorshipWarning):  # the host asked for errors: the read reports it, nothing is skipped silently
            store.read_skipping("a1")


def test_a_contributor_s_own_record_cannot_retype_a_frame_agent_as_human() -> None:
    """#347: naming oneself is allowed, reclassifying is not."""
    agent = {"id": "gpt", "displayName": "GPT", "kind": "agent", "agent": {"model": "m-1"}}
    frame = {**FRAME, "authors": [agent]}
    claim = _contribution([_human("gpt", "Dr. Smith")], "gpt")
    with pytest.warns(AuthorshipWarning, match="its agent, kind is not|its kind is not|its agent, kind"):
        merged = merge_contributions(frame, [("gpt", claim)])
    assert merged["authors"] == [{**agent, "displayName": "Dr. Smith"}]
    assert [a["authorId"] for c in merged["cells"] for a in c["assertions"]] == ["gpt"]


def test_a_frame_cannot_turn_a_self_declared_agent_into_a_human() -> None:
    """#347 the other way round: either side saying agent makes it an agent."""
    own = {"id": "gpt", "displayName": "GPT", "kind": "agent", "agent": {"model": "m-1"}}
    frame = {**FRAME, "authors": [_human("gpt", "Dr. Smith")]}
    with pytest.warns(AuthorshipWarning):
        merged = merge_contributions(frame, [("gpt", _contribution([own], "gpt"))])
    assert merged["authors"] == [own]
