"""
Step 1 literature search — Europe PMC, then PubMed — for DOIs and verbatim abstract sentences.

    python Agent/shared/lit_search.py <NET> "<query>"                  # Europe PMC, 8 hits
    python Agent/shared/lit_search.py <NET> "<query>" --n 15
    python Agent/shared/lit_search.py <NET> "<query>" --source pubmed
    python Agent/shared/lit_search.py <NET> "<query>" --sort cited     # most-cited first (Europe PMC)
    python Agent/shared/lit_search.py <NET> "<query>" --brief          # only sentences naming a query word

Each hit prints as ``[k] DOI (year, journal) title``, then its abstract as numbered sentences
``k.i``. A ``qt`` is copied from one of those sentences, and ``d`` is that hit's DOI: the DOI
comes from the record, never from a page restating it. Hits without a DOI are not printed.

Europe PMC accepts boolean queries and field limits. Unlimited words also match the body of
open-access full texts (methods, reference lists), so limit the key terms to titles and
abstracts: ``TITLE_ABS:(tiller* AND (mutant OR knockout)) AND TITLE_ABS:(sorghum OR rice)``.
Its relevance order favours recent papers; ``--sort cited`` puts the most-cited first, which
for a discovery query surfaces the primary mutant papers. With ``--source epmc`` (the default)
a search that returns nothing is retried on PubMed (relevance order), with Europe PMC's field
limits and sort removed, since PubMed reads ``TITLE_ABS:`` as words to find.

Europe PMC sometimes answers a query with no hits when it is failing, not when the query has none
(Grain Size in Rice, 2026-10-08: 40 of 49 linking queries that came back empty returned papers
when sent again later). So before taking an empty answer as a real one, the script checks that
Europe PMC still finds papers for ``TITLE_ABS:(plant)``; if it does not, it waits and asks again,
twice. When Europe PMC is still not answering and PubMed has nothing either, it prints
``search failed`` and logs ``"failed": true``: run the search again later.

Every query is appended to ``<NET>/data/lit_search_log.jsonl`` (time, query, source, n, the
DOIs printed), so a run's searches can be traced without reading its transcript. ``--tag linking``
adds ``"tag": "linking"`` to the entry: ``linking_check.py`` counts a gene as searched only when
a query so tagged, and not failed, names it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from typing import List, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from provenance import litapi                         # noqa: E402
from provenance.ground import split_sentences         # noqa: E402

LOG_NAME = "lit_search_log.jsonl"
DESKTOP_EVENT_LOG = "FLASHP_DESKTOP_EVENT_LOG"
CANARY = "TITLE_ABS:(plant)"
RETRY_WAITS = (10.0, 30.0)           # seconds before asking a failing Europe PMC again
_TAGS = re.compile(r"<[^<>]+>")
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9;\-]*")
# Query words too common to pick out a sentence with --brief.
_STOP = {"and", "or", "not", "the", "of", "in", "on", "for", "with", "by", "to", "a", "an",
         "mutant", "mutants", "gene", "genes", "plant", "plants", "regulation", "review"}


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", _TAGS.sub("", text or "")).strip()


def _desktop_event(path: str, kind: str, search_id: str, query: str, source: str, **fields) -> None:
    """Append optional desktop telemetry in one write, without affecting the scientific search."""
    if not path or not os.path.isabs(path):
        return
    try:
        event = {
            "kind": kind, "searchId": search_id, "query": query, "source": source,
            "time": datetime.now(timezone.utc).isoformat(), **fields,
        }
        data = (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, data)
        finally:
            os.close(fd)
    except (OSError, TypeError, ValueError):
        pass


def _desktop_papers(path: str, search_id: str, query: str, source: str,
                    hits: List[litapi.PaperRecord]) -> None:
    for rec in hits:
        doi = litapi.bare_doi(rec.get("doi") or "")
        if not doi:
            continue
        abstract = _clean(rec.get("abstract", ""))
        oa = str(rec.get("oa_status") or "").lower()
        paper = {
            "doi": doi, "title": _clean(rec.get("title", "")) or doi, "source": source,
            "access": "open" if oa in {"oa", "gold", "green", "hybrid", "bronze", "diamond", "open"}
            else "abstract" if abstract else "unknown",
        }
        for key in ("year", "journal"):
            if rec.get(key):
                paper[key] = rec[key]
        if abstract:
            paper["abstract"] = abstract
            paper["sentences"] = split_sentences(abstract)
        _desktop_event(path, "paper", search_id, query, source, paper=paper)


def for_pubmed(query: str) -> str:
    """The query without Europe PMC's field limits, which PubMed would search for as words."""
    return re.sub(r"\s+", " ", re.sub(r"\b(?:TITLE_ABS|TITLE|ABSTRACT):\s*", "", query)).strip()


def epmc_answering() -> bool:
    """Europe PMC finds papers for a query that always has them."""
    return bool(litapi.epmc_search(CANARY, page_size=1))


def search(query: str, source: str, n: int,
           sort: str = "relevance") -> Tuple[str, List[litapi.PaperRecord], bool]:
    """(source, hits, failed): ``failed`` when no source gave an answer that can be trusted."""
    if source == "pubmed":
        before = litapi.transient_failures()
        hits = litapi.pubmed_search(for_pubmed(query), per_page=n)
        return "pubmed", hits, not hits and litapi.transient_failures() > before
    down = False
    for wait in RETRY_WAITS + (None,):
        hits = litapi.epmc_search(query + (" sort_cited:y" if sort == "cited" else ""), page_size=n)
        if hits:
            return "europepmc", hits, False
        down = not epmc_answering()
        if not down or wait is None:
            break
        time.sleep(wait)
    before = litapi.transient_failures()
    hits = litapi.pubmed_search(for_pubmed(query), per_page=n)
    return "pubmed", hits, not hits and (down or litapi.transient_failures() > before)


def _query_words(query: str) -> List[str]:
    return [w.lower() for w in _WORD.findall(query)
            if len(w) >= 3 and w.lower() not in _STOP and w.upper() not in ("AND", "OR", "NOT")]


def render(hits: List[litapi.PaperRecord], query: str, brief: bool) -> Tuple[str, List[str]]:
    words = _query_words(query)
    lines, dois = [], []
    for rec in hits:
        doi = litapi.bare_doi(rec.get("doi") or "")
        if not doi:
            continue
        dois.append(doi)
        k = len(dois)
        meta = ", ".join(str(x) for x in (rec.get("year"), rec.get("journal")) if x)
        lines.append(f"[{k}] {doi} ({meta}) {_clean(rec.get('title', ''))}")
        for i, sent in enumerate(split_sentences(_clean(rec.get("abstract", ""))), 1):
            if brief and not any(w in sent.lower() for w in words):
                continue
            lines.append(f"  {k}.{i} {sent}")
    return "\n".join(lines), dois


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("query")
    ap.add_argument("--source", choices=("epmc", "pubmed"), default="epmc")
    ap.add_argument("--n", type=int, default=8, help="hits to fetch (default 8)")
    ap.add_argument("--sort", choices=("relevance", "cited"), default="relevance",
                    help="Europe PMC order: relevance (default) or most-cited first")
    ap.add_argument("--brief", action="store_true",
                    help="print only the abstract sentences that name a query word")
    ap.add_argument("--tag", choices=("linking", "upstream", "refinement"),
                    help="mark the search as belonging to its mechanism-discovery or refinement stage")
    args = ap.parse_args(argv)

    data_dir = os.path.join(args.net, "data")
    if not os.path.isdir(data_dir):
        print(f"{data_dir} does not exist: pass the network folder <NET>", file=sys.stderr)
        return 2
    desktop_log = os.environ.get(DESKTOP_EVENT_LOG, "")
    search_id = uuid.uuid4().hex if desktop_log else ""
    _desktop_event(desktop_log, "search-start", search_id, args.query, args.source)
    source, hits, failed = search(args.query, args.source, max(1, min(100, args.n)), args.sort)
    text, dois = render(hits, args.query, args.brief)
    if failed:
        print(f"search failed (Europe PMC and PubMed did not answer); run it again later: {args.query}")
    else:
        print(text if dois else f"no hits ({source}): {args.query}")
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "query": args.query, "source": source,
             "n": args.n, "sort": args.sort, "dois": dois}
    if failed:
        entry["failed"] = True
    if args.tag:
        entry["tag"] = args.tag
    with open(os.path.join(data_dir, LOG_NAME), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    if desktop_log and os.path.isabs(desktop_log):
        if not failed:
            _desktop_papers(desktop_log, search_id, args.query, source, hits)
        _desktop_event(desktop_log, "search-end", search_id, args.query, source,
                       count=len(dois) if not failed else 0, failed=failed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
