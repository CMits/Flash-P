"""
FLASH-P provenance — verified DOIs, grounded quotes, retrievable sources.

Every edge and every perturbation test in a FLASH-P network claims that some paper
supports it. This package makes that claim checkable end to end:

  ``litapi``   OpenAlex + Europe PMC over polite stdlib HTTP. No keys, no email.
  ``ground``   strict quote location; returns the *exact* source substring.
  ``match``    paper-identity gate — a resolvable DOI is not a correct DOI.
  ``sentence`` claim modelling and supporting-sentence selection.
  ``store``    on-disk paper cache, schema-compatible with Flash-P_DataBase.
  ``resolve``  the bounded loop: co-mentioned, else substituted, else ungrounded with
               the trail.
  ``cues``     perturbation-type cues; the opposite-class warning flag.
  ``quote``    is Step 1's snippet sentence (``qt``) in the cited paper? found / absent /
               unverifiable, plus the direction check on it.

All of it is free — HTTP requests and string matching, no model calls.

Entry point for a whole network: ``Agent/shared/verify_evidence.py``.
"""

from __future__ import annotations

from .ground import Grounded, ground, norm
from .litapi import PaperRecord, bare_doi, doi_slug
from .match import Verdict, title_match
from .resolve import (
    CO_MENTIONED,
    DATABASE,
    LEGACY_STATUS,
    QUARANTINE,
    REPAIRED,
    SUBSTITUTED,
    UNGROUNDED,
    VERIFIED,
    Attempt,
    Config,
    Resolution,
    normalise_status,
    resolve_claim,
)
from .sentence import Claim, Support, aliases_for, best_support
from .store import Store

__all__ = [
    "Grounded", "ground", "norm",
    "PaperRecord", "bare_doi", "doi_slug",
    "Verdict", "title_match",
    "Claim", "Support", "aliases_for", "best_support",
    "Store",
    "Config", "Resolution", "Attempt", "resolve_claim",
    "CO_MENTIONED", "SUBSTITUTED", "DATABASE", "UNGROUNDED", "LEGACY_STATUS",
    "normalise_status",
    "VERIFIED", "REPAIRED", "QUARANTINE",
]
