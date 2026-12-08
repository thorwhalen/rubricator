"""Deterministic citation checking.

The product's whole claim is that its citations can be checked. This module is
where that claim becomes mechanical rather than aspirational -- and it is
deliberately *not* a judge.

**What this does.** Given a claimed quote and the source text it points at, it
decides whether the quote is actually there, under progressively more forgiving
notions of "there": exact, whitespace-normalised, punctuation-and-case
normalised, and finally a token-overlap score that catches a quote reassembled
from adjacent sentences.

**What this deliberately does not do.** It does not decide whether the quote
*supports the claim*. That is a judgement, it needs a model, and ADR-0003
forbids a tool from calling one. Semantic faithfulness belongs in the evaluation
suite (ADR-0008) as an explicit LLM-judge, run at test time where a key exists.
Conflating the two would put a model call in the tool layer and break the
connector runtime, where there is no key at all.

The distinction matters for a second reason: a deterministic check that a quote
exists is *evidence a reader can re-run*. A model's opinion that a quote supports
a claim is another assertion needing its own justification.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Iterable, Literal, Mapping, Sequence

__all__ = [
    "report_citations",
    "CitationCheck",
    "CitationVerdict",
    "VERDICTS_FOUND",
    "normalise_for_match",
    "check_citation",
    "check_citations",
    "SCALE_WORDS",
    "UNITS",
    "numeric_claims",
    "NEGATION_CUES",
    "polarity_mismatch",
    "is_negated",
]

#: The one verdict vocabulary, ADR-0014's, matching the companion repository's
#: `CitationVerdict` exactly.
#:
#: Three spellings were live at once: this module's, ADR-0014's, and comparanda's.
#: ADR-0014 is the accepted decision, so the other two came to it. What this
#: module used to publish -- ``verified`` / ``partial`` / ``not-found`` /
#: ``empty`` -- was pinned green by doctests under ``--doctest-modules``, so CI
#: was actively enforcing the wrong contract across the boundary.
#:
#: ``exact``         verbatim, after whitespace normalisation only.
#: ``normalised``    found once punctuation and case are folded.
#: ``fuzzy``         enough tokens appear in order to clear the threshold.
#: ``moved``         found, and the source has changed since it was ingested --
#:                   the anchor needs re-recording, but the quote is real.
#: ``stale``         the citation no longer resolves. **Read as "this citation
#:                   does not work any more", not strictly as "the document
#:                   changed and the quote is gone"**: this function compares a
#:                   quote against the text it is given and cannot always know
#:                   why the quote is absent. The actionable fact for a reader is
#:                   the same either way, and inventing a seventh verdict for
#:                   "absent, cause unknown" would split a distinction nobody can
#:                   act on differently.
#: ``unresolvable``  nothing could be checked -- no target, or an empty quote,
#:                   which is not a citation at all.
#: ``unchecked``     no check has run. Never returned by this function; it is the
#:                   value a stored reference carries before one does.
CitationVerdict = Literal[
    "exact", "normalised", "fuzzy", "moved", "stale", "unresolvable", "unchecked"
]

#: Verdicts under which the quoted text was actually located.
VERDICTS_FOUND: frozenset[str] = frozenset({"exact", "normalised", "fuzzy", "moved"})

#: Verdicts that count toward ADR-0008's ``quote_verbatim_rate`` release gate.
#: Both mean the quote is *there*; they differ only in how much punctuation had
#: to be forgiven, which is not a difference a reader acts on.
VERDICTS_VERBATIM: frozenset[str] = frozenset({"exact", "normalised"})

#: Fraction of the quote's tokens that must appear, in order, in the source for
#: a `fuzzy` verdict. Chosen to be forgiving enough to catch a quote whose
#: whitespace or ellipsis was mangled, and strict enough that an unrelated
#: sentence does not clear it. It is a threshold, not a finding -- the
#: evaluation suite is what calibrates it against a real corpus.
DEFAULT_PARTIAL_THRESHOLD = 0.85

_WHITESPACE = re.compile(r"\s+")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)


def normalise_for_match(text: str, *, fold_punctuation: bool = False) -> str:
    """Normalise text for comparison, reproducibly.

    Unicode NFKC first, so that a typographic quote in the source and a straight
    quote in the citation are the same character; then whitespace collapsed,
    because a quote lifted from a PDF carries line breaks the original does not.

    ``fold_punctuation`` additionally strips punctuation and case. That is the
    most forgiving comparison offered, and it is still deterministic.

    >>> normalise_for_match("The  quick\\n brown fox")
    'The quick brown fox'
    >>> normalise_for_match('He said "hello".', fold_punctuation=True)
    'he said hello'
    """
    out = unicodedata.normalize("NFKC", text)
    out = _WHITESPACE.sub(" ", out).strip()
    if fold_punctuation:
        out = _PUNCT.sub("", out).lower()
        out = _WHITESPACE.sub(" ", out).strip()
    return out


def _tokens(text: str) -> list[str]:
    return normalise_for_match(text, fold_punctuation=True).split()


def _ordered_overlap(quote_tokens: Sequence[str], source_tokens: Sequence[str]) -> float:
    """Fraction of the quote's tokens found in the source, in order.

    A greedy forward scan: each quote token is matched against the source from
    where the previous match ended. Order matters, so a bag of the right words in
    the wrong order does not score well -- which is the point, since a
    citation is a claim about a contiguous span.
    """
    if not quote_tokens:
        return 0.0
    matched = 0
    cursor = 0
    for token in quote_tokens:
        try:
            cursor = source_tokens.index(token, cursor) + 1
            matched += 1
        except ValueError:
            continue
    return matched / len(quote_tokens)


@dataclass(frozen=True)
class CitationCheck:
    """The result of checking one claimed quote against its source.

    ``status`` is the verdict; ``detail`` says which comparison produced it, so a
    reader can tell "found verbatim" from "found only after folding punctuation",
    which are different degrees of trustworthy.
    """

    status: CitationVerdict
    detail: str
    #: Character offsets of the match in the *normalised* source, when exact.
    span: tuple[int, int] | None = None
    #: Ordered-token overlap, always computed, so a caller can rank near misses.
    overlap: float = 0.0
    evidence_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        """The closed JSON shape the surface returns (ADR-0013: no tuples)."""
        return {
            "evidenceId": self.evidence_id,
            "status": self.status,
            "detail": self.detail,
            "span": None if self.span is None else {"start": self.span[0], "end": self.span[1]},
            "overlap": self.overlap,
        }

    @property
    def found(self) -> bool:
        """Whether the quote was located at all, at any strictness."""
        return self.status in VERDICTS_FOUND

    @property
    def verbatim(self) -> bool:
        """Whether it counts toward ADR-0008's verbatim gate."""
        return self.status in VERDICTS_VERBATIM


def check_citation(
    quote: str,
    source: str,
    *,
    evidence_id: str | None = None,
    partial_threshold: float = DEFAULT_PARTIAL_THRESHOLD,
    source_changed: bool | None = None,
) -> CitationCheck:
    """Check whether ``quote`` occurs in ``source``.

    The ladder runs strictest first and stops at the first rung that succeeds, so
    the verdict always names the *strongest* sense in which the quote was found.
    See :data:`CitationVerdict` for what each one means.

    ``source_changed`` says whether the source has changed since it was ingested
    -- normally the answer to "does the original still hash to what the rendition
    recorded". It is a **separate axis from the ladder** and is passed in rather
    than guessed, because this function is given text and cannot know its
    history. When it is true, a located quote is ``moved`` rather than a ladder
    rung: the quote is real and its anchor needs re-recording, which is a
    different instruction to a reader than "found verbatim".

    An empty quote is ``unresolvable`` rather than silently passing, because
    "cited a span containing nothing" is exactly the failure this module exists
    to catch.

    >>> check_citation("brown fox", "The quick brown fox jumps").status
    'exact'
    >>> check_citation("Brown, fox!", "The quick brown fox jumps").status
    'normalised'
    >>> check_citation("nothing like this", "The quick brown fox").status
    'stale'
    >>> check_citation("", "anything").status
    'unresolvable'
    >>> check_citation("brown fox", "The quick brown fox", source_changed=True).status
    'moved'
    """
    if not quote.strip():
        return CitationCheck(
            "unresolvable", "the quote is empty, which is not a citation", evidence_id=evidence_id
        )

    n_quote = normalise_for_match(quote)
    n_source = normalise_for_match(source)

    index = n_source.find(n_quote)
    if index != -1:
        return CitationCheck(
            "moved" if source_changed else "exact",
            "found verbatim after whitespace normalisation"
            + (", but the source has changed since it was ingested" if source_changed else ""),
            span=(index, index + len(n_quote)),
            overlap=1.0,
            evidence_id=evidence_id,
        )

    f_quote = normalise_for_match(quote, fold_punctuation=True)
    f_source = normalise_for_match(source, fold_punctuation=True)
    f_index = f_source.find(f_quote)
    if f_index != -1:
        return CitationCheck(
            "moved" if source_changed else "normalised",
            "found after folding punctuation and case"
            + (", but the source has changed since it was ingested" if source_changed else ""),
            span=(f_index, f_index + len(f_quote)),
            overlap=1.0,
            evidence_id=evidence_id,
        )

    overlap = _ordered_overlap(_tokens(quote), _tokens(source))
    if overlap >= partial_threshold:
        return CitationCheck(
            "moved" if source_changed else "fuzzy",
            f"{overlap:.0%} of the quote's tokens appear in order, but not contiguously; "
            "the span may have been reassembled from separate passages",
            overlap=overlap,
            evidence_id=evidence_id,
        )

    return CitationCheck(
        "stale",
        f"the quote is not in this text; best ordered-token overlap was {overlap:.0%}"
        + (
            ". The source has changed since it was ingested"
            if source_changed
            else ". Whether the source changed since it was ingested is not known here"
        ),
        overlap=overlap,
        evidence_id=evidence_id,
    )


@dataclass(frozen=True)
class CitationReport:
    """Aggregate over a set of checks, with the counts a reviewer actually wants."""

    checks: tuple[CitationCheck, ...] = field(default_factory=tuple)

    @property
    def total(self) -> int:
        return len(self.checks)

    @property
    def exact(self) -> int:
        """Found verbatim, the strictest rung."""
        return sum(1 for c in self.checks if c.status == "exact")

    @property
    def verbatim(self) -> int:
        """Found verbatim *or* after folding punctuation and case."""
        return sum(1 for c in self.checks if c.verbatim)

    @property
    def failed(self) -> tuple[CitationCheck, ...]:
        """Checks that located nothing. These are the ones to look at."""
        return tuple(c for c in self.checks if not c.found)

    @property
    def verbatim_rate(self) -> float:
        """ADR-0008's ``quote_verbatim_rate``: the share found verbatim.

        Counts ``exact`` **and** ``normalised``, which is what ADR-0008 defines.
        It counted only the strictest rung until this was checked, so the gate
        was reading a narrower quantity than the one it is specified over --
        every quote whose punctuation had been folded scored as a miss.
        """
        return self.verbatim / self.total if self.total else 0.0

    @property
    def exact_rate(self) -> float:
        """The strictest rung alone. Reported beside the gate, never as it."""
        return self.exact / self.total if self.total else 0.0

    def as_dict(self) -> dict[str, Any]:
        """The closed JSON shape the surface returns, counts included."""
        return {
            "total": self.total,
            "exact": self.exact,
            "verbatim": self.verbatim,
            "failed": len(self.failed),
            "verbatimRate": self.verbatim_rate,
            "exactRate": self.exact_rate,
            "checks": [c.as_dict() for c in self.checks],
            "summary": self.summary(),
        }

    def summary(self) -> str:
        if not self.total:
            return "no citations to check"
        parts = [f"{self.total} citation(s)", f"{self.verbatim} verbatim"]
        weaker = self.total - self.verbatim - len(self.failed)
        if weaker:
            parts.append(f"{weaker} found only after normalisation")
        if self.failed:
            parts.append(f"{len(self.failed)} NOT FOUND")
        return ", ".join(parts)


def report_citations(
    pairs: Iterable[tuple[str, str]] | Iterable[tuple[str, str, str]],
    *,
    partial_threshold: float = DEFAULT_PARTIAL_THRESHOLD,
) -> CitationReport:
    """Check many citations, for a Python caller that wants the report object.

    Accepts ``(quote, source)`` or ``(evidence_id, quote, source)`` triples. The
    result preserves input order, because a report whose order depends on a set
    or a dict would not be byte-identical across runs -- and reproducibility is
    the property this whole module is for.

    >>> r = report_citations([("brown fox", "the quick brown fox"), ("zebra", "no")])
    >>> r.total, r.verbatim, len(r.failed)
    (2, 1, 1)
    >>> r.summary()
    '2 citation(s), 1 verbatim, 1 NOT FOUND'
    """
    checks: list[CitationCheck] = []
    for item in pairs:
        if len(item) == 3:
            evidence_id, quote, source = item
        else:
            evidence_id, (quote, source) = None, item  # type: ignore[misc]
        checks.append(
            check_citation(
                quote, source, evidence_id=evidence_id, partial_threshold=partial_threshold
            )
        )
    return CitationReport(tuple(checks))


def check_citations(citations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Check many claimed quotes against their sources, deterministically.

    The surface verb: ``citations`` is a list of ``{quote, source, evidenceId?}``
    rows -- objects rather than tuples, because the frozen surface (ADR-0013)
    admits no tuple shapes -- and the result is the closed report of
    :meth:`CitationReport.as_dict`, in input order.

    Stage 5 and 6 of ADR-0005. Needs no inference: it is string containment and
    ordered-token overlap over text the caller supplies. It never fetches a
    source; a caller that has not got the text has nothing to check yet.

    The fuzzy threshold is **not** an argument here. It is on
    :func:`report_citations` for the evaluation harness; a model that could set
    it to zero could grade a fabricated quote ``fuzzy`` on the one tool that is
    the product.

    >>> r = check_citations([{"quote": "brown fox", "source": "the quick brown fox"},
    ...                      {"evidenceId": "e2", "quote": "zebra", "source": "no"}])
    >>> r["total"], r["verbatim"], r["failed"], r["checks"][1]["evidenceId"]
    (2, 1, 1, 'e2')
    >>> r["summary"]
    '2 citation(s), 1 verbatim, 1 NOT FOUND'
    """
    return report_citations(
        [(c.get("evidenceId"), c["quote"], c["source"]) for c in citations]
    ).as_dict()


#: Scale words a number may carry (``1.5 million``), as multipliers. ``k`` only directly after the digits
#: (``5k``): a spaced ``5 k`` is not a scale. ``m`` is left out on purpose (metres, minutes).
SCALE_WORDS: dict[str, int] = {
    "thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12, "mn": 10**6, "bn": 10**9, "k": 10**3,
}

#: A number: an optional sign, thousands groups or plain digits, an optional fraction, an optional scale
#: word, an optional percent marker. Not one inside a word or a name (``COVID-19``, ``Q3``,
#: ``v1.2.3``), nor an ordinal (``1st``).
_NUMBER = re.compile(
    r"(?<![\w.])(?<!\w[-\u2212])([-\u2212]?)(\d{1,3}(?:,\d{3})+(?!\d)|\d+)(\.\d+)?"
    r"(?:\s?(thousand|million|billion|trillion|mn|bn)\b|(k)\b)?\s?(%|percent\b|per cent\b)?(?!\w)",
    re.IGNORECASE,
)


#: Units a number may carry, as ``name -> factor`` into the base unit of the unit's family (length in
#: metres, mass in grams, time in seconds, volume in litres), so ``5 km`` and ``5,000 m`` state the same
#: number. A bare ``s``, ``l`` or ``in`` is left out on purpose (plural suffix, a letter, a preposition).
#: Temperature is not here: it needs an offset, not a factor. The families share one value space, so
#: ``5 kg`` and ``5000 m`` collide: the value-only match :func:`numeric_claims` feeds already allows that
#: (``30 days`` against ``30 June``), narrowed here to numbers that carry a unit.
UNITS: dict[str, Decimal] = {
    **{k: Decimal(v) for k, v in {
        "mm": "0.001", "millimetre": "0.001", "millimetres": "0.001", "millimeter": "0.001", "millimeters": "0.001",
        "cm": "0.01", "centimetre": "0.01", "centimetres": "0.01", "centimeter": "0.01", "centimeters": "0.01",
        "m": "1", "metre": "1", "metres": "1", "meter": "1", "meters": "1",
        "km": "1000", "kilometre": "1000", "kilometres": "1000", "kilometer": "1000", "kilometers": "1000",
        "inch": "0.0254", "inches": "0.0254", "ft": "0.3048", "foot": "0.3048", "feet": "0.3048",
        "mile": "1609.344", "miles": "1609.344",
        "mg": "0.001", "g": "1", "kg": "1000", "kilogram": "1000", "kilograms": "1000",
        "tonne": "1000000", "tonnes": "1000000", "lb": "453.59237", "lbs": "453.59237", "oz": "28.349523125",
        "ms": "0.001", "sec": "1", "secs": "1", "second": "1", "seconds": "1",
        "min": "60", "mins": "60", "minute": "60", "minutes": "60",
        "h": "3600", "hr": "3600", "hrs": "3600", "hour": "3600", "hours": "3600",
        "day": "86400", "days": "86400", "week": "604800", "weeks": "604800",
        "ml": "0.001", "litre": "1", "litres": "1", "liter": "1", "liters": "1",
    }.items()},
}

#: A unit right after a number, longest names first so ``min`` is not read as ``m`` and ``in``.
_UNIT_AFTER = re.compile(
    r"\s?(" + "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True)) + r")\b(?![-\w])", re.IGNORECASE
)


def numeric_claims(
    text: str, *, units: Mapping[str, Decimal] | None = UNITS
) -> list[tuple[Decimal, bool]]:
    """The numbers ``text`` states, as ``(value, is_percent)``: separators and trailing zeros do not matter.

    ``30 June 2029`` states 30 and 2029; ``4.0`` is 4; ``1,200`` is 1200; ``-5`` is negative; ``12%``,
    ``12 percent`` and ``12 per cent`` are 12 as a percentage (not the bare 12). A scale word multiplies
    (:data:`SCALE_WORDS`): ``1.5 million`` is ``1,500,000``. A unit converts into its family's base unit
    (``units``, default :data:`UNITS`; ``None`` reads the bare number): ``5 km`` is ``5000`` (metres), so
    ``5,000 m`` supports it, and ``2 hours`` is ``7200`` (seconds). A number inside a word or name
    (``COVID-19``, ``Q3``), a version (``v1.2.3``) and an ordinal (``1st``) are not claims. Regex only, no model.

    >>> numeric_claims("grew 1,200 units, 4.0 stars and 12 percent")
    [(Decimal('1200'), False), (Decimal('4'), False), (Decimal('12'), True)]
    >>> numeric_claims("COVID-19 raised it by -5 points, the 1st time since Q3")
    [(Decimal('-5'), False)]
    >>> numeric_claims("1.5 million users, 2bn, 3k and 4 thousand") == [
    ...     (Decimal(v), False) for v in (1500000, 2000000000, 3000, 4000)]
    True
    >>> numeric_claims("5 km") == numeric_claims("5,000 m") == [(Decimal(5000), False)]
    True
    >>> numeric_claims("2 hours") == numeric_claims("120 minutes") == [(Decimal(7200), False)]
    True
    >>> numeric_claims("5 km", units=None)
    [(Decimal('5'), False)]
    """
    out = []
    for match in _NUMBER.finditer(text):
        sign, whole, frac, word, short, percent = match.groups(default="")
        value = Decimal(whole.replace(",", "") + frac)
        value = value * SCALE_WORDS.get((word or short).lower(), 1)
        if units and not percent and (unit := _UNIT_AFTER.match(text, match.end())):
            factor = units.get(unit.group(1).lower())
            value = value * factor if factor is not None else value
        value = Decimal(int(value)) if value == value.to_integral_value() else value.normalize()
        out.append((-value if sign else value, bool(percent)))
    return out


#: Words that flip a statement's polarity. Odd counts negate (``not unlikely`` is affirmative). A
#: lexical list, as the ladder is: antonym pairs (``retired`` / ``active``) are not here, and are the
#: checker's job, so this trap has false negatives by design and few false positives.
NEGATION_CUES: frozenset[str] = frozenset({
    "not", "no", "never", "none", "neither", "nor", "cannot", "without", "n't", "isn't", "aren't", "wasn't",
    "weren't", "doesn't", "don't", "didn't", "won't", "can't", "couldn't", "wouldn't", "shouldn't", "hasn't",
    "haven't", "hadn't", "lacks", "lack", "lacking", "absent",
})
_WORDS = re.compile(r"[^\W_]+(?:['\u2019][^\W_]+)?", re.UNICODE)
_SENTENCES = re.compile(r"(?<=[.!?])\s+|\n+")
#: Function words that carry no topic, so a shared ``the`` is not overlap.
_FUNCTION_WORDS: frozenset[str] = frozenset({
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being", "of", "to", "in", "on", "at", "by", "for",
    "and", "or", "it", "its", "this", "that", "these", "those", "as", "with", "has", "have", "had", "do", "does",
    "did", "will", "would", "can", "could", "should", "may", "might", "from", "than", "then", "so", "but",
})


def _tokens(text: str) -> list[str]:
    return [w.casefold().replace("\u2019", "'") for w in _WORDS.findall(text)]


def _topic_words(tokens: Iterable[str], cues: frozenset[str]) -> set[str]:
    """Content words, crudely stemmed (a trailing ``s``): ``supports`` and ``support`` are one word."""
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in tokens if w not in cues and w not in _FUNCTION_WORDS}


def _negated(tokens: Iterable[str], cues: frozenset[str]) -> bool:
    return sum(t in cues for t in tokens) % 2 == 1


def is_negated(text: str, *, cues: frozenset[str] = NEGATION_CUES) -> bool:
    """Whether ``text`` carries an odd number of negation ``cues``.

    >>> is_negated("Alpha doesn\u2019t support SSO"), is_negated("Alpha supports SSO")
    (True, False)
    """
    return _negated(_tokens(text), cues)


def polarity_mismatch(
    claim: str, passage: str, *, cues: frozenset[str] = NEGATION_CUES, min_overlap: float = 0.6,
) -> bool:
    """Whether a sentence of ``passage`` is about the same thing as ``claim`` and has the opposite polarity.

    The deterministic trap ADR-0008 item 4 names for the contradiction family: a verbatim span passes
    the ladder whatever it says, so a quote that says "Alpha does not support SSO" under a justification
    "Alpha supports SSO" is flagged here, without a model. A sentence is about the same thing when it
    holds ``min_overlap`` of the claim's content words (and at least two); polarity is the parity of the
    ``cues`` it carries. Lexical only: antonyms are missed, and a negation scoped to a clause the claim
    does not state can mislead, so this is a regression detector, not a verdict.

    >>> polarity_mismatch("Alpha supports SSO", "Alpha does not support SSO.")
    True
    >>> polarity_mismatch("Alpha supports SSO", "Alpha supports SSO and SCIM.")
    False
    >>> polarity_mismatch("Alpha does not support SSO", "Alpha supports SSO.")
    True
    >>> polarity_mismatch("Alpha supports SSO", "Beta does not ship monthly.")
    False
    """
    claim_tokens = _tokens(claim)
    topic = _topic_words(claim_tokens, cues)
    if len(topic) < 2:
        return False
    claim_negated = _negated(claim_tokens, cues)
    for sentence in _SENTENCES.split(passage):
        tokens = _tokens(sentence)
        shared = topic & _topic_words(tokens, cues)
        if len(shared) >= 2 and len(shared) / len(topic) >= min_overlap and _negated(tokens, cues) != claim_negated:
            return True
    return False
