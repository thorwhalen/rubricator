"""The ADR-0014 locator profile (#62): what can be built, what round-trips, what is never stored."""

from __future__ import annotations

import pytest

from rubricator.locators import (
    MEDIA_FRAGMENTS,
    REJECTED,
    RFC_5147,
    RFC_8118,
    TEXT_FRAGMENTS,
    FragmentSelector,
    LineRangeSelector,
    MediaTimeSelector,
    PageSelector,
    TextPositionSelector,
    TextQuoteSelector,
    from_fragment,
    profile_problems,
    selector_from_dict,
    selector_to_dict,
    text_fragment_link,
    to_fragment,
    to_stored,
)
from rubricator.normalise import excerpt_hash

#: Every typed selector, including the shapes that break a naive serialisation:
#: the characters that are syntax in a text directive, non-ASCII, an empty
#: prefix or suffix, a zero-length range, a label with an ampersand.
TYPED = [
    TextQuoteSelector("supported until 2029"),
    TextQuoteSelector("a-b, c & d", prefix="x-,", suffix=",-y"),
    TextQuoteSelector("100% \u00abguaranteed\u00bb", prefix="", suffix="\u2014end"),
    TextQuoteSelector("ends with a dash -", prefix="- starts with one"),
    TextPositionSelector(0, 1),
    TextPositionSelector(120, 345),
    LineRangeSelector(1, 1),
    LineRangeSelector(41, 58),
    PageSelector(0, "i"),
    PageSelector(3, "iv"),
    PageSelector(11, "A&B=3 %"),
    MediaTimeSelector(0, 0.5),
    MediaTimeSelector(1e-05, 2),
    MediaTimeSelector(5e-324, 1),
    MediaTimeSelector(12.5, 20),
    MediaTimeSelector(0.1, 1e-7 + 3),
    FragmentSelector("xywh=10,10,50,50", MEDIA_FRAGMENTS),
]


@pytest.mark.parametrize("selector", TYPED, ids=repr)
def test_every_typed_selector_round_trips_through_its_fragment(selector) -> None:
    fragment = to_fragment(selector)
    assert isinstance(fragment, FragmentSelector)
    assert from_fragment(fragment) == selector


@pytest.mark.parametrize("selector", TYPED, ids=repr)
def test_every_typed_selector_round_trips_through_its_json_shape(selector) -> None:
    assert selector_from_dict(selector_to_dict(selector)) == selector


def test_the_two_off_by_one_traps_are_where_the_standards_put_them() -> None:
    """RFC 5147 counts boundaries between lines; RFC 8118 counts pages from 1."""
    assert to_fragment(LineRangeSelector(41, 58)) == FragmentSelector("line=40,58", RFC_5147)
    assert to_fragment(PageSelector(3, "iv")) == FragmentSelector("page=4&pagelabel=iv", RFC_8118)


def test_a_page_needs_both_its_index_and_its_label() -> None:
    with pytest.raises(ValueError, match="label as well as its index"):
        PageSelector(3, "")
    with pytest.raises(TypeError):
        PageSelector(3)  # type: ignore[call-arg]


@pytest.mark.parametrize("kind", sorted(REJECTED))
def test_a_rejected_selector_type_cannot_be_constructed(kind) -> None:
    with pytest.raises(ValueError, match=f"{kind} is not in the locator profile: .*DOM"):
        selector_from_dict({"type": kind, "value": "//p"})
    import rubricator.locators as module
    assert not hasattr(module, kind), "there is no class to construct one with"


@pytest.mark.parametrize("kind", sorted(REJECTED))
def test_a_rejected_selector_type_is_refused_by_the_profile(kind) -> None:
    problems = profile_problems([{"id": "e1", "selectors": [
        {"type": "TextQuoteSelector", "exact": "q"}, {"type": kind, "value": "//p"}]}])
    assert problems and all(kind in p for p in problems)


def test_a_text_fragment_link_is_derived_from_the_stored_quote() -> None:
    quote = TextQuoteSelector("supported until 2029", prefix="is ", suffix=".")
    link = text_fragment_link(quote, url="https://example.org/s")
    assert link == "https://example.org/s#:~:text=is%20-,supported%20until%202029,-."
    assert from_fragment(FragmentSelector(link.split("#", 1)[1], TEXT_FRAGMENTS)) == quote


def test_a_text_fragment_is_never_stored_beside_the_quote() -> None:
    quote = TextQuoteSelector("supported until 2029")
    fragment = to_fragment(quote)
    problems = profile_problems([{"id": "e1", "selectors": [
        selector_to_dict(quote), selector_to_dict(fragment)]}])
    assert len(problems) == 1 and "never stored beside it" in problems[0]


@pytest.mark.parametrize("kind", ["TextPositionSelector", "LineRangeSelector"])
def test_a_position_is_never_the_sole_locator(kind) -> None:
    selector = selector_to_dict(TYPED[5] if kind == "TextPositionSelector" else TYPED[7])
    assert "never the sole locator" in profile_problems([{"id": "e1", "selectors": [selector]}])[0]
    with_quote = [selector_to_dict(TYPED[0]), selector]
    assert profile_problems([{"id": "e1", "selectors": with_quote}]) == []


def test_media_and_page_need_no_quote() -> None:
    """No text layer, nothing to quote: the profile asks for a quote only where text exists."""
    selectors = [{"type": "TimeRangeSelector", "startSeconds": 1, "endSeconds": 2},
                 {"type": "PageRegionSelector", "page": 3}]
    assert profile_problems([{"id": "e1", "selectors": selectors}]) == []


@pytest.mark.parametrize("bad", [
    lambda: TextQuoteSelector(""),
    lambda: TextQuoteSelector("   "),
    lambda: TextQuoteSelector("x", prefix=5),
    lambda: TextQuoteSelector("\ud800"),
    lambda: PageSelector(1, "\udfff"),
    lambda: TextPositionSelector(5, 4),
    lambda: TextPositionSelector(4, 4),
    lambda: MediaTimeSelector(3, 3),
    lambda: MediaTimeSelector(10 ** 400, 10 ** 401),
    lambda: FragmentSelector(1, 2),
    lambda: selector_from_dict({"type": ["TextQuoteSelector"], "exact": "x"}),
    lambda: TextPositionSelector(-1, 4),
    lambda: LineRangeSelector(0, 3),
    lambda: MediaTimeSelector(float("nan"), 1),
    lambda: MediaTimeSelector(2, 1),
    lambda: FragmentSelector("char=1,2", ""),
])
def test_a_selector_that_selects_nothing_cannot_be_built(bad) -> None:
    with pytest.raises(ValueError):
        bad()


def test_an_unknown_field_is_refused_not_dropped() -> None:
    with pytest.raises(ValueError, match="has no field rect"):
        selector_from_dict({"type": "PageSelector", "index": 1, "label": "2", "rect": {}})


@pytest.mark.parametrize("selector", [s for s in TYPED if not isinstance(s, FragmentSelector)], ids=repr)
def test_every_selector_is_stored_in_a_shape_the_write_path_accepts(selector) -> None:
    from rubricator.clock import fixed_clock
    from rubricator.compose import build_runtime
    from rubricator.surface import bind

    verbs = bind(build_runtime(blobs={}, now=fixed_clock("2026-10-13T12:00:00Z")))
    verbs["analysis_open"](analysis_id="a1", question="q", allow_skip_confirmation=True)
    verbs["frame_set"](analysis_id="a1", ambiguities=[])
    verbs["alternatives_set"](analysis_id="a1", alternatives=[{"id": "x", "label": "X"}])
    verbs["criteria_set"](analysis_id="a1", criteria=[{"id": "c", "label": "C", "anchors": [
        {"level": "1", "text": "a"}, {"level": "3", "text": "b"}, {"level": "5", "text": "c"}]}])
    selectors = [to_stored(TYPED[0]), to_stored(selector)]
    written = verbs["measures_write"](
        analysis_id="a1", contributor_id="ana", author={"id": "ana", "displayName": "A", "kind": "human"},
        cells=[{"alternativeId": "x", "criterionId": "c", "justification": "j", "value": 5,
                "evidence": [{"id": "e1", "target": "r", "sourceType": "primary", "selectors": selectors}]}])
    assert written["written"] == 1


def test_a_page_label_and_a_fragment_are_stored_losslessly() -> None:
    assert to_stored(PageSelector(3, "iv")) == {"type": "PageSelector", "index": 3, "label": "iv"}
    assert to_stored(FragmentSelector("xywh=1,1,2,2", MEDIA_FRAGMENTS)) == {
        "type": "FragmentSelector", "value": "xywh=1,1,2,2", "conformsTo": MEDIA_FRAGMENTS}


def test_a_time_fragment_is_plain_decimal_never_an_exponent() -> None:
    """Media Fragments' npt seconds have no exponent form; repr() would write one."""
    assert to_fragment(MediaTimeSelector(1e-05, 2)).value == "t=0.00001,2"
    assert "e" not in to_fragment(MediaTimeSelector(5e-324, 1)).value


@pytest.mark.parametrize("bad, says", [
    ({"type": "TextQuoteSelector", "exact": "   "}, "must not be blank"),
    ({"type": "TextPositionSelector", "start": 5, "end": 2}, "selects no characters"),
    ({"type": "TextPositionSelector", "start": 1.5, "end": 2}, "non-negative integer"),
    ({"type": "LineRangeSelector", "startLine": 0, "endLine": -3}, "non-negative integer"),
    ({"type": "TimeRangeSelector", "startSeconds": 4, "endSeconds": 1}, "selects no time"),
])
def test_the_write_path_applies_the_profile_rules_not_only_the_type_names(bad, says) -> None:
    quote = {"type": "TextQuoteSelector", "exact": "q"}
    problems = profile_problems([{"id": "e1", "selectors": [quote, bad]}])
    assert any(says in p for p in problems), problems


def test_a_blank_quote_does_not_count_as_the_quote_beside_a_position() -> None:
    problems = profile_problems([{"id": "e1", "selectors": [
        {"type": "TextQuoteSelector", "exact": ""}, {"type": "TextPositionSelector", "start": 1, "end": 4}]}])
    assert any("never the sole locator" in p for p in problems)


def test_a_line_range_keeps_its_stored_content_hash_and_passes() -> None:
    selectors = [{"type": "TextQuoteSelector", "exact": "q"},
                 {"type": "LineRangeSelector", "startLine": 2, "endLine": 3, "contentHash": "sha256:ab"}]
    assert profile_problems([{"id": "e1", "selectors": selectors}]) == []


def test_a_stored_text_fragment_is_refused_however_its_standard_is_spelt() -> None:
    fragment = {"type": "FragmentSelector", "value": ":~:text=q", "conformsTo": TEXT_FRAGMENTS.rstrip("/")}
    assert profile_problems([{"id": "e1", "selectors": [
        {"type": "TextQuoteSelector", "exact": "q"}, fragment]}])


def test_a_selector_type_that_is_not_a_string_is_not_a_crash() -> None:
    """The frozen input schema refuses it first; the profile check must not raise on it either."""
    problems = profile_problems([{"id": "e1", "selectors": [{"type": ["x"]}]}])
    assert problems == []


# -- the gaps #195 found (from #174) -------------------------------------------


def _quoted(**extra) -> dict:
    return {"id": "e1", "selectors": [{"type": "TextQuoteSelector", "exact": "until 2029"}], **extra}


def test_a_quote_of_only_a_zero_width_space_is_blank() -> None:
    (problem,) = profile_problems([{"id": "e1", "selectors": [
        {"type": "TextQuoteSelector", "exact": "​"}]}])
    assert "must not be blank" in problem


@pytest.mark.parametrize("region, why", [
    ({"page": -1}, "whole, non-negative"),
    ({"page": 2.5}, "whole, non-negative"),
    ({"page": "4"}, "whole, non-negative"),
    ({"page": 1, "rect": {"x": 0, "y": 0, "w": 0, "h": 1}}, "no area"),
    ({"page": 1, "rect": {"x": -0.1, "y": 0, "w": 1, "h": 1}}, "non-negative"),
    ({"page": 1, "rect": {"x": 0, "y": 0, "w": float("inf"), "h": 1}}, "NaN or infinite"),
    ({"page": 3, "rect": {"x": 0, "y": 0, "w": 100, "h": 20}}, "fractions of the page"),
    ({"page": 0, "rect": {"x": 0.6, "y": 0, "w": 0.5, "h": 0.1}}, "fractions of the page"),
    ({"page": 0, "rect": {"x": 0, "y": 0.95, "w": 0.1, "h": 0.1}}, "fractions of the page"),
])
def test_a_page_region_is_checked(region, why) -> None:
    (problem,) = profile_problems([_quoted(selectors=[
        {"type": "TextQuoteSelector", "exact": "until 2029"}, {"type": "PageRegionSelector", **region}])])
    assert "PageRegionSelector" in problem and why in problem


def test_a_page_region_in_page_fractions_on_a_zero_based_page_is_in_the_profile() -> None:
    for page, rect in ((3, {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.1}),
                       (0, {"x": 0, "y": 0, "w": 1, "h": 1}),  # the whole first page
                       (0, None)):
        region = {"type": "PageRegionSelector", "page": page, **({"rect": rect} if rect else {})}
        assert profile_problems([_quoted(selectors=[region])]) == []


@pytest.mark.parametrize("extra, why", [
    ({"normaliserId": "bogus"}, "not one this package can reproduce"),
    ({"excerpt": "until 2029", "excerptHash": excerpt_hash("until 2029")}, "without the normaliserId"),
    ({"excerpt": "until 2030", "excerptHash": excerpt_hash("until 2029"), "normaliserId": "nfc-v1"},
     "does not match its excerpt"),
    ({"excerptHash": excerpt_hash("until 2029"), "normaliserId": "nfc-v1"}, "no excerpt"),
])
def test_a_hash_names_a_known_normaliser_and_matches_its_excerpt(extra, why) -> None:
    (problem,) = profile_problems([_quoted(**extra)])
    assert why in problem


def test_a_hash_made_by_the_normaliser_it_names_is_accepted() -> None:
    ref = _quoted(excerpt="until 2029", excerptHash=excerpt_hash("until 2029"),
                  normaliserId="nfc-v1")
    assert profile_problems([ref]) == []



@pytest.mark.parametrize("exact", ["\u200b", "\ufe0f", "\u0301\u0301", "\u3164", "\u2800 "])
def test_a_quote_of_nothing_visible_is_blank(exact) -> None:
    """The review of #196: marks alone and filler characters passed as a quote."""
    (problem,) = profile_problems([{"id": "e1", "selectors": [
        {"type": "TextQuoteSelector", "exact": exact}]}])
    assert "must not be blank" in problem


@pytest.mark.parametrize("extra", [{"normaliserId": ["nfc-v1"]}, {"excerptHash": 7, "excerpt": "x"}])
def test_a_hash_field_of_the_wrong_type_is_refused_not_a_crash(extra) -> None:
    (problem,) = profile_problems([_quoted(**extra)])
    assert "must be a string" in problem


# review of #340: a fragment cannot spell its way past the rules of what it is
_RFC5147 = "http://tools.ietf.org/rfc/rfc5147"
_MEDIA = "http://www.w3.org/TR/media-frags/"
_RFC8118 = "http://tools.ietf.org/rfc/rfc8118"
_frag = lambda value, standard: {"type": "FragmentSelector", "value": value, "conformsTo": standard}  # noqa: E731


@pytest.mark.parametrize("stored", [
    _frag("#char=9,4", _RFC5147),
    *(_frag("char=9,4", alias) for alias in (
        "https://tools.ietf.org/html/rfc5147", "https://www.rfc-editor.org/rfc/rfc5147",
        "https://datatracker.ietf.org/doc/html/rfc5147", "https://www.rfc-editor.org/rfc/rfc5147.txt")),
    _frag("t=0:00:09,0:00:04", _MEDIA),
    _frag("#:~:text=hi", "urn:x"),
    _frag("%3A~%3Atext=hi", "urn:x"),
])
def test_a_fragment_that_dodges_its_rules_is_a_problem(stored) -> None:
    from rubricator.locators import profile_problems

    quote = to_stored(TYPED[0])
    assert profile_problems([{"id": "e1", "selectors": [quote, stored]}])


@pytest.mark.parametrize("stored", [
    _frag("char=4,9;length=100", _RFC5147), _frag("char=4", _RFC5147), _frag("line=3,9;md5=abc", _RFC5147),
    _frag("xywh=160,120,320,240", _MEDIA), _frag("t=10", _MEDIA), _frag("t=npt:0:01:00,0:02:00", _MEDIA),
    _frag("page=4", _RFC8118), _frag("page=4&viewrect=0,0,100,100", _RFC8118),
])
def test_a_valid_fragment_beside_its_quote_is_stored(stored) -> None:
    from rubricator.locators import profile_problems

    assert profile_problems([{"id": "e1", "selectors": [to_stored(TYPED[0]), stored]}]) == []


@pytest.mark.parametrize("value", ["char=4", "char=4,9;length=100", "line=3,9;md5=abc"])
def test_a_text_position_fragment_is_never_the_sole_locator(value) -> None:
    from rubricator.locators import profile_problems

    for alias in (_RFC5147, "https://www.rfc-editor.org/rfc/rfc5147"):
        (problem,) = profile_problems([{"id": "e1", "selectors": [_frag(value, alias)]}])
        assert "never the sole locator" in problem
