"""Where an analysis lives: one mapping of bytes, and one file per contributor.

**Exactly one interface is invented for the whole persistence layer, and it is
not invented at all**: ``MutableMapping[str, bytes]``. It is standard, ``dol``
already supplies implementations of it over the filesystem, over zip archives and
over object stores, and every ``dol`` decorator -- caching, key transformation,
filtering -- applies to all of them without knowing which one it wrapped.

A five-port store abstraction was the alternative and buys nothing here: every
port would be a method on something that is already a Mapping.

## The key layout, and the one invariant that makes GitHub cheap

::

    analyses/{analysis_id}/frame.json
    analyses/{analysis_id}/contributions/{contributor_id}.json
    analyses/{analysis_id}/renditions/{rendition_id}.json
    analyses/{analysis_id}/confirmations/{sequence}-{digest}.json
    analyses/{analysis_id}/corpus/{rendition_id}/{record}.json
    analyses/{analysis_id}/alternatives/provenance.json

**One file per contributor.** That is not a filing convention; it is what makes
a shared git repository a viable backend without a locking protocol. Two people
scoring the same matrix never write the same key, so a pull-rebase-push cannot
conflict on content -- and the merge that produces one document happens on read,
in :mod:`rubricator.merge`, deterministically, in this package rather than in a
backend. Two backends that merged differently would be two products.

The frame -- subject, alternatives, criteria, declared vocabularies -- is shared
and is written by whoever is framing. It is the one file two people can collide
on, which is correct: changing the criteria mid-analysis is a thing that *should*
be coordinated rather than merged silently (ADR-0016).

The step-4 confirmation records (ADR-0005) sit beside the document rather than
in it, because comparanda v1 has no slot for them (#152), and they are **one
file per record**, never appended to a shared file: two people answering the
gate on two branches leave two files, and a revise can never be lost to a
conflict resolution. A record's name is its sequence on the branch that wrote
it plus a digest of its content, so order is write order -- never a
caller-supplied moment, which a model could set in the future to outrank a
later human ``revise`` -- and two branches that wrote the same sequence keep
both. The store does not judge between them; the gate resolves such a tie
toward caution (:func:`rubricator.tools.confirm.ordered`).

The corpus records (#53) sit beside the renditions for the same reason: what
``corpus_add`` keeps about a document beyond the rendition -- its chunk spans,
whether normalisation cleaned it, and the ADR-0015 agent-produced marker --
has no slot in comparanda v1 (#200). Each kind is its own file, so the marker is
a file whose *presence* is the fact: two branches that disagree about it merge
to "marked", and nothing can clear it by overwriting a field.

## Where it lives

In the platform user-data directory, never inside the package (ADR-0017):
``~/.local/share/rubricator/working/`` by default, the whole data root moved by
one environment variable, ``RUBRICATOR_DATA_DIR``. ``working`` is the *kind*:
this is rubricator's working store, the one the retention window governs, and
the root stays open for other kinds. :func:`file_store` refuses a root inside the
installed package, because a code directory is a build output and a deploy that
syncs it eventually deletes everything the user was working on.

## Retention

An analysis is kept for :data:`RETENTION_DAYS` from its **last write** -- to its
frame, any contribution or any rendition -- and then deleted the next time
anything looks at it, or by :meth:`AnalysisStore.sweep`. Asking for an expired
analysis raises :class:`AnalysisNotFound`, the same error an id that never
existed raises: the id is opaque and unguessable, so there is nothing to learn
from the difference and nothing to leak by refusing to tell.

The last write is recorded, not inferred from the backend. Writing a key adds a
stamp whose *name* is the moment --
``analyses/{analysis_id}/touched/<the rest of that key>/20260822T120000Z`` -- and
removes that key's older stamps. Named rather than filled, so that two people
editing the frame on two branches each delete the old stamp and add a *different*
file, which git merges cleanly; a stamp with the moment as content would conflict
on every such merge, including ones where the frame itself merged without one.
The latest parseable stamp wins, and a file under ``touched/`` that does not
parse -- a merge's ``.orig``, a stray -- is ignored rather than allowed to make
the analysis unreadable. A file modification time would have been free and wrong:
a fresh clone dates everything to the clone. An analysis written before stamps
existed has no date, and is kept: the window errs toward losing nothing.

The retention clock is the wall clock, and is not the clock the verbs record in
the document. A fixture written with :func:`rubricator.clock.fixed_clock` so its
assertions are reproducible is still dated by when it was written, and is not
deleted the first time it is read.

## What is deliberately not here

No cache. ``read()`` merges every contribution on every call, which is free at
fixture scale and O(contributors x cells) at fifty by five hundred. The fix when
it hurts is one ``dol.cache_this`` at the composition root, keyed on the content
hash of the contribution set -- no interface changes. Naming the deferral is the
point: an uncached merge nobody wrote down becomes a mysterious slowness later.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, MutableMapping

from rubricator.clock import Clock, system_clock

__all__ = [
    "AnalysisStore", "AnalysisNotFound", "BytesStore", "memory_store", "file_store",
    "working_store", "data_dir", "working_dir", "check_id", "RETENTION_DAYS", "DATA_DIR_ENV",
    "MAX_NESTING", "OffContract",
]

#: The whole persistence interface. See the module docstring.
BytesStore = MutableMapping[str, bytes]

#: The retention window, in days from **last write**, that ADR-0017 makes a
#: stated contract: it is quoted verbatim in ``analysis_open``'s description,
#: where the model reads it, and a test keeps the two in step. Export defeats it
#: -- the window governs only this working store, never a file the user owns.
#:
#: The default of :attr:`AnalysisStore.retention_days`, which is what enforces it
#: (see "Retention" above). A store configured with another window states its own
#: value: the connector renders ``analysis_open``'s description from the store it
#: serves, so the model is never told a window the store does not keep.
RETENTION_DAYS = 30

#: The one environment variable that moves the whole data root. One knob, not one
#: per kind of data.
DATA_DIR_ENV = "RUBRICATOR_DATA_DIR"

#: The kind of data the working store holds, as the folder under the data root.
_WORKING_KIND = "working"

_ENCODING = "utf-8"

#: What an id that becomes part of a key may look like. Keys are paths on the
#: filesystem target (ADR-0023), so an id is confined to what cannot leave its
#: directory: no separators, no dots, no empty string.
_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def check_id(value: str) -> str:
    """``value`` if it may be part of a store key; ``ValueError`` otherwise.

    >>> check_id("demo-1")
    'demo-1'
    >>> check_id("../escape")
    Traceback (most recent call last):
        ...
    ValueError: refused: "../escape" is not a usable id. An id is 1 to 64 letters, digits, "-" or "_", because it becomes part of a path.
    """
    if not isinstance(value, str) or not _ID.match(value):
        raise ValueError(
            f'refused: "{value}" is not a usable id. An id is 1 to 64 letters, digits, "-" or '
            '"_", because it becomes part of a path.'
        )
    return value


def _warn_overrides(overrides: list[str]) -> None:
    """Report, once per read, each id whose own record replaced the frame's (#197).

    After the merge, never inside a trial: a warning escalated to an error by the host must not be
    mistaken for an unmergeable file.
    """
    import warnings

    from rubricator.merge import AuthorshipWarning

    for message in overrides:
        warnings.warn(message, AuthorshipWarning, stacklevel=3)


def _renditions_of(frame: Any) -> list[Any]:
    """The renditions a stored frame holds, however damaged the frame."""
    found = frame.get("renditions") if isinstance(frame, Mapping) else None
    return found if isinstance(found, list) else []


def _reasons(marker: Any) -> list[str]:
    """The reasons a marker states; none when it is damaged (it marks all the same)."""
    reasons = marker.get("reasons") if isinstance(marker, dict) else None
    return [r for r in reasons if isinstance(r, str)] if isinstance(reasons, list) else []


def _declared_markers(renditions: Iterable[Any]) -> dict[str, list[str]]:
    """The renditions that carry ``agentProduced``, by id, with their stated reasons.

    The key's presence marks, whatever it holds: a damaged marker must still mark.

    >>> _declared_markers([{"id": "a", "agentProduced": 1}, {"id": "b"}, "junk"])
    {'a': []}
    """
    return {
        r["id"]: _reasons(r["agentProduced"]) for r in renditions
        if isinstance(r, dict) and isinstance(r.get("id"), str) and "agentProduced" in r
    }


def _usable_id(value: str) -> bool:
    """Whether :func:`check_id` accepts ``value``."""
    try:
        check_id(value)
    except ValueError:
        return False
    return True


#: Why a contributions file is not read (#197): its name is one no contributor could have.
_STRAY_NAME = (
    "{files}: a contributor's id is 1 to 64 letters, digits, \"-\" or \"_\" (the store refuses "
    "any other on write), so a file with another name is not a contributor's and is not read; it "
    "would otherwise take that id from whoever owns it. Rename it to the contributor's id, or remove it."
)


def memory_store() -> BytesStore:
    """An in-process store.

    A real implementation, not a stub: it is the right answer for tests, for a
    single-session connector run, and for anything that never needs to outlive
    the process. Nothing downstream can tell it apart from a filesystem.
    """
    return {}


def data_dir() -> Path:
    """rubricator's data root: ``$RUBRICATOR_DATA_DIR``, else the platform user-data directory.

    ``$XDG_DATA_HOME/rubricator`` (``~/.local/share/rubricator``) on Linux and
    macOS, ``%LOCALAPPDATA%\\rubricator`` on Windows. Resolved when called, never
    at import, so a bad variable fails the call that needs the directory rather
    than every import of the package.

    >>> working_dir() == data_dir() / "working"
    True
    """
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()
    if os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "rubricator"
    base = os.environ.get("XDG_DATA_HOME") or os.path.join("~", ".local", "share")
    return Path(base).expanduser() / "rubricator"


def working_dir() -> Path:
    """Where the working store keeps analyses: ``data_dir() / "working"``."""
    return data_dir() / _WORKING_KIND


def _package_dir() -> Path:
    from importlib.resources import files

    return Path(str(files("rubricator"))).resolve()


def _refuse_inside_package(root: str | os.PathLike[str]) -> Path:
    resolved = Path(root).expanduser().resolve()
    package = _package_dir()

    # samefile, not path equality: on a case-insensitive filesystem (a Mac's)
    # ".../RUBRICATOR/data" is inside the package and does not compare equal to it.
    def _is_package(candidate: Path) -> bool:
        return candidate == package or (
            candidate.exists() and package.exists() and os.path.samefile(candidate, package)
        )

    if any(_is_package(c) for c in (resolved, *resolved.parents)):
        raise ValueError(
            f"refused: {str(resolved)!r} is inside the rubricator package directory. Data in a "
            "code directory is deleted by the next install or deploy. Use the default "
            f"working store, or set {DATA_DIR_ENV} to a directory outside the package."
        )
    return resolved


def working_store() -> BytesStore:
    """The default persistent store: files under :func:`working_dir`."""
    return file_store(working_dir())


def file_store(root: str | os.PathLike[str]) -> BytesStore:
    """A filesystem store rooted at ``root``.

    ``dol.Files`` is exactly a ``MutableMapping[str, bytes]`` over a directory
    tree, so swapping in a GitHub-backed or object-store implementation later is
    a different argument at the composition root and no call-site change.

    Wrapped in ``mk_dirs_if_missing`` because the key layout is nested -- one
    directory per analysis, another for its contributions -- and a store that
    demanded its directories be created first would push a filesystem detail up
    into every caller, including the ones that will not be filesystems.

    Refuses a root inside the installed package directory (ADR-0017).

    Offers ``keys_under(prefix)``, which lists only the directory a prefix names,
    so reading one analysis does not walk every analysis in the store (#146).
    Still a plain ``MutableMapping``: a store without the method is walked whole.
    """
    from dol import Files
    from dol.filesys import mk_dirs_if_missing

    class _ListsOneDirectory(Files):
        def keys_under(self, prefix: str) -> Iterator[str]:
            # Only a prefix ending at a directory boundary names a directory;
            # anything else falls back to the whole walk, filtered by the caller.
            if not prefix.endswith("/"):
                yield from self
                return
            # A walk from the root never yields a key with an empty, "." or ".."
            # segment, so such a prefix matches nothing -- and must not be let
            # list a directory outside the root.
            if prefix.startswith("/") or {"", ".", ".."} & set(prefix[:-1].split("/")):
                return
            directory = os.path.join(self.rootdir, prefix)
            if os.path.isdir(directory):
                yield from (prefix + k for k in Files(directory))

    resolved = _refuse_inside_package(root)
    # The wrapper only creates paths *below* the root, so the root itself is
    # ours to ensure. Stated rather than assumed: this is exactly the kind of
    # split responsibility that produces a confusing FileNotFoundError.
    os.makedirs(resolved, exist_ok=True)
    return mk_dirs_if_missing(_ListsOneDirectory(str(resolved)))


class AnalysisNotFound(KeyError):
    """No live analysis under this id: it never existed, or its retention window ran out.

    A ``KeyError``, so every surface already reports it as a recoverable tool
    error (ADR-0026), and typed, so a caller that wants to offer "open a fresh
    one" can catch exactly this. The two cases are deliberately one error
    (ADR-0017): the message names the window and the ways out, never which case
    it was.

    >>> str(AnalysisNotFound("a1", retention_days=30))  # doctest: +ELLIPSIS
    'no analysis "a1" in this store. Analyses are kept for 30 days from their last write...'
    """

    def __init__(self, analysis_id: str, *, retention_days: int) -> None:
        super().__init__(analysis_id)
        self.analysis_id = analysis_id
        self.retention_days = retention_days

    def __reduce__(self) -> tuple[Any, ...]:
        return (_not_found, (self.analysis_id, self.retention_days))

    def __str__(self) -> str:
        return (
            f'no analysis "{self.analysis_id}" in this store. Analyses are kept for '
            f"{self.retention_days} days from their last write, so this id has either expired "
            "or never existed here (the two are not distinguished). Open a fresh analysis with "
            "analysis_open, or list the analyses this store holds. If you expected it to be "
            "here, the store may be rooted somewhere else than the one that wrote it."
        )


def _sequence_of(key: str) -> int:
    """The write sequence a confirmation record's name starts with; 0 when it has none."""
    head = key.rsplit("/", 1)[-1].split("-", 1)[0]
    return int(head) if head.isdigit() else 0


class OffContract(ValueError):
    """A file that merges but would make the document break the published contract."""


def _why_unmergeable(error: Exception) -> str:
    """Why a file was left out of a read, in words its owner can act on."""
    from rubricator.merge import MergeProblem

    if isinstance(error, (MergeProblem, OffContract)):
        return str(error)
    if isinstance(error, RecursionError):
        # Where this is raised -- the parser, or a walk after it -- depends on
        # the Python version, so the reason does not name it.
        return "nests too deeply to read or write back out; repair or remove the file"
    if isinstance(error, ValueError):
        return f"not readable as JSON ({error}); repair or remove the file"
    return (
        "not shaped like a contribution or rendition this build can merge "
        f"({type(error).__name__}: {error}); repair or remove the file"
    )


#: The deepest nesting a stored file may have. A comparanda document nests
#: about eight levels; this leaves room for any value a person would write, and
#: stays far inside what every JSON writer a reader uses can recurse through.
MAX_NESTING = 100


def _writable_back_out(document: Any) -> None:
    """Raise ``ValueError`` if ``document`` could not be served as JSON again (#159).

    A hand-placed file can hold ``NaN`` or ``1e400`` (which parses to infinity),
    neither of which is JSON, or nest deep enough to parse and still overflow the
    indented writer that ``rubricator show`` uses. Every reader would then emit
    something that is not JSON, or fail, so the file is left out instead. Depth
    is counted rather than probed, so the answer does not depend on how deep the
    reader's own stack happens to be.
    """
    level, frontier = 0, [document]
    while frontier:
        level += 1
        if level > MAX_NESTING:
            raise ValueError(
                f"nests more than {MAX_NESTING} levels deep, past what a reader can write back "
                "out; repair or remove the file"
            )
        frontier = [
            child
            for node in frontier
            if isinstance(node, (dict, list))
            for child in (node.values() if isinstance(node, dict) else node)
            if isinstance(child, (dict, list))
        ]
    try:
        text = json.dumps(document, allow_nan=False, ensure_ascii=False)
    except ValueError:
        raise ValueError(
            "holds NaN or an infinite number, which JSON cannot carry; repair or remove the file"
        ) from None
    try:
        text.encode(_ENCODING)
    except UnicodeEncodeError as error:
        raise ValueError(
            f"holds text that cannot be written as {_ENCODING} ({error.reason} at character "
            f"{error.start}, typically a lone surrogate escape such as \\ud800); repair or "
            "remove the file"
        ) from None


def _not_found(analysis_id: str, retention_days: int) -> AnalysisNotFound:
    return AnalysisNotFound(analysis_id, retention_days=retention_days)


#: How a stamp's moment is spelled in its key: compact, sortable, and free of
#: ":" so it is a legal file name on every platform.
_STAMP_FORMAT = "%Y%m%dT%H%M%SZ"


def _stamp_name(moment: str) -> str:
    return _instant(moment).astimezone(timezone.utc).strftime(_STAMP_FORMAT)


def _stamp_moment(name: str) -> datetime | None:
    """The moment a stamp's name spells, or ``None`` for anything else."""
    try:
        return datetime.strptime(name, _STAMP_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _instant(stamp: str) -> datetime:
    """An RFC 3339 timestamp as an aware datetime; a naive one is read as UTC."""
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class AnalysisStore:
    """The document-shaped view over a bytes store.

    Everything above this reads and writes analyses; everything below it reads
    and writes bytes. That is the whole seam, and it is why ``blobs`` is a plain
    constructor argument rather than an interface with five methods.

    ``now`` and ``retention_days`` are the retention contract (ADR-0017): the
    clock dates every write and decides what has expired, so a test can move
    time without waiting for it. It is the wall clock by default and is
    deliberately not the clock the verbs stamp assertions with (see "Retention").

    >>> from rubricator.clock import fixed_clock
    >>> blobs = {}
    >>> AnalysisStore(blobs, now=fixed_clock("2026-01-01T00:00:00Z")).put_frame("a1", {})
    >>> later = AnalysisStore(blobs, now=fixed_clock("2026-03-01T00:00:00Z"))
    >>> later.exists("a1"), blobs
    (False, {})
    """

    #: The corpus record whose presence says a rendition was written by an agent (ADR-0015).
    AGENT_PRODUCED = "agent-produced"

    blobs: BytesStore
    now: Clock = system_clock
    retention_days: int = RETENTION_DAYS
    #: The contract a file read past a skip must also meet: a
    #: :class:`rubricator.schema.source.SchemaSource`. ``None`` is the vendored
    #: comparanda v1, so a tolerant read never serves a document the published
    #: schema refuses (#159).
    contract: Any = None
    # Each file's contract verdict, by the sha256 of the fragments checked: a
    # file that has not changed is not validated again, so a read costs a
    # validation only for what changed since the last one (#159). Bounded by the
    # number of distinct file versions this process has seen, and never stored.
    # Filed under the contract they were given by, which the entry keeps alive:
    # an id is reused only after its object is collected, so while held it names
    # that contract and no other (#195).
    _verdicts: dict[int, tuple[Any, dict[str, str | None]]] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if (
            isinstance(self.retention_days, bool)
            or not isinstance(self.retention_days, int)
            or self.retention_days < 1
        ):
            raise ValueError(
                f"refused: retention_days={self.retention_days!r}. The retention window is a "
                "whole number of days, at least 1."
            )
        try:
            timedelta(days=self.retention_days)
        except OverflowError:
            raise ValueError(
                f"refused: retention_days={self.retention_days!r} is longer than a date can "
                "express. To keep analyses indefinitely, export them."
            ) from None

    # -- keys ---------------------------------------------------------------
    #
    # Built here and nowhere else. A key format computed in two places is a
    # format that diverges in one of them.

    #: Whether a value can name an analysis or a contributor's file, for a tool that must
    #: know before it writes anything (``ValueError`` naming the rule otherwise).
    check_id = staticmethod(check_id)

    @staticmethod
    def frame_key(analysis_id: str) -> str:
        return f"analyses/{analysis_id}/frame.json"

    @staticmethod
    def contribution_key(analysis_id: str, contributor_id: str) -> str:
        return f"analyses/{analysis_id}/contributions/{contributor_id}.json"

    @staticmethod
    def rendition_key(analysis_id: str, rendition_id: str) -> str:
        return f"analyses/{analysis_id}/renditions/{rendition_id}.json"

    @staticmethod
    def confirmation_key(analysis_id: str, name: str) -> str:
        return f"analyses/{analysis_id}/confirmations/{name}.json"

    @staticmethod
    def corpus_key(analysis_id: str, rendition_id: str, record: str) -> str:
        return f"analyses/{analysis_id}/corpus/{rendition_id}/{record}.json"

    @staticmethod
    def alternative_provenance_key(analysis_id: str) -> str:
        return f"analyses/{analysis_id}/alternatives/provenance.json"

    @staticmethod
    def stamp_prefix(key: str) -> str:
        """The directory holding the stamps that date ``key``'s last write."""
        _, analysis_id, rest = key.split("/", 2)
        return f"analyses/{analysis_id}/touched/{rest}/"

    # -- retention ----------------------------------------------------------

    def _last_writes(self, prefix: str = "analyses/") -> dict[str, datetime | None]:
        """Every analysis id under ``prefix`` with its last write, in **one** walk.

        One pass over the keys however many analyses there are: listing or
        sweeping by asking each analysis in turn walks the store once per
        analysis, which is quadratic in a store that holds a month of work.

        A stamp dated after ``now`` is ignored: that write has not happened yet,
        so it is a fast clock or a stray, and counting it would keep the analysis
        alive for as long as the error lasts. An analysis with no usable stamp is
        undated (``None``) and kept.
        """
        now = _instant(self.now())
        latest: dict[str, datetime | None] = {}
        for key in self._keys(prefix):
            if key.count("/") < 2:
                continue
            _, analysis_id, rest = key.split("/", 2)
            latest.setdefault(analysis_id, None)
            if not rest.startswith("touched/"):
                continue
            moment = _stamp_moment(rest.rsplit("/", 1)[-1])
            if moment is not None and moment <= now:
                current = latest[analysis_id]
                latest[analysis_id] = moment if current is None else max(current, moment)
        return latest

    def last_write(self, analysis_id: str) -> str | None:
        """The latest write to any part of the analysis, or ``None`` if undated."""
        moment = self._last_writes(f"analyses/{analysis_id}/").get(analysis_id)
        return None if moment is None else moment.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _is_expired(self, last: datetime | None) -> bool:
        if last is None:
            return False
        return _instant(self.now()) - last >= timedelta(days=self.retention_days)

    def expired(self, analysis_id: str) -> bool:
        """Whether the window has run out since the last write. Undated is never expired."""
        return self._is_expired(self._last_writes(f"analyses/{analysis_id}/").get(analysis_id))

    def sweep(self) -> list[str]:
        """Delete every expired analysis; the ids deleted, sorted.

        Expired analyses are also deleted whenever one is asked for, so the sweep
        is for reclaiming space, never for correctness.
        """
        gone = sorted(a for a, last in self._last_writes().items() if self._is_expired(last))
        for analysis_id in gone:
            self._purge(analysis_id)
        return gone

    def _purge(self, analysis_id: str) -> None:
        prefix = f"analyses/{analysis_id}/"
        for key in self._keys(prefix):
            del self.blobs[key]

    def _live(self, analysis_id: str) -> bool:
        """Whether the analysis is here and in its window; an expired one is deleted."""
        if self.frame_key(analysis_id) not in self.blobs:
            return False
        if self.expired(analysis_id):
            self._purge(analysis_id)
            return False
        return True

    def _require(self, analysis_id: str) -> None:
        if not self._live(analysis_id):
            raise AnalysisNotFound(analysis_id, retention_days=self.retention_days)

    # -- reading ------------------------------------------------------------

    def analyses(self) -> list[str]:
        """Every live analysis id in the store, sorted.

        Enumerable from v1 deliberately: migrating between backends is
        ``for k, v in old.items(): new[k] = v``, and that is only free if the
        store can be walked. Expired analyses are not listed, and are left for
        :meth:`sweep` or the next request for them to delete. Nor is an id with
        files but no frame, which :meth:`frame` would call not found (#195).
        """
        return sorted(
            a for a, last in self._last_writes().items()
            if self.frame_key(a) in self.blobs and not self._is_expired(last)
        )

    def frame(self, analysis_id: str) -> dict[str, Any]:
        self._require(analysis_id)
        return self._read(self.frame_key(analysis_id))

    def contributors(self, analysis_id: str) -> list[str]:
        """Contributor ids with a file, sorted -- so a merge is reproducible."""
        self._require(analysis_id)
        return self._contributor_ids(analysis_id)

    def _contributor_ids(self, analysis_id: str) -> list[str]:
        """The ids a contributor can have: the names of the ``.json`` files that pass :func:`check_id`.

        A name no contributor could have (the store refuses ``:`` and the like on write) is a
        stray file, not a contributor: counting it would let a half-written ``ana:cfo.json`` take
        the id of Ana's persona and evict her real file (#197). :meth:`_stray_contribution_files`
        names those.
        """
        return [name for name in self._contribution_names(analysis_id) if _usable_id(name)]

    def _stray_contribution_files(self, analysis_id: str) -> list[str]:
        """The keys of ``.json`` files in the contributions folder whose name no contributor could have."""
        return [
            self.contribution_key(analysis_id, name)
            for name in self._contribution_names(analysis_id) if not _usable_id(name)
        ]

    def _contribution_names(self, analysis_id: str) -> list[str]:
        prefix = f"analyses/{analysis_id}/contributions/"
        # Only `.json` names are contributions: any other file there (a README, an
        # editor's backup) is not one, and naming it as a missing `.json` would
        # report a file that does not exist.
        return sorted(
            k[len(prefix):].removesuffix(".json")
            for k in self._keys(prefix)
            if k.endswith(".json")
        )

    def contributions(self, analysis_id: str) -> Iterator[tuple[str, dict[str, Any]]]:
        """Every contribution, in contributor-id order.

        Ordered, not because order should matter to the merge -- it must not --
        but because a merge whose *output* depends on dict iteration order would
        not be byte-identical across runs, and reproducibility is what makes a
        stored analysis diffable.
        """
        self._require(analysis_id)
        if stray := self._stray_contribution_files(analysis_id):
            from rubricator.merge import MergeProblem

            raise MergeProblem(_STRAY_NAME.format(files=", ".join(stray)))
        for contributor_id in self._contributor_ids(analysis_id):
            yield contributor_id, self._read(self.contribution_key(analysis_id, contributor_id))

    def renditions(self, analysis_id: str) -> list[dict[str, Any]]:
        self._require(analysis_id)
        prefix = f"analyses/{analysis_id}/renditions/"
        return [self._read(k) for k in sorted(self._keys(prefix))]

    def rendition_ids(self, analysis_id: str) -> set[str]:
        """The ids of the stored renditions, from the keys alone: nothing is parsed."""
        self._require(analysis_id)
        prefix = f"analyses/{analysis_id}/renditions/"
        return {k[len(prefix):-len(".json")] for k in self._keys(prefix) if k.endswith(".json")}

    def read(self, analysis_id: str) -> dict[str, Any]:
        """The whole analysis: the frame and every contribution, merged.

        The record is the document (ADR-0017): what comes back is one comparanda
        analysis at whatever stage the work has reached, never a checkpoint
        format. Merged on read and never written back (its 2026-08-22 amendment).

        **Strict**: one contribution or rendition that cannot be merged -- not
        JSON, or naming an author its contributor is not behind -- raises, so a
        forged attribution is never read past. A reader that must keep working
        beside a broken file uses :meth:`read_skipping`.
        """
        from rubricator.merge import merge_contributions, stamp_version

        overrides: list[str] = []
        frame = self.frame(analysis_id)
        contributions = self.contributions(analysis_id)
        loaded = self.renditions(analysis_id)  # the markers come from the same load (#342)
        merged = merge_contributions(frame, contributions, renditions=loaded, overrides=overrides)
        document = stamp_version(self._project_markers(analysis_id, merged, frame=frame, renditions=loaded))
        _warn_overrides(overrides)
        return document

    def read_skipping(self, analysis_id: str) -> tuple[dict[str, Any], list[dict[str, str]]]:
        """The analysis merged from every file that *can* be merged, and what was left out.

        A stray or half-written file in a shared, git-backed store must not take
        every reader down (#151). So each contribution and each rendition is
        tried on its own against the frame; one that fails is left out, and
        named -- ``{"file": <key>, "because": <why>}`` -- in the second element,
        which a caller must surface beside the document, never drop.

        What is left out is left out whole: a contribution whose file is valid
        JSON but speaks for a colleague (``MergeProblem``) -- introduces them as
        an author, signs an assertion as someone it never introduced, or gives a
        persona another contributor's id -- contributes none of its assertions.
        Two files that each merge alone but declare one author id are both left
        out, since which of them owns the id cannot be told (#158).

        A file that merges must also **fit the published contract** (#159): its
        cells and authors are checked against comparanda v1 (``contract``), so a
        value that is a dict, an ``at`` that is a number or an author with no
        ``displayName`` leaves the file out rather than reaching every reader.
        So does a value JSON cannot carry back out -- ``NaN``, ``1e400``, nesting
        too deep to serialise. Two renditions with one id are both left out, as
        two authors with one id are. Problems of the frame are the frame's: the
        frame is checked once, and a frame the merge cannot index raises. The
        frame is not skippable -- without it there is no analysis -- so a frame
        that cannot be read raises, as :meth:`read` does.

        >>> from rubricator.clock import fixed_clock
        >>> store = AnalysisStore({}, now=fixed_clock("2026-01-01T00:00:00Z"))
        >>> store.put_frame("a1", {"id": "a1", "subject": {"question": "which?"}})
        >>> store.blobs["analyses/a1/contributions/ben.json"] = b"{half-written"
        >>> document, skipped = store.read_skipping("a1")
        >>> document["cells"], [s["file"] for s in skipped]
        ([], ['analyses/a1/contributions/ben.json'])
        """
        from rubricator.merge import merge_contributions

        frame = self.frame(analysis_id)
        contributions, skipped = self.mergeable_contributions(analysis_id, frame=frame)
        prefix = f"analyses/{analysis_id}/renditions/"

        loaded: list[Any] = []  # every rendition that parsed, left out or not: its marker still marks

        def rendition_trial(key: str, document: dict[str, Any]) -> None:
            merge_contributions(frame, [], renditions=[document])
            self._refuse_off_contract(
                [(document, "/properties/renditions/items", "$")], "rendition"
            )

        kept = {
            key: r
            for key in sorted(self._keys(prefix))
            if (r := self._mergeable(
                key, lambda d, k=key: rendition_trial(k, d), skipped, parsed=loaded.append))
            is not None
        }
        # A rendition the frame already holds is shadowed by it (#159): named,
        # never silently dropped.
        in_frame = {r["id"] for r in frame.get("renditions", [])}
        for key in [k for k, r in kept.items() if r["id"] in in_frame]:
            skipped.append({
                "file": key,
                "because": f'the frame already holds a rendition "{kept.pop(key)["id"]}", which '
                "is the one read; rename this file's id, or remove it if it is a copy.",
            })
        by_id: dict[str, list[str]] = {}
        for key, r in kept.items():
            by_id.setdefault(r["id"], []).append(key)
        clashing = {k for keys in by_id.values() if len(keys) > 1 for k in keys}
        skipped += [
            {
                "file": key,
                "because": f'rendition "{kept[key]["id"]}" is also the id of '
                + ", ".join(k for k in by_id[kept[key]["id"]] if k != key)
                + "; one id cannot name two renditions, and which is meant cannot be told, so "
                "neither is merged until one is renamed.",
            }
            for key in sorted(clashing)
        ]
        renditions = [r for key, r in kept.items() if key not in clashing]
        skipped.sort(key=lambda s: s["file"])
        overrides: list[str] = []
        merged = merge_contributions(
            frame, contributions, renditions=renditions,
            contributors=self._contributor_ids(analysis_id), overrides=overrides,
        )
        from rubricator.merge import stamp_version

        _warn_overrides(overrides)
        return stamp_version(
            self._project_markers(analysis_id, merged, frame=frame, renditions=loaded)
        ), skipped

    def mergeable_contributions(
        self, analysis_id: str, *, frame: Mapping[str, Any] | None = None
    ) -> tuple[list[tuple[str, dict[str, Any]]], list[dict[str, str]]]:
        """Every contribution that merges, in contributor-id order, and what was left out.

        The contribution half of :meth:`read_skipping`, for a caller that merges
        them itself -- a write path that puts its own new file in beside them
        (#156). ``frame`` is what each file is tried against; it defaults to the
        stored frame, and a write that is about to replace the frame passes the
        new one.
        """
        from rubricator.merge import author_collisions, merge_contributions

        frame = self.frame(analysis_id) if frame is None else frame
        merge_contributions(frame, [])
        try:
            _writable_back_out(frame)
        except ValueError as error:
            from rubricator.merge import MergeProblem

            raise MergeProblem(
                f"the frame {error}. Every read of this analysis needs it."
            ) from None
        roster = self._contributor_ids(analysis_id)
        skipped: list[dict[str, str]] = []
        contributions = []


        def trial(contributor_id: str, document: dict[str, Any]) -> None:
            merge_contributions(frame, [(contributor_id, document)], contributors=roster, overrides=[])
            # The file's own fragments, not the whole merged document: what is
            # checked is what this file adds, so a frame problem is never blamed
            # on a contribution, and a read costs no full-document validation.
            self._refuse_off_contract(
                [(document.get("authors", []), "/properties/authors", "$.authors"),
                 (document.get("cells", []), "/properties/cells", "$.cells")],
                "contribution",
            )

        for contributor_id in roster:
            document = self._mergeable(
                self.contribution_key(analysis_id, contributor_id),
                lambda d, c=contributor_id: trial(c, d),
                skipped,
            )
            if document is not None:
                contributions.append((contributor_id, document))
        collisions = author_collisions(contributions)
        skipped += [
            {"file": self.contribution_key(analysis_id, c), "because": why}
            for c, why in collisions.items()
        ]
        skipped += [{"file": key, "because": _STRAY_NAME.format(files=key)} for key in self._stray_contribution_files(analysis_id)]
        skipped.sort(key=lambda s: s["file"])
        return [(c, d) for c, d in contributions if c not in collisions], skipped

    def _mergeable(
        self,
        key: str,
        trial: Callable[[dict[str, Any]], Any],
        skipped: list[dict[str, str]],
        *,
        parsed: Callable[[Any], None] = lambda document: None,
    ) -> dict[str, Any] | None:
        """The document at ``key`` if ``trial`` merges it; else ``None``, and why in ``skipped``.

        ``parsed`` gets whatever the file parses to, before any check: left out or not.
        """
        try:
            document = self._read(key)
            parsed(document)
            _writable_back_out(document)
            trial(document)
        except (AttributeError, KeyError, TypeError, ValueError, RecursionError) as error:
            skipped.append({"file": key, "because": _why_unmergeable(error)})
            return None
        return document

    def _refuse_off_contract(self, fragments: list[tuple[Any, str, str]], what: str) -> None:
        """Raise :class:`OffContract` if any ``(value, schema pointer, root)`` breaks the contract.

        The verdict is remembered by the sha256 of the fragments themselves, so
        an unchanged file is validated once per process, not once per read --
        and what is hashed is what was validated, never a second read of a file
        that may have changed in between (#195).
        """
        if self.contract is None:
            from rubricator.schema.source import SchemaSource

            contract = SchemaSource.vendored()
        else:
            contract = self.contract
        _, verdicts = self._verdicts.setdefault(id(contract), (contract, {}))
        canonical = json.dumps(
            fragments, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode(_ENCODING)
        digest = f"{what}:{hashlib.sha256(canonical).hexdigest()}"
        if digest not in verdicts:
            lines = [
                line
                for value, pointer, root in fragments
                for line in contract.refusals(value, pointer=pointer, root=root)
            ]
            verdicts[digest] = (
                f"this {what} merges, but breaks the {contract.origin} comparanda schema: "
                + "; ".join(lines)
                + ". Repair or remove the file."
                if lines
                else None
            )
        if verdicts[digest] is not None:
            raise OffContract(verdicts[digest])

    # -- repair -------------------------------------------------------------

    def repair_contribution(
        self, analysis_id: str, contributor_id: str, *, apply: bool = False
    ) -> dict[str, Any]:
        """Drop exactly the keys the contract refuses from one contributor's own file (#166).

        A file the contract refuses is left out of every read, and its contributor
        cannot write until it is repaired (#156). The realistic case is a file from
        a build before #155, an author record carrying an ``email``, say. This drops
        the keys a closed object in the file does not allow -- nothing else, and
        no other file -- and says which.

        A dry run unless ``apply``. Even then it writes only when what remains
        fits the contract: a refusal it cannot repair by dropping a key (a wrong
        type, a key refused inside an ``anyOf``) is named in ``remaining`` and
        left for a person, so a repair never writes a file that is still refused.
        """
        import copy

        from rubricator.schema.source import SchemaSource

        self._require(analysis_id)
        key = self.contribution_key(analysis_id, contributor_id)
        if key not in self.blobs:
            raise KeyError(
                f'contributor "{contributor_id}" has no file in analysis "{analysis_id}"; '
                f"contributors here: {', '.join(self._contributor_ids(analysis_id)) or 'none'}."
            )
        document = self._read(key)
        if not isinstance(document, dict):
            raise ValueError(f"{key} is not a JSON object, so there are no keys to drop. Remove the file.")
        contract = self.contract if self.contract is not None else SchemaSource.vendored()
        repaired = copy.deepcopy(document)
        dropped: list[str] = []
        fragments = (("authors", "/properties/authors"), ("cells", "/properties/cells"))
        # Repeat: a closed object can sit inside one whose unknown key hid it.
        for _ in range(16):
            found = [
                (field, path, extra)
                for field, pointer in fragments
                for path, extra in contract.unknown_keys(repaired.get(field, []), pointer=pointer)
            ]
            if not found:
                break
            for field, path, extra in found:
                target: Any = repaired[field]
                for step in path:
                    target = target[step]
                del target[extra]
                dropped.append(f"$.{field}" + "".join(
                    f"[{p}]" if isinstance(p, int) else f".{p}" for p in path) + f".{extra}")
        remaining = [
            line
            for field, pointer in fragments
            for line in contract.refusals(repaired.get(field, []), pointer=pointer, root=f"$.{field}")
        ]
        written = bool(apply and dropped and not remaining)
        if written:
            self._write(key, repaired)
        verb = "dropped" if written else "would drop"
        return {
            "file": key,
            "dropped": dropped,
            "remaining": remaining,
            "written": written,
            "summary": (
                (f"{verb} {len(dropped)} key(s) from {key}" if dropped else f"nothing to drop in {key}")
                + (f"; {len(remaining)} refusal(s) a dropped key cannot fix, so nothing was written"
                   if remaining else "")
                + ("; pass --apply to write it" if dropped and not apply and not remaining else "")
            ),
        }

    # -- writing ------------------------------------------------------------

    # Ids are checked on the write path only. A read lists the keys that exist
    # and must be able to read them all back -- a stray file in a shared
    # repository must not make the whole analysis unreadable.
    #
    # A contribution or a rendition needs a live analysis: writing one to an
    # expired analysis would re-date it and bring back a record the window had
    # already ended. A frame written over an expired analysis starts afresh,
    # which is what reopening an expired id means.

    def put_frame(self, analysis_id: str, frame: dict[str, Any]) -> None:
        check_id(analysis_id)
        if self.expired(analysis_id):
            self._purge(analysis_id)
        self._write(self.frame_key(analysis_id), frame)

    def put_contribution(
        self, analysis_id: str, contributor_id: str, contribution: dict[str, Any]
    ) -> None:
        check_id(analysis_id)
        check_id(contributor_id)
        self._require(analysis_id)
        self._write(self.contribution_key(analysis_id, contributor_id), contribution)

    def put_rendition(self, analysis_id: str, rendition: dict[str, Any]) -> None:
        check_id(analysis_id)
        check_id(rendition["id"])
        self._require(analysis_id)
        self._write(self.rendition_key(analysis_id, rendition["id"]), rendition)

    def corpus_records(self, analysis_id: str) -> dict[str, dict[str, Any]]:
        """Every corpus record, by rendition id and then by record name.

        A file that does not parse is kept as ``{"unreadable": True}`` rather than
        skipped: for the agent-produced marker, presence is the fact, and a damaged
        marker must still mark. A rendition that says ``agentProduced`` itself (an
        imported document's, schema version 4) holds the marker too.
        """
        self._require(analysis_id)
        prefix = f"analyses/{analysis_id}/corpus/"
        records: dict[str, dict[str, Any]] = {}
        for key in sorted(k for k in self._keys(prefix) if k.endswith(".json")):
            rendition_id, _, name = key[len(prefix):-len(".json")].partition("/")
            try:
                record = self._read(key)
            except (ValueError, UnicodeDecodeError):
                record = None
            if not isinstance(record, dict):
                record = {"unreadable": True}
            records.setdefault(rendition_id, {})[name] = record
        for rendition_id, reasons in self._declared_agent_produced(analysis_id).items():
            records.setdefault(rendition_id, {}).setdefault(
                self.AGENT_PRODUCED, {"renditionId": rendition_id, "reasons": reasons})
        return records

    def _declared_agent_produced(self, analysis_id: str) -> dict[str, list[str]]:
        """:func:`_declared_markers` over the frame's renditions and every rendition file."""
        def renditions():
            prefix = f"analyses/{analysis_id}/renditions/"
            for key in (self.frame_key(analysis_id), *sorted(self._keys(prefix))):
                try:
                    document = self._read(key)
                except (ValueError, UnicodeDecodeError, KeyError):
                    continue  # an unreadable file is reported by the reads that need it
                if key.startswith(prefix):
                    yield document
                else:
                    yield from _renditions_of(document)

        return _declared_markers(renditions())

    def _project_markers(
        self, analysis_id: str, document: dict[str, Any], *, frame: Any, renditions: Iterable[Any]
    ) -> dict[str, Any]:
        """Write each marker onto its rendition in a merged read (schema version 4, #200).

        ``frame`` and ``renditions`` are what the merge already loaded, so no rendition file
        is read twice (they hold full document text, #342); only the marker files are read
        here. The files stay the record: nothing here is written back.
        """
        marked = _declared_markers((*_renditions_of(frame), *renditions))
        prefix, suffix = f"analyses/{analysis_id}/corpus/", f"/{self.AGENT_PRODUCED}.json"
        for key in self._keys(prefix):
            rendition_id = key[len(prefix):-len(suffix)]
            if not key.endswith(suffix) or "/" in rendition_id:
                continue
            try:
                record = self._read(key)
            except (ValueError, UnicodeDecodeError):
                record = None  # a damaged marker file still marks
            marked[rendition_id] = _reasons(record)
        if not marked:
            return document

        def _marked(rendition: Any) -> Any:
            if not isinstance(rendition, dict) or rendition.get("id") not in marked:
                return rendition
            return {**rendition, "agentProduced": {"reasons": marked[rendition["id"]]}}

        document["renditions"] = [_marked(r) for r in document.get("renditions", [])]
        return document

    def corpus_record_ids(self, analysis_id: str, record: str) -> set[str]:
        """The renditions holding a ``record``: its file, found by key, or the rendition's own field."""
        self._require(analysis_id)
        prefix, suffix = f"analyses/{analysis_id}/corpus/", f"/{record}.json"
        found = {
            k[len(prefix):-len(suffix)] for k in self._keys(prefix)
            if k.endswith(suffix) and "/" not in k[len(prefix):-len(suffix)]
        }
        if record == self.AGENT_PRODUCED:
            found |= set(self._declared_agent_produced(analysis_id))
        return found

    def put_corpus_record(
        self, analysis_id: str, rendition_id: str, record: str, document: dict[str, Any]
    ) -> None:
        check_id(analysis_id)
        check_id(rendition_id)
        check_id(record)
        self._require(analysis_id)
        self._write(self.corpus_key(analysis_id, rendition_id, record), document)

    def alternative_provenance(self, analysis_id: str) -> dict[str, dict[str, Any]]:
        """Where each alternative came from, by alternative id: ``{source, evidence}`` (#274).

        A side record beside the frame, because comparanda v1's closed
        ``Alternative`` has no slot for it. Empty when none was stated. A file
        that cannot be read reads as empty: it only informs a flag, and
        ``alternatives_set`` writes it afresh.
        """
        self._require(analysis_id)
        try:
            record = self._read(self.alternative_provenance_key(analysis_id))
        except (KeyError, ValueError, UnicodeDecodeError):
            return {}
        return {k: dict(v) for k, v in record.items() if isinstance(v, dict)} if isinstance(record, dict) else {}

    def put_alternative_provenance(self, analysis_id: str, provenance: dict[str, dict[str, Any]]) -> None:
        check_id(analysis_id)
        self._require(analysis_id)
        self._write(self.alternative_provenance_key(analysis_id), provenance)

    def _confirmation_keys(self, analysis_id: str) -> list[str]:
        prefix = f"analyses/{analysis_id}/confirmations/"
        return sorted(k for k in self._keys(prefix) if k.endswith(".json"))

    def confirmations(self, analysis_id: str) -> list[dict[str, Any]]:
        """The step-4 records (ADR-0005), in write order; empty when none was given.

        A record file that cannot be read comes back as
        ``{"decision": "unreadable", "key": ...}`` rather than raising or being
        skipped: skipping one could drop a ``revise`` and reopen the gate, and
        raising would lock the analysis on one bad file. The gate reads an
        unreadable record as closing everything until it is repaired.
        """
        self._require(analysis_id)
        records: list[dict[str, Any]] = []
        for key in self._confirmation_keys(analysis_id):
            try:
                record = self._read(key)
            except (KeyError, UnicodeDecodeError, ValueError):
                record = None
            if not isinstance(record, dict):
                record = {"decision": "unreadable", "key": key}
            # The sequence travels with the record, so a reader can see two
            # branches' writes that share one (the store does not judge them).
            records.append({**record, "_sequence": _sequence_of(key)})
        return records

    def add_confirmation(self, analysis_id: str, record: dict[str, Any]) -> None:
        """Write one record as its own file: never a shared file two branches append to."""
        check_id(analysis_id)
        self._require(analysis_id)
        payload = json.dumps(record, sort_keys=True, ensure_ascii=False).encode(_ENCODING)
        # One past the highest, never a count: a count repeats once any record
        # is removed, and a repeated sequence lets a later write sort earlier.
        sequence = max(
            (_sequence_of(k) for k in self._confirmation_keys(analysis_id)), default=0
        ) + 1
        name = f"{sequence:06d}-{hashlib.sha256(payload).hexdigest()[:12]}"
        self._write(self.confirmation_key(analysis_id, name), record)

    def clear_confirmations(self, analysis_id: str) -> None:
        """Remove every record: a new analysis inherits no gate from a leftover file."""
        for key in self._confirmation_keys(analysis_id):
            del self.blobs[key]
            for stamp in self._keys(self.stamp_prefix(key)):
                del self.blobs[stamp]

    def exists(self, analysis_id: str) -> bool:
        """Whether a live analysis is here. An expired one is deleted and is not."""
        return self._live(analysis_id)

    # -- bytes --------------------------------------------------------------

    def _keys(self, prefix: str) -> list[str]:
        """Every key under ``prefix``, as a list a caller may delete from while looping.

        Asks the bytes store for just that prefix when it offers ``keys_under``
        (the filesystem store does, by listing one directory), and walks every
        key otherwise. The working store holds a month of every analysis, so a
        read or write of one analysis must not cost a walk of all of them (#146).
        """
        under = getattr(self.blobs, "keys_under", None)
        keys = under(prefix) if callable(under) else self.blobs
        return [k for k in keys if k.startswith(prefix)]

    def _read(self, key: str) -> dict[str, Any]:
        try:
            raw = self.blobs[key]
        except KeyError:
            raise KeyError(
                f"nothing stored at {key!r}. Either the analysis does not exist, or this store "
                "is rooted somewhere else than the one that wrote it."
            ) from None
        return json.loads(raw.decode(_ENCODING))

    def _write(self, key: str, document: dict[str, Any]) -> None:
        # Sorted keys and a trailing newline, because these files are diffed by
        # people and merged by git: a re-serialisation that reorders keys shows
        # up as a whole-file change and buries the one line that moved.
        # allow_nan=False: NaN and Infinity are not JSON, and a file holding them
        # is refused by every strict parser that reads the store after us.
        payload = json.dumps(
            document, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False
        ) + "\n"
        self.blobs[key] = payload.encode(_ENCODING)
        prefix = self.stamp_prefix(key)
        stamp = prefix + _stamp_name(self.now())
        self.blobs[stamp] = b""
        for old in [k for k in self._keys(prefix) if k != stamp]:
            del self.blobs[old]
