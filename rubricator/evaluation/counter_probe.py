"""The lexical counter-retrieval probe behind ``counter_evidence_missed@k`` (#89): no model, no embeddings.

A :data:`~rubricator.evaluation.citations.CounterProbe` retrieves a second time with a query built
*against* the direction a claim asserts. The default one here is as plain as ``corpus_search``:

- the retrieval unit is the **sentence** of a fixture source, not a chunk. The metric treats a passage
  holding a cited quote as already cited, so a wider unit would hide a contradiction that sits next
  to the very sentence the cell quotes;
- the query is the claim's content terms (negation cues taken out), and sentences of the **opposite
  polarity** to the claim come first: "against the asserted direction" is the order, because bag-of-words
  scoring alone prefers the sentence that restates the claim;
- a sentence is a candidate only when it shares at least :data:`MIN_TOPIC_TERMS` of those content terms,
  so a bare "not" about something else is never retrieved;
- within each polarity the ranking is ``corpus_search``'s BM25, ties by source name then position.

Lexical, so it has the limits of the tokenizer: no stemming, no antonyms ("retired" against
"supported" is not found by direction, only by shared topic words). A retrieval model can replace it
through the same ``probe`` argument.

>>> from types import SimpleNamespace
>>> fx = SimpleNamespace(sources={"a.txt": b"Alpha supports SSO. Alpha does not support SSO on the free plan. Beta is not fast."})
>>> lexical_counter_probe(fx, "Alpha supports SSO", 1)
['Alpha does not support SSO on the free plan.']
"""

from __future__ import annotations

import re

from rubricator.lexical import terms
from rubricator.tools.citations import NEGATION_CUES, is_negated
from rubricator.tools.search import rank_spans

__all__ = ["MIN_TOPIC_TERMS", "lexical_counter_probe", "sentences"]

#: Content terms of the claim a sentence must share to be about the same thing (fewer if the claim has fewer).
MIN_TOPIC_TERMS = 2

# End punctuation, a blank line, or a new list item, table row or heading. A single newline is a
# hard wrap and joins.
_BREAKS = re.compile(r"(?<=[.!?])\s+|\n\s*\n|\n(?=\s*(?:[-*|#]|\d+\.\s))")


def sentences(text: str) -> list[str]:
    """The sentences, list items and table rows of ``text``, whitespace collapsed.

    >>> sentences("# Notes\\n\\nThe lid is\\nhinged. It locks.\\n- no timer")
    ['# Notes', 'The lid is hinged.', 'It locks.', '- no timer']
    """
    return [s for part in _BREAKS.split(text) if (s := " ".join(part.split()))]


def lexical_counter_probe(fixture, claim: str, k: int) -> list[str]:
    """At most ``k`` sentences of ``fixture``'s sources, found with a query built against ``claim``."""
    cue_terms = {t for cue in NEGATION_CUES for t in terms(cue)}
    topic = set(terms(claim)) - cue_terms
    if not topic:
        return []
    need = min(MIN_TOPIC_TERMS, len(topic))
    spans = []
    for name in sorted(fixture.sources):
        for position, sentence in enumerate(sentences(fixture.sources[name].decode("utf-8", errors="replace"))):
            spans.append((name, position, position + 1, terms(sentence), sentence))
    by_place = {(name, position): (words, text) for name, position, _, words, text in spans}
    found = []
    for _, name, position, _ in rank_spans(" ".join(sorted(topic)), spans, chosen=set(fixture.sources), required=()):
        words, text = by_place[name, position]
        if len(topic & set(words)) >= need and text not in found:
            found.append(text)
    negated = is_negated(claim)
    found.sort(key=lambda text: is_negated(text) == negated)  # stable: BM25 order within each polarity
    return found[:max(k, 0)]
