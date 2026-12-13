"""``validate()`` names a ``schemaVersion`` that is no whole number, and prints large ones short (#348)."""

from __future__ import annotations

import pytest

from rubricator.schema.source import SchemaSource
from rubricator.tools.analysis import _as_stored


def _problems(version):
    return SchemaSource.vendored().validate({"schemaVersion": version}).problems


@pytest.mark.parametrize("version", [1.5, float("inf"), float("nan"), "4", True, None, [4]], ids="a b c d e f g".split())
def test_a_value_that_is_no_whole_number_is_the_first_and_only_version_problem(version) -> None:
    found = _problems(version)
    assert found[0].message.startswith("schemaVersion must be a whole number, not ")
    assert [p.path for p in found].count("schemaVersion") == 1
    assert len(found[0].message) < 100


@pytest.mark.parametrize("version", [1e308, 10**400, 10**5000, -(10**5000)], ids="a b c d".split())
def test_a_huge_version_is_printed_in_scientific_form(version) -> None:
    found = [p.message for p in _problems(version) if "declares schema version" in p.message]
    assert len(found) == 1 and "e+" in found[0] and len(found[0]) < 120


def test_an_int_past_the_digit_limit_is_not_called_nan() -> None:
    with pytest.raises(ValueError, match="more digits"):
        _as_stored({"a": 10**5000})
    with pytest.raises(ValueError, match="NaN or infinite"):
        _as_stored({"a": float("nan")})


@pytest.mark.parametrize("version", [1.5, "4"])
def test_the_refusals_the_tools_report_say_it_too(version) -> None:
    lines = SchemaSource.vendored().refusals({"schemaVersion": version})
    found = [line for line in lines if "schemaVersion" in line.split(":")[0]]
    assert found == [f"at $.schemaVersion: schemaVersion must be a whole number, not {version!r}"]


def test_a_huge_int_outside_the_version_is_a_problem_not_a_crash() -> None:
    result = SchemaSource.vendored().validate({"schemaVersion": 4, "id": 10**5000})
    assert not result.ok
    at_id = [p.message for p in result.problems if p.path == "id"]
    assert at_id == ["<a whole number of 5001 digits> is not of type 'string'"]


def test_a_huge_int_where_the_schema_allows_a_number_is_not_a_problem_of_its_own() -> None:
    from rubricator.schema.source import _printable

    assert repr(_printable(10**5000 - 1)) == "<a whole number of 5000 digits>"
    assert repr(_printable(10**5000)) == "<a whole number of 5001 digits>"
    assert isinstance(_printable({"a": (1, 10**5000)})["a"], tuple)
    # Beside a field that raises, a huge int where a number is allowed is no problem of its own.
    schema = {"type": "object", "properties": {"n": {"type": "number"}, "s": {"type": "string"}}}
    result = SchemaSource(schema=schema, origin="published", located_at="t").validate({"n": 10**5000, "s": 10**5000})
    assert [p.path for p in result.problems] == ["s"]
