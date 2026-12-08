"""The lexical counter-retrieval probe behind ``counter_evidence_missed@k`` (#89): no model, no embeddings.

A :data:`~rubricator.evaluation.citations.CounterProbe` retrieves a second time with a query built
*against* the direction a claim asserts. The default one here is as plain as ``corpus_search``:

- the retrieval unit is the **sentence** of a fixture source, not a chunk, so a contradiction next to
  the sentence a cell quotes stays a passage of its own. Headings are not statements and are left out,
  as is a source that is not UTF-8 text;
- each sentence of the claim is searched on its own, and the results are taken in turn. The query is
  its content terms (negation cues taken out), and sentences of the **opposite polarity** come first:
  "against the asserted direction" is the order, because bag-of-words scoring alone prefers the
  sentence that restates the claim;
- a sentence is a candidate only when it shares at least :data:`MIN_TOPIC_TERMS` of those content terms,
  so a bare "not" about something else is never retrieved;
- within each polarity the ranking is ``corpus_search``'s BM25, ties by source name then position.

:func:`is_cited` says whether a retrieved passage is one the cell already cites.

Lexical, so it has the limits of the tokenizer and of the cue list, and they all read as "nothing
found": no stemming, no antonyms, English negation only, and polarity counted over a whole sentence
("supports SSO, not SAML" reads as negated). A retrieval model can replace it through the same
``probe`` argument.

>>> from types import SimpleNamespace
>>> fx = SimpleNamespace(sources={"a.txt": b"Alpha supports SSO. Alpha does not support SSO on the free plan. Beta is not fast."})
>>> lexical_counter_probe(fx, "Alpha supports SSO", 1)
['Alpha does not support SSO on the free plan.']
"""

from __future__ import annotations

import re
from itertools import zip_longest
from typing import Sequence

from rubricator.lexical import contains_phrase, terms, tokens
from rubricator.tools.citations import NEGATION_CUES, is_negated
from rubricator.tools.search import rank_spans

__all__ = ["CITED_COVERAGE", "MIN_TOPIC_TERMS", "is_cited", "lexical_counter_probe", "sentences", "uncited"]

#: Content terms of the claim a sentence must share to be about the same thing (fewer if the claim has fewer).
MIN_TOPIC_TERMS = 2
#: The share of a sentence's words a quote inside it must hold for the sentence to count as cited.
CITED_COVERAGE = 0.5

# A list marker starts a new sentence and is not part of it.
_MARKERS = re.compile(r"(?m)^[ \t]*(?:[-*+]|\d+[.)])[ \t]+")
_HEADINGS = re.compile(r"(?m)^[ \t]*#.*$")
# End punctuation (not after a common abbreviation), also inside closing quotes; ideographic stops
# need no space; a blank line or a table row. A single newline is a hard wrap and joins.
_BREAKS = re.compile(
    r"""(?<=[.!?\u2026])(?<!\bInc\.)(?<!\bLtd\.)(?<!\bCo\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bvs\.)(?<!\bDr\.)\s+"""
    r"""|(?<=[.!?]["'\u201d\u2019)])\s+|(?<=[\u3002\uff01\uff1f])|\n\s*\n|\n(?=\s*\|)"""
)
_INTERJECTION = re.compile(r"^\s*(?:no|yes),\s*", re.IGNORECASE)


def sentences(text: str) -> list[str]:
    """The sentences, list items and table rows of ``text``, whitespace collapsed; headings dropped.

    >>> sentences("# Notes\\n\\nAcme Inc. made it. The lid is\\nhinged.\\n1. no timer")
    ['Acme Inc. made it.', 'The lid is hinged.', 'no timer']
    """
    text = _MARKERS.sub("\n\n", _HEADINGS.sub("\n\n", text))
    return [s for part in _BREAKS.split(text) if (s := " ".join(part.split()))]


def is_cited(passage: str, quotes: Sequence[str]) -> bool:
    """Whether every sentence of ``passage`` is one the ``quotes`` already show.

    A sentence is shown when a sentence of a quote lies inside it and holds at least
    :data:`CITED_COVERAGE` of its words. So a one-word quote does not cite the sentence around it,
    and a narrower quote ("... for guests") does not cite the broader statement it begins with.

    >>> is_cited("Gamma was retired in 2025.", ["Gamma was retired"])
    True
    >>> is_cited("Alpha does not support SSO.", ["SSO"]), is_cited("Alpha has no SSO.", ["Alpha has no SSO for guests"])
    (False, False)
    """
    return not uncited(passage, quotes)


def uncited(passage: str, quotes: Sequence[str]) -> str:
    """The sentences of ``passage`` the ``quotes`` do not show (see :func:`is_cited`), joined.

    A retrieved chunk can hold a sentence the cell cites beside one it does not; only the
    second can be a contradiction the cell missed.

    >>> uncited("Gamma was retired. Beta ships monthly.", ["Gamma was retired"])
    'Beta ships monthly.'
    >>> uncited("# Plans\\n- Beta ships monthly.", ["Gamma was retired"])
    '# Plans\\n- Beta ships monthly.'
    """
    shown = [q for quote in quotes for q in sentences(quote)]
    parts = sentences(passage)
    kept = [s for s in parts
            if not any(contains_phrase(s, q) and len(tokens(q)) >= CITED_COVERAGE * len(tokens(s)) for q in shown)]
    # nothing cited: the passage as retrieved, headings and list markers included
    return passage if len(kept) == len(parts) else " ".join(kept)


def _against(claim: str, spans, names: set[str]) -> list[str]:
    """The sentences found for one sentence of a claim, opposite polarity first."""
    content = " ".join(
        w for w in claim.split() if w.strip(".,;:!?\"'()").casefold().replace("\u2019", "'") not in NEGATION_CUES
    )
    topic = set(terms(content))
    if not topic:
        return []
    need = min(MIN_TOPIC_TERMS, len(topic))
    by_place = {(name, position): (words, text) for name, position, _, words, text in spans}
    found = []
    for _, name, position, _ in rank_spans(" ".join(sorted(topic)), spans, chosen=names, required=()):
        words, text = by_place[name, position]
        if len(topic & set(words)) >= need and text not in found:
            found.append(text)
    negated = is_negated(_INTERJECTION.sub("", claim))
    # Stable: the BM25 order holds within each polarity.
    return sorted(found, key=lambda text: is_negated(_INTERJECTION.sub("", text)) == negated)


def lexical_counter_probe(fixture, claim: str, k: int) -> list[str]:
    """At most ``k`` sentences of ``fixture``'s sources, found with queries built against ``claim``."""
    spans = []
    for name in sorted(fixture.sources):
        try:
            text = fixture.sources[name].decode("utf-8")
        except UnicodeDecodeError:
            continue
        spans += [(name, i, i + 1, terms(s), s) for i, s in enumerate(sentences(text))]
    per_sentence = [_against(s, spans, set(fixture.sources)) for s in sentences(claim)]
    taken = [text for turn in zip_longest(*per_sentence) for text in turn if text is not None]
    return list(dict.fromkeys(taken))[:max(k, 0)]
