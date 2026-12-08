"""Content-hash pins for the companion repository's vendored artifacts.

The vendored files under ``rubricator/schema/comparanda/`` are copies of what the
companion repository published at an **immutable tag**, not of whatever its
``main`` holds today. The tag alone does not stop drift on this side: a
hand-edit, or a re-copy from a moving branch, would leave a file that still says
"v1" and is a different contract. That has already happened once -- the
pre-freeze artifact and the frozen one both called themselves v1.

So each file is pinned by the sha256 of its bytes, together with the URL it was
copied from. :func:`pin_problems` compares the two, and a test runs it; and
:func:`read_pinned` is how the package itself reads one, so a build whose copy
moved refuses to validate against it rather than validating against the wrong
contract (#195, from #135).

Re-vendoring is therefore three steps, and none is optional: download from the
tag URL, replace the file, update its pin here. A changed hash without a changed
source URL is a re-copy from somewhere else, and a reviewer should ask why.

This is the content-hash half of the version-handshake mechanism (#127). Serving
each version as a resource, lowest-version emission and the scheduled drift
check against the companion's published ``latest`` remain there.

>>> pin_problems()
[]
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

__all__ = ["Pin", "PINS", "SCHEMA_TAG", "SCHEMA_TAGS", "pin_problems", "read_pinned"]

#: The companion repository's tag each vendored version was copied from: one immutable tag per
#: schema version, since a later tag also carries the earlier files but only its own is *the* v-N.
SCHEMA_TAGS: Mapping[int, str] = {1: "schema-v1", 2: "schema-v2", 3: "schema-v3", 4: "schema-v4"}

#: The oldest tag, kept for callers that named a single one.
SCHEMA_TAG = SCHEMA_TAGS[1]


def _raw(version: int, name: str) -> str:
    return f"https://raw.githubusercontent.com/thorwhalen/comparanda/{SCHEMA_TAGS[version]}/schema/{name}"


_VENDORED_DIR = Path(__file__).parent / "comparanda"


@dataclass(frozen=True)
class Pin:
    """Where a vendored file came from, and what its bytes hash to."""

    source: str
    sha256: str


#: One pin per vendored file, keyed by its path relative to ``comparanda/``.
PINS: Mapping[str, Pin] = {
    f"{kind}.v{version}.json": Pin(source=_raw(version, f"{kind}.v{version}.json"), sha256=sha)
    for version, kind, sha in (
        (1, "comparanda", "c609bae104aa321583a387ef37b652c598846ca16bd913edd5e2cf6d4d7ac805"),
        (1, "vocabularies", "e42cd002779d0bda30d713c42bced3123aeee98ed008fa57e0ba84b30d7c4138"),
        (2, "comparanda", "eab485cbd0fcf911b224415b814d7d9d52ccf153f3df64bd3423620a4160134e"),
        (2, "vocabularies", "16ad6a69bffb58843ce1ea7c128bbf987465ec5b395cc104d8d4c2c729b94b5b"),
        (3, "comparanda", "2bd8978251f1bcdf35901214c29ac92ad027231c47088a42ee0a045fdcec6eca"),
        (3, "vocabularies", "6dc337e7c749c67d535b0a52b427818544dcaba3173077c597da74ceef50bc30"),
        (4, "comparanda", "64a34f17b50e1fa4144373a87bd5dfcded92d13698e4db9dafafbe1d67282b47"),
        (4, "vocabularies", "2819a5ce3328f29bd07cb7522cdfab81e21a20ff694258219de31ee6632df68d"),
    )
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_pinned(
    name: str, *, pins: Mapping[str, Pin] = PINS, directory: Path = _VENDORED_DIR
) -> bytes:
    """The bytes of vendored file ``name``, refused unless they hash to its pin.

    >>> read_pinned("vocabularies.v1.json")[:1]
    b'{'
    """
    data = (directory / name).read_bytes()
    pin = pins.get(name)
    if pin is None:
        raise ValueError(
            f"{name} is vendored but has no pin, so nothing says which contract it is. Pin it in "
            "rubricator/schema/pins.py with the tag URL it was copied from."
        )
    if (actual := _sha256(data)) != pin.sha256:
        raise ValueError(
            f"{name} hashes to {actual}, not its pin {pin.sha256}: this copy is not the contract "
            f"it claims to be. Re-copy it from {pin.source}, or update the pin if the source moved "
            "on purpose."
        )
    return data


def pin_problems(
    pins: Mapping[str, Pin] = PINS, *, directory: Path = _VENDORED_DIR
) -> list[str]:
    """Every way the vendored directory disagrees with its pins, as sentences.

    Checks both directions: a pinned file that is missing or whose bytes moved,
    and a ``.json`` file that is vendored but pinned by nobody.
    """

    problems: list[str] = []
    for name, pin in pins.items():
        path = directory / name
        if not path.exists():
            problems.append(f"{name} is pinned but not vendored")
        elif (actual := _sha256(path.read_bytes())) != pin.sha256:
            problems.append(
                f"{name} hashes to {actual}, not its pin {pin.sha256}. Re-copy it from "
                f"{pin.source}, or update the pin if the source moved on purpose."
            )
    for path in sorted(directory.rglob("*.json")):
        name = path.relative_to(directory).as_posix()
        if name not in pins:
            problems.append(f"{name} is vendored but has no pin")
    return problems
