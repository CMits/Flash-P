"""
Quote check — is the sentence the literature reviewer saw really in the cited paper?

Step 1 confirms each edge's sign and each test's direction from a WebSearch snippet and
copies that snippet's sentence into the record (``qt``). Co-mention grounding
(``sentence.best_support``) only asks whether *some* sentence names both entities; this
asks whether *the* sentence the direction came from is there. When it is, the direction
check runs on that sentence, so the direction is grounded to what the reviewer saw.

Information only, like ``direction_ok``: the outcome never changes a claim's status.

Three outcomes (spec amendment, Plan 3 option 2):

    found         every fragment of the quote is in the abstract or open full text
    absent        full text was retrieved and the quote is not in it — strong evidence
                  the quote is misremembered or from another paper
    unverifiable  only the abstract was retrieved and the quote is not in it; it may sit
                  in the paywalled body, so no judgement either way

Matching is ``ground.ground()``'s: typography-tolerant (case, whitespace, quotes,
dashes, accents), never wording-tolerant. A near match is deliberately not accepted:
"increased" and "decreased" differ by a few characters, so a fuzzy match can pass a
quote whose meaning is reversed — the worst failure for a direction check.
"""

from __future__ import annotations

import re
from typing import List, NamedTuple, Optional

from .ground import MIN_QUOTE_CHARS, ground, norm
from .sentence import _cue_sign

__all__ = ["FOUND", "ABSENT", "UNVERIFIABLE", "QuoteCheck", "split_fragments",
           "check_quote", "check_quote_on_record"]

FOUND = "found"
ABSENT = "absent"
UNVERIFIABLE = "unverifiable"

# A search snippet elides text with "…", "..." or "[...]"; each piece between them must
# be found on its own.
_ELLIPSIS = re.compile(r"\s*(?:\[\s*(?:…|\.{3})\s*\]|…|\.{3})\s*")


class QuoteCheck(NamedTuple):
    outcome: str                  # FOUND | ABSENT | UNVERIFIABLE | "" (no quote)
    text: str = ""                # the source's own characters, fragments joined by " … "
    locator: str = ""             # locator of the first fragment
    direction_ok: Optional[bool] = None
    note: str = ""


def split_fragments(quote: str) -> List[str]:
    """The quote's pieces between ellipses, stripped, empties dropped."""
    return [f.strip() for f in _ELLIPSIS.split(quote or "") if f.strip()]


def check_quote(quote: str, abstract: str, fulltext: str = "", sign: int = 0,
                title: str = "") -> QuoteCheck:
    """Look the quote up in the paper's text. ``sign`` is the claim's direction
    (+1 / -1 / 0), checked against the cue words of the text actually found."""
    if not (quote or "").strip():
        return QuoteCheck("")
    # A fragment shorter than MIN_QUOTE_CHARS is too generic to prove anything, so it is
    # neither required nor allowed to decide the outcome.
    frags = [f for f in split_fragments(quote) if len(norm(f)) >= MIN_QUOTE_CHARS]
    if not frags:
        return QuoteCheck(UNVERIFIABLE,
                          note=f"quote too short to check (< {MIN_QUOTE_CHARS} characters "
                               f"per fragment)")

    hits = [ground(f, abstract or "", fulltext or "") for f in frags]
    if all(hits):
        text = " … ".join(h.text for h in hits)
        cue = _cue_sign(norm(text))
        ok = (sign == 0) or (cue == 0) or (cue == sign)
        return QuoteCheck(FOUND, text=text, locator=hits[0].locator, direction_ok=ok)
    # A full article title is an exact source record, distinguish it from an abstract sentence.
    if title and len(frags) == 1 and norm(frags[0]).rstrip(".") == norm(title).rstrip("."):
        cue = _cue_sign(norm(title))
        return QuoteCheck(FOUND, text=title, locator="title",
                          direction_ok=(sign == 0 or cue == 0 or cue == sign),
                          note="exact article title; interpret with the abstract")
    if fulltext:
        return QuoteCheck(ABSENT, note="not in the abstract or the open-access full text")
    return QuoteCheck(UNVERIFIABLE,
                      note="not in the abstract; no open-access full text to check")


def check_quote_on_record(quote: str, doi: str, sign: int, store, cfg) -> QuoteCheck:
    """``check_quote`` against the paper the record cites, read from the cache.

    Co-mention grounding stops climbing its retrieval ladder as soon as the abstract
    carries the claim, so the full text may not have been fetched yet; it is fetched
    here (open access only, and never offline) when the abstract lacks the quote.
    """
    if not (quote or "").strip():
        return QuoteCheck("")
    if not doi:
        return QuoteCheck(UNVERIFIABLE, note="no DOI on record")
    paper = store.get(doi)
    if paper is None:
        return QuoteCheck(UNVERIFIABLE, note=f"cited paper {doi} not retrieved")

    abstract = paper.get("abstract") or ""
    fulltext = paper.get("fulltext") or store.get_fulltext(doi)
    first = check_quote(quote, abstract, fulltext, sign, paper.get("title", ""))
    if first.outcome != UNVERIFIABLE or fulltext or first.note.startswith("quote too short"):
        return first

    from .resolve import _attach_fulltext       # lazy: resolve is the heavier module
    _attach_fulltext(paper, store, cfg, [])
    if paper.get("fulltext"):
        return check_quote(quote, abstract, paper["fulltext"], sign, paper.get("title", ""))
    return first
