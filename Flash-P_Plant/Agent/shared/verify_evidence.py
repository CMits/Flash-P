"""
Verify a FLASH-P network's provenance — every DOI resolved, every claim grounded.

The old Step 1.6 check (co-mention string matching). Since 2026-10-09 the pipeline's Step 1.6
is the evidence reader (evidence_prepare.py, flashp-evidence-reader, evidence_compare.py),
which imports this module's paper retrieval and write-back; MERGE_AGENT.md still runs this
script on merged networks, whose gene-ID node names the reader cannot match.

Reads a network directory, checks each edge and each perturbation test against the
literature, and writes ``data/evidence.json``: the paper behind every claim, the exact
sentence that supports it, and where that sentence lives. Open-access full texts land
in ``data/fulltext/``.

    python Agent/shared/verify_evidence.py <NET>
    python Agent/shared/verify_evidence.py <NET> --apply        # write the ungrounded flag back
    python Agent/shared/verify_evidence.py <NET> --offline      # cache only, no network
    python Agent/shared/verify_evidence.py <NET> --only-new     # verify claims not yet in
                                                                # evidence.json, merge them in

Three outcomes per claim (spec D3 — the names say what was checked, no more):

    co-mentioned  the DOI on record resolves and one sentence names both entities
    substituted   it did not, and a different paper that does was found — recorded in
                  evidence.json only; the cited DOI stays on the record, even under
                  --apply; NOT counted as grounded
    ungrounded    nothing found within the budget; every attempt is recorded

The legacy names (verified / repaired / quarantine) are still read everywhere.

An edge's ``qn`` (Step 1.7, ``declared_names.py``) adds, for that edge only, the words its quoted
sentence uses for an endpoint; ``--only-new`` re-checks an edge whose ``qn`` changed.

Each row also records ``direction_ok`` (does the supporting sentence's direction
language agree with the claim? information only, never a verdict) and ``flags``
(``opposite_class_cue`` on a test whose only perturbation cue near the gene is of the
opposite class). When Step 1 recorded the snippet sentence it confirmed a claim from
(``qt``), ``quote_check`` says whether that sentence is in the cited paper — found,
absent or unverifiable — and ``quote_direction_ok`` runs the direction check on it
(provenance/quote.py; information only). The metadata records ``perturbation_dataset_sha256``, the checksum of
``data/perturbation_dataset.json`` after this step, so later steps can prove the raw
dataset was not edited.

Cost: HTTP only. No model calls, no API keys, no contact email. Papers are cached under
``.flashp_cache/`` so re-running a network is free.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
from provenance import (                               # noqa: E402
    CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED, Claim, Config, Store,
    aliases_for, bare_doi, doi_slug, normalise_status, resolve_claim,
)
from provenance import cues, litapi, species           # noqa: E402
from provenance.quote import (                         # noqa: E402
    ABSENT, FOUND, UNVERIFIABLE, check_quote_on_record,
)
from provenance.store import default_path              # noqa: E402

EVIDENCE_FILE = "evidence.json"
FULLTEXT_DIR = "fulltext"


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
def _read(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(path):
        return None
    try:
        return light_io.load(path)
    except Exception as e:
        print(f"  ! could not read {os.path.basename(path)}: {e}", file=sys.stderr)
        return None


def build_alias_index(net: str, curated: Optional[Dict[str, Any]],
                      species: str = "") -> Dict[str, set]:
    """node id -> every name a paper might use for it.

    ``node_annotations.json`` is the good source because it carries ``fn`` (the full
    name, often with the abbreviation in parentheses). When the network has not been
    built yet — verification runs before BUILDER — fall back to the node ids in
    ``curated_edges.json``, which still gives underscore and species-prefix variants.

    Keyed by upper case on purpose: the BUILDER rewrites ``ZmEPF2`` as ``ZMEPF2``, so
    an exact-match index attaches the full names to none of the gene nodes and every
    gene claim loses its aliases. Aliases are still generated from the *claim's*
    spelling, which keeps the species prefix strippable. ``species`` (the network's)
    adds the gene-symbol prefixes it implies — ``Gh`` for cotton, ``Bna`` for rapeseed.
    """
    index: Dict[str, set] = {}
    ann = _read(os.path.join(net, "network", "node_annotations.json"))
    for a in (ann or {}).get("annotations", []):
        node = a.get("node") or a.get("n") or ""
        fn = a.get("full_name") or a.get("fn") or ""
        if node:
            index.setdefault(node.upper(), set()).update(aliases_for(node, fn, species))
    for node in ((curated or {}).get("nodes") or {}):
        index.setdefault(node.upper(), set()).update(aliases_for(node, species=species))
    return index


def _alias(index: Dict[str, set], name: str, species: str = "") -> set:
    """Aliases for a node: whatever the index knows, plus the claim's own spelling.
    ``species`` may name several organisms (``;``-separated): the network's and the
    claim's own, so both species' gene prefixes are strippable."""
    return (index.get((name or "").upper()) or set()) | aliases_for(name, species=species)


def collect_claims(net: str) -> Tuple[List[dict], List[dict], Dict[str, Any]]:
    """Edge and perturbation claims for a network, plus its metadata."""
    curated = _read(os.path.join(net, "data", "curated_edges.json"))
    perts = _read(os.path.join(net, "data", "perturbation_dataset.json"))
    if curated is None and perts is None:
        raise SystemExit(f"no curated_edges.json or perturbation_dataset.json under {net}/data")

    meta = (curated or perts or {}).get("metadata", {}) or {}
    phenotype = meta.get("phenotype", "") or ""
    species = meta.get("species", "") or ""
    index = build_alias_index(net, curated, species)

    # The phenotype node is the one typed P; fall back to the metadata string.
    pheno_node = next((n for n, t in ((curated or {}).get("nodes") or {}).items()
                       if str(t).upper() in ("P", "PHENOTYPE")), "")
    pheno_name = pheno_node or phenotype.replace(" ", "_")

    edges = []
    for e in (curated or {}).get("edges", []):
        s, t = e.get("source") or e.get("s"), e.get("target") or e.get("t")
        if not s or not t:
            continue
        # Step 1.7's names for this edge only (declared_names.py): the words its own
        # quoted sentence uses for an endpoint whose node name did not match.
        named = {k: v for k, v in (e.get("declared_names") or e.get("qn") or {}).items() if v}
        rec = {
            "eid": e.get("edge_id") or e.get("eid") or "",
            "s": s, "t": t, "x": int(e.get("sign", e.get("x", 0)) or 0),
            "doi": bare_doi(e.get("doi") or e.get("d") or ""),
            "quote": (e.get("quote") or e.get("qt") or "").strip(),
            "claim": Claim(entity_a=s, entity_b=t,
                           sign=int(e.get("sign", e.get("x", 0)) or 0),
                           species=species,
                           aliases_a=_alias(index, s, species) | ({named[s]} if s in named else set()),
                           aliases_b=_alias(index, t, species) | ({named[t]} if t in named else set()),
                           label=f"{s} {'->' if int(e.get('sign', e.get('x', 0)) or 0) >= 0 else '-|'} {t}"),
        }
        if named:
            rec["declared_names"] = named          # copied into the evidence.json row
        edges.append(rec)

    tests = []
    for p in (perts or {}).get("perturbations", []):
        gene = p.get("gene") or p.get("g") or ""
        if not gene:
            continue
        ed = str(p.get("expected_direction") or p.get("ed") or "")
        # The paper reports what was *observed* in the experiment, so the cue we
        # expect in its sentence is the observed direction, not the gene's sign.
        obs = 1 if ed in ("up", "increased") else (-1 if ed in ("dn", "decreased") else 0)
        # Only the test's OWN organism is stored (survey E6). The network species still
        # steers the literature search when the test names none, but it is not evidence
        # of where the experiment was done — inheriting it labelled foreign tests
        # "curated" in the modelled species.
        own_sp = str(p.get("species") or p.get("sp") or "").strip()
        prefix_sp = "; ".join(x for x in (species, own_sp) if x)
        tests.append({
            "id": p.get("test_id") or p.get("id") or "",
            "g": gene,
            "pt": p.get("perturbation_type") or p.get("pt") or "",
            "ed": ed,
            "sp": own_sp,
            "doi": bare_doi(p.get("doi") or p.get("d") or ""),
            "quote": (p.get("quote") or p.get("qt") or "").strip(),
            "claim": Claim(entity_a=gene, entity_b=pheno_name, sign=obs,
                           species=own_sp or species,
                           aliases_a=_alias(index, gene, prefix_sp),
                           aliases_b=(_alias(index, pheno_name, prefix_sp)
                                      | aliases_for(pheno_name, phenotype)),
                           label=f"{gene} {p.get('perturbation_type') or p.get('pt') or ''} -> {ed}"),
        })

    return edges, tests, meta


# ---------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------
def prefetch_papers(records: List[dict], store: Store, cfg: Config,
                    quiet: bool = False) -> int:
    """Warm the cache with every DOI in the network, in a handful of batched calls.

    Both catalogues take a batch of DOIs per request, so a whole network's on-record
    DOIs cost a few calls instead of one or two per claim. Three things fall out of
    doing it once, up front:

      * claims that share a paper (73 distinct DOIs behind 122 claims in the salinity
        network) stop re-fetching it;
      * no two workers can race to fetch the same DOI, which the per-claim path could
        not prevent — the cache only helps once the first fetch has *returned*;
      * the per-claim ladder then usually starts from a cache hit.

    Only metadata and abstracts are prefetched. Full text stays lazy — it is the
    expensive call and most claims never need it.
    """
    if cfg.offline:
        return 0
    want = []
    for rec in records:
        d = bare_doi(rec.get("doi", ""))
        if d and d not in want:
            want.append(d)
    # Anything already cached with an abstract needs nothing; known-bad DOIs are skipped
    # so a batch is not spent re-asking about them.
    todo = [d for d in want
            if not (store.get(d) or {}).get("abstract") and not store.is_miss(d)]
    if not todo:
        return 0

    # Europe PMC only: it is free and takes 25 DOIs per call. OpenAlex's equivalent
    # (``filter=doi:A|B|C``) goes through its metered ``/works?`` endpoint, so bulk
    # lookups there buy a daily-budget 429 instead of speed. Whatever Europe PMC cannot
    # answer is picked up per claim by the ladder in ``resolve.py``, on OpenAlex's free
    # single-entity route and in parallel across the worker pool.
    ep = litapi.epmc_by_dois(todo)

    stored = 0
    for d, rec in ep.items():
        rec["doi"] = d
        store.put(rec)
        stored += 1
    if not quiet:
        print(f"  prefetched {stored}/{len(todo)} papers "
              f"({len(want) - len(todo)} already cached)")
    return stored


def _resolve_one(rec: dict, store: Store, cfg: Config) -> dict:
    """Resolve a single record; never raises.

    One claim's unexpected failure (a parser error, an exception from a library the
    transport does not catch) used to propagate out of the worker pool and abort the
    run before ``evidence.json`` was written, losing every other claim's result. Now
    it becomes an ungrounded row that says what went wrong.
    """
    try:
        return _resolve_one_unsafe(rec, store, cfg)
    except Exception as e:                           # noqa: BLE001 — see docstring
        return _failed_row(rec, e)


def _failed_row(rec: dict, err: Exception) -> dict:
    """The row for a claim whose verification raised. Same keys as a normal row."""
    reason = f"verification error: {type(err).__name__}: {err}"
    row = {k: v for k, v in rec.items() if k != "claim"}
    curated = (rec.get("sp") or "").strip()
    row.update({
        "species": curated,
        "species_source": "curated" if curated else "",
        "doi": rec.get("doi", ""),
        "evidence": "",
        "source_locator": "",
        "confidence": 0.0,
        "verification": UNGROUNDED,
        "verification_reason": reason,
        "previous_doi": "",
        "direction_ok": None,
        "flags": [],
        "tried": [{"source": "-", "action": "by_doi", "outcome": "error", "note": reason}],
    })
    row.update(_quote_fields(None))
    return row


def _quote_fields(qc) -> dict:
    """The quote-check columns of an evidence.json row; all empty without a check."""
    return {
        "quote_check": qc.outcome if qc else "",
        "quote_source_text": qc.text if qc else "",
        "quote_locator": qc.locator if qc else "",
        "quote_direction_ok": qc.direction_ok if qc else None,
        "quote_note": qc.note if qc else "",
    }


def _resolve_one_unsafe(rec: dict, store: Store, cfg: Config) -> dict:
    """Resolve a single record. Runs in a worker thread — no shared mutable state
    besides ``store`` (thread-safe, see provenance/store.py) and ``litapi.STATS``
    (thread-safe counters)."""
    claim: Claim = rec["claim"]
    res = resolve_claim(claim, rec["doi"], store, cfg)
    row = {k: v for k, v in rec.items() if k != "claim"}

    # Which organism the evidence is actually about. Perturbation tests carry a curated
    # species; edges do not, so it is read back out of the paper — supporting sentence
    # first, then title, then abstract. Kept separate from the network's own species so
    # the Studio can say "this came from somewhere else" rather than implying the claim
    # was made in the modelled organism.
    curated = (rec.get("sp") or "").strip()
    paper = res.paper or {}
    detected = "" if curated else species.detect_species(
        res.support.quote if res.support else "",
        paper.get("title", ""), paper.get("abstract", ""),
        store=store, offline=cfg.offline)
    row.update({
        "species": curated or detected,
        "species_source": "curated" if curated else ("paper" if detected else ""),
        "doi": res.doi,
        "evidence": res.support.quote if res.support else "",
        "source_locator": res.support.locator if res.support else "",
        "confidence": res.support.confidence if res.support else 0.0,
        "verification": normalise_status(res.status),
        "verification_reason": res.reason,
        "previous_doi": res.previous_doi,
        # Information only (spec D3): does the supporting sentence's direction language
        # agree with the claim? None when nothing was grounded.
        "direction_ok": res.support.direction_ok if res.support else None,
        "flags": [],                     # filled after all claims resolve (flag_tests)
        "tried": [a.as_dict() for a in res.tried],
    })
    # Against the DOI Step 1 cited — the paper the snippet came from — not a substitute.
    row.update(_quote_fields(check_quote_on_record(rec.get("quote", ""), rec["doi"],
                                                   claim.sign, store, cfg)))
    return row


def verify_records(records: List[dict], store: Store, cfg: Config,
                   kind: str, quiet: bool = False, workers: int = 1) -> List[dict]:
    """Resolve every record, reporting progress as it completes.

    With ``workers > 1`` records are resolved concurrently in a thread pool: each
    record is mostly waiting on network I/O (DOI lookup, repair search, full-text
    fetch), so overlapping records overlaps that wait instead of paying it serially.
    The per-host request pacing in ``litapi._wait_turn`` still applies across all
    threads, so this does not increase the request rate any single host sees — it
    just stops one slow/retrying record from blocking every other record behind it.
    Output order always matches input order regardless of completion order.
    """
    total = len(records)
    out: List[Optional[dict]] = [None] * total
    workers = max(1, min(workers, total) or 1)

    if workers == 1:
        for i, rec in enumerate(records):
            out[i] = _resolve_one(rec, store, cfg)
            if not quiet:
                _print_progress(kind, i + 1, total, records[i]["claim"], out[i])
        return out  # type: ignore[return-value]

    done = 0
    print_lock = threading.Lock()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_resolve_one, rec, store, cfg): i
                   for i, rec in enumerate(records)}
        for fut in as_completed(futures):
            i = futures[fut]
            row = fut.result()
            out[i] = row
            if not quiet:
                with print_lock:
                    done += 1
                    _print_progress(kind, done, total, records[i]["claim"], row)
    return out  # type: ignore[return-value]


def fill_species_by_paper(*row_sets: List[dict]) -> int:
    """Give every claim the organism already established for its own paper.

    A paper is about one organism, so a species found for any claim on a DOI holds for
    every other claim on it. Detection reads the supporting sentence first, and plenty
    of sentences state a mechanism without naming the species — "The SOS2-SOS3 kinase
    complex up-regulates SOS1" — while a sibling claim on the same paper hit a sentence
    that did. On the salinity network this fills 14 of 31 blanks for free.

    A curated species wins over a detected one for the same DOI: it was recorded by hand
    from the experiment, not inferred from prose.
    """
    known: Dict[str, Tuple[str, str]] = {}
    for rows in row_sets:
        for r in rows:
            doi, sp = r.get("doi"), r.get("species")
            if not doi or not sp:
                continue
            src = r.get("species_source") or "paper"
            if doi not in known or (src == "curated" and known[doi][1] != "curated"):
                known[doi] = (sp, src)

    filled = 0
    for rows in row_sets:
        for r in rows:
            if r.get("species") or not r.get("doi"):
                continue
            hit = known.get(r["doi"])
            if hit:
                r["species"], r["species_source"] = hit[0], "paper"
                filled += 1
    return filled


def _retry_config(cfg: Config) -> Config:
    """A deeper budget for the second pass.

    Only the claims the first pass could not ground reach it — a fraction of the
    network — so it can afford several times the effort per claim and still cost
    seconds. The grounding rule itself is untouched: this buys more places to look, not
    a lower bar for what counts as support.
    """
    return Config(
        max_rounds=4,                    # including the citation-sorted OpenAlex round
        candidates_per_round=16,
        min_candidates_before_pick=3,    # look at real alternatives before choosing
        fulltext=cfg.fulltext,
        fulltext_candidates=4,
        offline=cfg.offline,
        descriptive_query=True,          # the actual fix — see Claim.query
    )


def second_pass(records: List[dict], rows: List[dict], store: Store, cfg: Config,
                kind: str, quiet: bool = False,
                workers: int = 1) -> Tuple[List[dict], int, int, int]:
    """Try again, harder, on just the claims the first pass could not ground.

    Returns ``(rows, co_mentioned, substituted, attempted)``. The retry's row always
    replaces the first one — even when it fails again — with both attempt trails
    concatenated, so ``evidence.json`` shows everything that was tried rather than
    only the last thing. co-mentioned and substituted are reported separately
    (M7): a substituted DOI is a different paper, not the one on record, so
    lumping it in with "recovered" overstates how many claims are now grounded.
    """
    idx = [i for i, r in enumerate(rows) if r["verification"] == UNGROUNDED]
    if not idx or cfg.offline:
        return rows, 0, 0, len(idx)

    if not quiet:
        print(f"  second pass: {len(idx)} ungrounded {kind} claim(s), "
              f"searching by full name")
    again = verify_records([records[i] for i in idx], store, _retry_config(cfg),
                           kind, quiet, workers)

    co_mentioned = substituted = 0
    for slot, row in zip(idx, again):
        row["tried"] = (rows[slot]["tried"]
                        + [{"source": "-", "action": "search", "outcome": "retry",
                            "note": "second pass, searching by full name"}]
                        + row["tried"])
        status = normalise_status(row["verification"])
        if status == CO_MENTIONED:
            co_mentioned += 1
        elif status == SUBSTITUTED:
            substituted += 1
        rows[slot] = row
    return rows, co_mentioned, substituted, len(idx)


def _print_progress(kind: str, i: int, total: int, claim: Claim, row: dict) -> None:
    status = normalise_status(row["verification"])
    mark = {CO_MENTIONED: "ok ", SUBSTITUTED: "sub", UNGROUNDED: "UNG"}.get(status, "?  ")
    extra = f" -> {row['doi']}" if status == SUBSTITUTED else ""
    print(f"  [{i:>3}/{total}] {mark} {kind} {claim.label[:48]:<48}{extra}")


def write_fulltexts(net: str, dois: List[str], store: Store) -> Dict[str, str]:
    """Write open-access full texts next to the evidence; return doi -> relative path.

    Kept as separate ``.txt`` files rather than inlined in the JSON: they are 30-60 KB
    each, and the ``## Section`` layout is the same one Flash-P_DataBase and the
    website already parse.
    """
    written: Dict[str, str] = {}
    out_dir = os.path.join(net, "data", FULLTEXT_DIR)
    for doi in dois:
        text = store.get_fulltext(doi)
        if not text:
            continue
        os.makedirs(out_dir, exist_ok=True)
        name = f"{doi_slug(doi)}.txt"
        with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
            f.write(text)
        written[doi] = f"{FULLTEXT_DIR}/{name}"
    return written


def build_papers(dois: List[str], store: Store, fulltexts: Dict[str, str]) -> Dict[str, dict]:
    papers: Dict[str, dict] = {}
    for doi in sorted(set(d for d in dois if d)):
        rec = store.get(doi)
        if rec is None:
            continue
        papers[doi] = {
            "title": rec.get("title", ""),
            "authors": rec.get("authors", ""),
            "year": rec.get("year"),
            "journal": rec.get("journal", ""),
            "abstract": rec.get("abstract", ""),
            "oa_status": rec.get("oa_status", ""),
            "has_fulltext": doi in fulltexts,
            "fulltext_file": fulltexts.get(doi, ""),
        }
    return papers


def apply_flags(net: str, edges: List[dict], tests: List[dict],
                skip_perturbations: bool = False) -> int:
    """Write the ungrounded flag back into the Step 1 files.

    One thing changes, and nothing else: a claim that could not be grounded gets
    ``verification: "q"`` so the BUILDER can see it. The cited DOI is never replaced,
    not even for a substituted claim: written back, the substitute was re-checked as
    if Step 1 had cited it and passed — it was chosen for passing — so the next full
    run relabelled it co-mentioned and the substitution vanished. The substitute stays
    in ``evidence.json`` (``doi``, with the cited one as ``previous_doi``). Nothing is added, removed or
    reordered — the ungroundable claims stay in the repository, because most of them
    are process links the cascade needs, and deleting them would quietly cost real
    biology (CLAUDE.md → *Evidence standard*: ungrounded claims stay in curated_edges.json).

    Edges are matched on ``edge_id`` (survey E4). Matching on (source, target, sign)
    let one row's verdict land on every duplicate of that triple. The triple is only a
    fallback for an edge that has no id.

    Every DOI already on disk is also normalised with ``bare_doi`` (I3/M1) — not just
    ones this run substitutes — so a ``doi:``-prefixed or URL-form value left over
    from a hand edit doesn't fail ``dump_slim``'s schema validation when the file is
    rewritten.

    ``skip_perturbations`` (I2, spec D4): under ``--only-new`` the raw dataset must
    stay byte-for-byte read-only so its recorded checksum in ``evidence.json``
    keeps meaning what it says; only ``curated_edges.json`` may still be flagged.

    The flag is cleared when a claim is grounded, so a later run that finds the paper
    leaves no stale warning behind. Returns the number of flags newly set.
    """
    flagged = 0

    def stamp(rec: dict, status: str) -> int:
        """Set or clear the ungrounded marker. Returns 1 if it was newly set."""
        if normalise_status(status) == UNGROUNDED:
            was = rec.get("verification") == "q"
            rec["verification"] = "q"
            return 0 if was else 1
        rec.pop("verification", None)
        return 0

    def _bare(rec: dict) -> None:
        cleaned = bare_doi(rec.get("doi") or "")
        if cleaned:
            rec["doi"] = cleaned

    cur_path = os.path.join(net, "data", "curated_edges.json")
    if os.path.isfile(cur_path) and edges:
        data = light_io.load(cur_path)
        by_eid = {r["eid"]: r for r in edges if r.get("eid")}
        by_triple = {(r["s"], r["t"], r["x"]): r for r in edges}
        for e in data.get("edges", []):
            eid = e.get("edge_id") or e.get("eid") or ""
            if eid:
                row = by_eid.get(eid)
            else:
                row = by_triple.get((e.get("source"), e.get("target"),
                                     int(e.get("sign", 0) or 0)))
            if row is not None:
                flagged += stamp(e, row["verification"])
            _bare(e)
        light_io.dump_slim(cur_path, data, "curated_edges")

    pert_path = os.path.join(net, "data", "perturbation_dataset.json")
    if not skip_perturbations and os.path.isfile(pert_path) and tests:
        data = light_io.load(pert_path)
        by_id = {r["id"]: r for r in tests}
        for p in data.get("perturbations", []):
            row = by_id.get(p.get("test_id"))
            if row is not None:
                flagged += stamp(p, row["verification"])
            _bare(p)
        light_io.dump_slim(pert_path, data, "perturbation_dataset")

    return flagged


# ---------------------------------------------------------------------------
# flags and re-runs
# ---------------------------------------------------------------------------
def _paper_text(net: str, paper: Dict[str, Any]) -> str:
    """Abstract plus the saved open-access full text, if any, for one paper."""
    parts = [paper.get("abstract") or ""]
    rel = paper.get("fulltext_file") or ""
    path = os.path.join(net, "data", rel) if rel else ""
    if path and os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            parts.append(f.read())
    return "\n".join(x for x in parts if x)


def flag_tests(net: str, tests: List[dict], t_rows: List[dict],
               papers: Dict[str, dict]) -> int:
    """Set the opposite-class warning on every test row (spec D3). Returns how many.

    Read from the paper each row ends up citing (after any substitution). A warning,
    never a verdict: the row's status is not touched. ``tests`` and ``t_rows`` are
    parallel lists.
    """
    n = 0
    for rec, row in zip(tests, t_rows):
        flags = [f for f in (row.get("flags") or []) if f != cues.OPPOSITE_CLASS_FLAG]
        text = _paper_text(net, papers.get(row.get("doi") or "", {}))
        if text and cues.opposite_class_only(rec["pt"], rec["claim"].aliases_a, text):
            flags.append(cues.OPPOSITE_CLASS_FLAG)
            n += 1
        row["flags"] = flags
    return n


def _claim_key(kind: str, rec: dict) -> Tuple[str, str]:
    """(kind, id) — an edge without an id falls back to its triple."""
    if kind == "edge":
        return kind, (rec.get("eid") or f"{rec.get('s')}|{rec.get('t')}|{rec.get('x')}")
    return kind, str(rec.get("id") or "")


def _norm_doi(d: Any) -> str:
    """Bare, case-folded DOI, so a curator's re-typed or re-cased DOI still compares
    equal to what a prior run stored."""
    return bare_doi(str(d or "")).lower()


def _same_claim(kind: str, old: dict, rec: dict) -> bool:
    """Is the stored row still about this claim? An id that now names a different edge
    or gene (renumbering) must be verified again, not inherit someone else's paper —
    and so must one whose DOI, perturbation type or expected direction a curator has
    since edited, even though the id stayed put (Ruling R9): the old row's verdict
    (including ``direction_ok``) was reached against the *old* claim.

    The record's DOI must match either the row's current DOI or the one it replaced
    (``previous_doi``) — a substitution already recorded is not a curator edit. Anything
    else — a DOI that matches neither — is treated as changed and re-verified.
    """
    doi = _norm_doi(rec.get("doi"))
    known_dois = {_norm_doi(old.get("doi")), _norm_doi(old.get("previous_doi"))}
    if doi not in known_dois:
        return False
    # A quote added or edited since is a new thing to check (rows from before the
    # quote check carry none, which matches a record that still has none).
    if (old.get("quote") or "") != (rec.get("quote") or ""):
        return False
    # so is a name Step 1.7 declared since (declared_names.py)
    if (old.get("declared_names") or {}) != (rec.get("declared_names") or {}):
        return False
    if kind == "edge":
        try:
            return (old.get("s"), old.get("t"), int(old.get("x") or 0)) == \
                   (rec["s"], rec["t"], rec["x"])
        except (TypeError, ValueError):
            return False

    def norm(s: Any) -> str:
        return str(s or "").strip().lower()

    return (old.get("g") == rec["g"]
            and norm(old.get("pt")) == norm(rec.get("pt"))
            and norm(old.get("ed")) == norm(rec.get("ed")))


def load_prior(path: str) -> Optional[Dict[str, Any]]:
    """The existing evidence.json, or None when there is none to merge into."""
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def split_new(kind: str, records: List[dict],
              prior_rows: List[dict]) -> Tuple[List[dict], Dict[Tuple[str, str], dict]]:
    """Records that still need verifying, and the reusable prior rows by key."""
    old = {_claim_key(kind, r): r for r in (prior_rows or [])}
    reusable: Dict[Tuple[str, str], dict] = {}
    todo = []
    for rec in records:
        key = _claim_key(kind, rec)
        row = old.get(key)
        if row is not None and _same_claim(kind, row, rec):
            reusable[key] = row
        else:
            todo.append(rec)
    return todo, reusable


def _refresh(kind: str, row: dict, rec: dict) -> dict:
    """A prior row brought up to the current schema and the current record."""
    row = dict(row)
    row["verification"] = normalise_status(row.get("verification", "")) or UNGROUNDED
    row.setdefault("direction_ok", None)
    row.setdefault("flags", [])
    row.setdefault("quote", "")
    for k, v in _quote_fields(None).items():
        row.setdefault(k, v)
    # Descriptive fields follow the current record. Not "doi": the row's DOI is the one
    # verification settled on, which differs from the record's for a substitution
    # (the cited DOI stays on the record).
    for k in (("eid", "s", "t", "x") if kind == "edge" else ("id", "g", "pt", "ed", "sp")):
        row[k] = rec[k]
    # Rows written before the E6 fix carry the network species as "curated" for tests
    # that never named one; drop it so fill_species_by_paper can say where it came from.
    if kind == "test" and not rec.get("sp") and row.get("species_source") == "curated":
        row["species"], row["species_source"] = "", ""
    return row


def merge_rows(kind: str, records: List[dict], todo: List[dict], new_rows: List[dict],
               reusable: Dict[Tuple[str, str], dict]) -> List[dict]:
    """One row per current record, in record order: fresh where verified this run,
    the refreshed prior row otherwise. Prior rows for claims no longer in the data
    are dropped."""
    fresh = {id(rec): row for rec, row in zip(todo, new_rows)}
    out = []
    for rec in records:
        if id(rec) in fresh:
            out.append(fresh[id(rec)])
        else:
            out.append(_refresh(kind, reusable[_claim_key(kind, rec)], rec))
    return out


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def summarise(rows: List[dict]) -> Dict[str, int]:
    c = {CO_MENTIONED: 0, SUBSTITUTED: 0, DATABASE: 0, UNGROUNDED: 0}
    for r in rows:
        s = normalise_status(r.get("verification", "")) or UNGROUNDED
        c[s] = c.get(s, 0) + 1
    return c


def summarise_quotes(rows: List[dict]) -> Dict[str, int]:
    """Counts of Step 1 quote-check outcomes, and how many found quotes read the other
    way from the claim's direction."""
    c = {FOUND: 0, ABSENT: 0, UNVERIFIABLE: 0, "no_quote": 0, "direction_mismatch": 0}
    for r in rows:
        c[r.get("quote_check") or "no_quote"] += 1
        if r.get("quote_check") == FOUND and r.get("quote_direction_ok") is False:
            c["direction_mismatch"] += 1
    return c


def print_report(name: str, edges: List[dict], tests: List[dict],
                 papers: Dict[str, dict], elapsed: float,
                 retry: Tuple[int, int, int] = (0, 0, 0)) -> None:
    e, t = summarise(edges), summarise(tests)
    n_e, n_t = len(edges), len(tests)
    oa = sum(1 for p in papers.values() if p.get("has_fulltext"))
    abs_ok = sum(1 for p in papers.values() if p.get("abstract"))

    print(f"\n{'=' * 72}\n{name}\n{'=' * 72}")
    print(f"{'':14}{'co-mentioned':>14}{'substituted':>13}{'database':>10}{'ungrounded':>12}{'total':>8}")
    print(f"{'edges':14}{e[CO_MENTIONED]:>14}{e[SUBSTITUTED]:>13}{e[DATABASE]:>10}{e[UNGROUNDED]:>12}{n_e:>8}")
    print(f"{'perturbations':14}{t[CO_MENTIONED]:>14}{t[SUBSTITUTED]:>13}{t[DATABASE]:>10}{t[UNGROUNDED]:>12}{n_t:>8}")
    total = n_e + n_t
    # Only a co-mention in the paper on record counts as grounded (spec D3). A
    # substituted DOI is a different paper that names both entities — the claim as
    # curated is still unsupported by its own citation. A database row (a KEGG reaction
    # in the species' pathway maps) is grounded without a sentence.
    good = e[CO_MENTIONED] + t[CO_MENTIONED] + e[DATABASE] + t[DATABASE]
    if total:
        print(f"\ngrounded (co-mentioned in the cited paper, or a KEGG reaction): {good}/{total} "
              f"({100.0 * good / total:.0f}%)   "
              f"papers: {len(papers)} ({abs_ok} with abstract, {oa} with open-access full text)")
    flagged = sum(1 for r in tests if cues.OPPOSITE_CLASS_FLAG in (r.get("flags") or []))
    if flagged:
        print(f"opposite-class cue: {flagged} test(s) flagged "
              f"(only the other perturbation class is described near the gene)")
    qc = summarise_quotes(edges + tests)
    if qc[FOUND] + qc[ABSENT] + qc[UNVERIFIABLE]:
        print(f"Step 1 quotes: {qc[FOUND]} found, {qc[ABSENT]} absent (full text checked), "
              f"{qc[UNVERIFIABLE]} unverifiable (abstract only, or paper not retrieved), {qc['no_quote']} without "
              f"a quote; {qc['direction_mismatch']} found quote(s) read opposite to the claim")
    if retry[2]:
        print(f"second pass: {retry[0]} co-mentioned, {retry[1]} substituted of "
              f"{retry[2]} previously ungrounded")
    print(f"time: {elapsed:.0f}s   {litapi.STATS}")
    # Which endpoint the wall-clock actually went to — the totals alone can't tell a
    # whole-paper full-text download apart from a metadata lookup.
    print(litapi.STATS.breakdown())

    # A spent daily allowance quietly removes a search backend, which shows up as more
    # ungrounded claims rather than as an error. Say so plainly instead.
    for label, why in litapi.metered_out().items():
        print(f"\n  ! {label} was skipped for the rest of this run — quota exhausted.\n"
              f"    {why[:160]}")

    bad = [r for r in edges + tests if normalise_status(r["verification"]) == UNGROUNDED]
    if bad:
        print(f"\nungrounded ({len(bad)}) — claim could not be grounded in any paper found:")
        for r in bad[:12]:
            label = (f"{r['s']} -> {r['t']}" if "s" in r
                     else f"{r['g']} {r['pt']} -> {r['ed']}")
            print(f"  - {label:<42} {r['doi'] or '(no DOI)'}")
        if len(bad) > 12:
            print(f"  … and {len(bad) - 12} more (see {EVIDENCE_FILE})")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def verify_network(net: str, cfg: Config, apply: bool = False,
                   quiet: bool = False, cache: Optional[str] = None,
                   workers: int = 1, only_new: bool = False) -> dict:
    started = time.time()
    name = os.path.basename(os.path.abspath(net.rstrip("/\\")))
    edges, tests, meta = collect_claims(net)
    out_path = os.path.join(net, "data", EVIDENCE_FILE)

    # --only-new: claims already in evidence.json keep their rows; only the rest are
    # verified (refinement-added edges, spec §2.1 / §5.3). Without the flag every
    # claim is verified, which is the same code path with nothing to reuse.
    prior = load_prior(out_path) if only_new else None
    todo_e, keep_e = split_new("edge", edges, (prior or {}).get("edges") or [])
    todo_t, keep_t = split_new("test", tests, (prior or {}).get("perturbations") or [])
    if not quiet:
        tag = f" ({workers} workers)" if workers > 1 else ""
        print(f"\n{name}: {len(edges)} edges, {len(tests)} perturbation tests{tag}")
        if only_new:
            print(f"  --only-new: verifying {len(todo_e)} edge(s) and {len(todo_t)} test(s) "
                  f"not yet in {EVIDENCE_FILE}")

    with Store(cache or default_path()) as store:
        prefetch_papers(todo_e + todo_t, store, cfg, quiet)
        e_new = verify_records(todo_e, store, cfg, "edge", quiet, workers)
        t_new = verify_records(todo_t, store, cfg, "test", quiet, workers)

        e_new, e_co, e_sub, e_try = second_pass(todo_e, e_new, store, cfg, "edge", quiet, workers)
        t_new, t_co, t_sub, t_try = second_pass(todo_t, t_new, store, cfg, "test", quiet, workers)
        retry = (e_co + t_co, e_sub + t_sub, e_try + t_try)

        e_rows = merge_rows("edge", edges, todo_e, e_new, keep_e)
        t_rows = merge_rows("test", tests, todo_t, t_new, keep_t)

        # Needs every claim resolved first — it borrows across claims that share a paper.
        fill_species_by_paper(e_rows, t_rows)

        new_dois = [r["doi"] for r in e_new + t_new if r["doi"]]
        fulltexts = write_fulltexts(net, new_dois, store)
        papers = dict((prior or {}).get("papers") or {})
        # The cited paper of a substitution stays on the record (--apply never replaces
        # it), so keep its metadata too: exports name the cited paper, not the substitute.
        prev_dois = [r["previous_doi"] for r in e_new + t_new if r.get("previous_doi")]
        papers.update(build_papers(new_dois + prev_dois, store, fulltexts))
        cited = {d for r in e_rows + t_rows
                 for d in (r.get("doi"), r.get("previous_doi")) if d}
        papers = {d: papers[d] for d in sorted(papers) if d in cited}

    flag_tests(net, tests, t_rows, papers)

    pert_path = os.path.join(net, "data", "perturbation_dataset.json")

    def _pert_sha() -> str:
        return light_io.sha256_file(pert_path) if os.path.isfile(pert_path) else ""

    # I2: under --only-new the recorded checksum is carried forward from the prior
    # evidence.json untouched, never recomputed from the current file — recomputing
    # it here would silently accept a raw-dataset edit made outside Step 1.6 (spec
    # D4), which is exactly what check 7 exists to catch. A full (non-only-new) run
    # still records the checksum of the file as it stands after --apply, below.
    prior_sha = ((prior or {}).get("metadata") or {}).get(
        "perturbation_dataset_sha256", "") if only_new else ""
    sha = prior_sha or _pert_sha()

    e_sum, t_sum = summarise(e_rows), summarise(t_rows)
    evidence = {
        "metadata": {
            "flash_p_version": meta.get("flash_p_version", ""),
            "phenotype": meta.get("phenotype", ""),
            "species": meta.get("species", ""),
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "sources": ["openalex", "europepmc"],
            "grounding": "strict verbatim substring of abstract or open-access full text",
            "status_meaning": {
                CO_MENTIONED: "one sentence of the cited paper names both entities",
                SUBSTITUTED: "a different paper names both entities; not grounded",
                DATABASE: "a KEGG reaction in the species' pathway maps grounds the edge",
                UNGROUNDED: "no paper found that names both entities",
            },
            "perturbation_dataset_sha256": sha,
        },
        "summary": {
            "edges": e_sum, "perturbations": t_sum,
            "grounded": (e_sum[CO_MENTIONED] + t_sum[CO_MENTIONED]
                         + e_sum[DATABASE] + t_sum[DATABASE]),
            "claims": len(e_rows) + len(t_rows),
            "opposite_class_cue": sum(1 for r in t_rows
                                      if cues.OPPOSITE_CLASS_FLAG in r["flags"]),
            "quote_check": summarise_quotes(e_rows + t_rows),
            "papers": len(papers),
            "papers_with_fulltext": sum(1 for p in papers.values() if p.get("has_fulltext")),
        },
        "papers": papers,
        "edges": e_rows,
        "perturbations": t_rows,
    }

    # I3: write evidence.json BEFORE --apply touches curated_edges.json / the raw
    # dataset, so a write-back failure there (a URL-form DOI dump_slim's schema
    # rejects, say) still leaves a complete evidence.json on disk instead of losing
    # the whole verification run. The original code wrote evidence.json only after
    # --apply, so a failure there lost everything this run found.
    os.makedirs(os.path.join(net, "data"), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)

    apply_error = None
    if apply:
        try:
            flags = apply_flags(net, e_rows, t_rows, skip_perturbations=only_new)
        except Exception as exc:                      # e.g. pydantic ValidationError
            apply_error = exc
            print(f"\nerror writing flags to data/: {exc}\n"
                  f"evidence.json was written before this step and is intact.",
                  file=sys.stderr)
        else:
            if not quiet:
                print(f"\nflagged {flags} claim(s) as ungrounded (v: q) in data/; "
                      f"cited DOIs left unchanged")
            if not only_new:
                # --apply may just have rewritten perturbation_dataset.json ("q"
                # flags, bare DOIs); re-stamp the checksum to match and rewrite only
                # that metadata key (checksum AFTER --apply, spec D4).
                new_sha = _pert_sha()
                if new_sha and new_sha != sha:
                    sha = new_sha
                    evidence["metadata"]["perturbation_dataset_sha256"] = sha
                    with open(out_path, "w", encoding="utf-8") as f:
                        json.dump(evidence, f, ensure_ascii=False, indent=2)

    # I2: a raw-dataset edit made between the last full verify and this --only-new
    # run is now visible (the checksum was carried forward, not recomputed) —
    # report it plainly and let check 7 fail, rather than silently re-baselining.
    mismatch = False
    if only_new and prior_sha:
        current_sha = _pert_sha()
        mismatch = bool(current_sha) and current_sha != prior_sha
        if mismatch:
            print(f"\nwarning: data/perturbation_dataset.json has changed since the "
                  f"last full verify (checksum {prior_sha[:12]}... recorded, "
                  f"{current_sha[:12]}... now). evidence.json's rows were still "
                  f"merged and written; run a full verify (drop --only-new) to accept "
                  f"this edit and refresh the checksum.", file=sys.stderr)

    if not quiet:
        print_report(name, e_rows, t_rows, papers, time.time() - started, retry)
        print(f"\nwrote {out_path}")

    # In-memory signals only (never written to evidence.json) for main()'s exit code.
    if apply_error is not None:
        evidence["_apply_error"] = str(apply_error)
    if mismatch:
        evidence["_only_new_checksum_mismatch"] = True
    return evidence


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verify DOIs and ground evidence for a FLASH-P network.")
    ap.add_argument("network", nargs="+", help="network directory (containing data/)")
    ap.add_argument("--apply", action="store_true",
                    help="flag ungrounded claims (v: q) in data/; cited DOIs are never "
                         "replaced (default: report only)")
    ap.add_argument("--only-new", action="store_true",
                    help="verify only claims whose (kind, id) is absent from the existing "
                         "data/evidence.json and merge them in (e.g. refinement-added edges)")
    ap.add_argument("--offline", action="store_true",
                    help="use the cache only; make no network requests")
    ap.add_argument("--no-fulltext", action="store_true",
                    help="skip open-access full-text retrieval (abstracts only)")
    ap.add_argument("--max-rounds", type=int, default=3,
                    help="repair search rounds per claim (default 3)")
    ap.add_argument("--candidates", type=int, default=8,
                    help="candidate papers examined per round (default 8)")
    ap.add_argument("--cache", default=None, help="path to the paper cache DB")
    ap.add_argument("--quiet", action="store_true", help="summary only")
    ap.add_argument("--workers", type=int, default=8,
                    help="concurrent records to resolve at once (default 8; "
                         "1 = old sequential behaviour). Verification is network-"
                         "latency-bound, not CPU-bound, so this is the main lever "
                         "on wall-clock time; per-host request pacing is unchanged.")
    args = ap.parse_args(argv)

    cfg = Config(max_rounds=args.max_rounds, candidates_per_round=args.candidates,
                 fulltext=not args.no_fulltext, offline=args.offline)

    worst = 0
    for net in args.network:
        if not os.path.isdir(net):
            print(f"not a directory: {net}", file=sys.stderr)
            worst = 2
            continue
        ev = verify_network(net, cfg, apply=args.apply, quiet=args.quiet,
                            cache=args.cache, workers=args.workers,
                            only_new=args.only_new)
        # I2/I3: an apply-repairs failure or an --only-new checksum mismatch is
        # more serious than "some claims are still ungrounded" — evidence.json is
        # intact either way (written before --apply ran), but say so with a
        # harder exit code than the routine "some claims ungrounded" case.
        # Test for presence, not truthiness: an exception with an empty message is
        # still a failed write-back.
        apply_failed = ev.pop("_apply_error", None) is not None
        checksum_moved = ev.pop("_only_new_checksum_mismatch", False)
        if apply_failed or checksum_moved:
            worst = max(worst, 2)
        q = ev["summary"]["edges"].get(UNGROUNDED, 0) + \
            ev["summary"]["perturbations"].get(UNGROUNDED, 0)
        worst = max(worst, 1 if q else 0)
    return worst


if __name__ == "__main__":
    import cli_exit
    cli_exit.run(main)
