"""
Step 1.6a — prepare the evidence reader's batches (spec 2026-10-09 §3-4).

For every edge and test: fetch the cited paper (cache, OpenAlex, Europe PMC, open full text),
look up Step 1's quote exactly, and write the located quote with two sentences either side
for the reader (``flashp-evidence-reader``, Haiku). Claims with no quote, a quote not in the
paper, or no retrievable paper are settled here and never reach the reader. The batches hold
names and text only — never an edge's sign, a test's direction, its perturbation type or DOI —
so the reader cannot be steered by the claim.

    python Agent/shared/evidence_prepare.py <NET> [--only-new] [--out-dir DIR] [--offline]

Then dispatch one reader per batch, then ``evidence_compare.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from typing import List, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli_exit                                        # noqa: E402
import light_io                                        # noqa: E402
import verify_evidence as ve                           # noqa: E402
from provenance import Config, Store, judge, litapi   # noqa: E402
from provenance.ground import norm, split_sentences, ground   # noqa: E402
from provenance.quote import (ABSENT, FOUND, UNVERIFIABLE, QuoteCheck, check_quote,   # noqa: E402
                              check_quote_on_record)
from provenance.resolve import _add_europepmc, _open_record   # noqa: E402
from provenance.store import default_path
from provenance.litapi import bare_doi              # noqa: E402

BATCH_DIR = os.path.join("data", "evidence_batches")


def load_claims(net: str) -> Tuple[List[dict], List[dict], dict]:
    """Edges and tests as plain records (``verify_evidence.collect_claims`` without its
    alias claim), each test also carrying ``inv`` from the raw dataset."""
    edges, tests, meta = ve.collect_claims(net)
    inv = {}
    path = os.path.join(net, "data", "perturbation_dataset.json")
    if os.path.isfile(path):
        for p in light_io.load(path).get("perturbations", []):
            inv[p.get("test_id") or p.get("id")] = bool(p.get("inverse_measure") or p.get("inv"))
    for r in edges + tests:
        r.pop("claim", None)
    for t in tests:
        t["inv"] = inv.get(t["id"], False)
    return edges, tests, meta


def phenotype_of(meta: dict) -> Tuple[str, str]:
    """(phenotype node, the definition the reader judges trait identity against)."""
    node = meta.get("phenotype_node") or str(meta.get("phenotype", "")).replace(" ", "_")
    bits = [str(meta.get("phenotype") or "").strip(), str(meta.get("phenotype_up") or "").strip()]
    comps = meta.get("phenotype_components") or []
    if comps:
        bits.append("components: " + ", ".join(comps))
    return node, "; ".join(b for b in bits if b)


def node_full_names(net: str) -> dict:
    """{node: full name} from ``curated_edges.json`` (``fn``, written by Step 1); empty when
    the file has none."""
    path = os.path.join(net, "data", "curated_edges.json")
    if not os.path.isfile(path):
        return {}
    return {k: v for k, v in (light_io.load(path).get("fn") or {}).items() if v}


def full_names_for(names: List[str], full: dict) -> dict:
    """{item name: full name} for each of an item's names that has one: the name itself, or
    for a test label ("DXR oe", "D10 (CCD8) ko") the gene it starts with; case aside."""
    upper = {k.upper(): v for k, v in full.items()}
    out = {}
    for n in names:
        head = re.sub(r"\(.*?\)", " ", n).split()
        for cand in (n, head[0] if head else ""):
            v = full.get(cand) or upper.get(cand.upper())
            if v:
                out[n] = v
                break
    return out


def fingerprint(kind: str, rec: dict) -> str:
    """What the reader's item was built from: the cited paper, the quote and the names. A
    change to any of them makes a prepared item stale. The sign and outcome direction
    remain blinded; the comparison also checks recorded intervention and host context
    when the prepared item includes them."""
    names = [rec.get("s"), rec.get("t")] if kind == "edge" else [rec.get("g")]
    key = [ve._norm_doi(rec.get("doi")), (rec.get("quote") or "").strip(), names]
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def reader_rows(rows: List[dict]) -> List[dict]:
    """Prior evidence.json rows this method wrote. Rows from verify_evidence.py (no
    ``judgement``) are never reused: --only-new re-reads those claims instead of mixing
    co-mention statuses into a reader evidence file."""
    return [r for r in (rows or []) if r.get("judgement")]


def fetch_cited(doi: str, store: Store, cfg: Config, seen: Optional[set] = None) -> None:
    """Make sure the cited paper's record (abstract, and the PMCID full text needs) is
    cached, once per DOI per run. The quote check fetches open full text itself when the
    abstract lacks it."""
    if seen is not None:
        if doi in seen:
            return
        seen.add(doi)
    tried: list = []
    since = litapi.transient_failures()
    rec = _open_record(doi, store, cfg, tried)
    if cfg.offline or store.is_miss(doi):
        return
    if rec is None or not rec.get("abstract") or not rec.get("pmcid"):
        _add_europepmc(rec, doi, store, cfg, tried, since)


def context_window(located: str, locator: str, abstract: str, fulltext: str, n: int = 2) -> str:
    """The sentence(s) holding the located quote, in [[ ]], with ``n`` sentences either side.
    Whole sentences, not the quote alone: "We found that ..." is what tells the reader the
    result is the paper's own. Falls back to the quote alone when no sentence holds it."""
    if locator == "title":
        return f"[[{located}]] Abstract: {abstract}"
    source = abstract if locator == "abstract" else fulltext
    frags = [f for f in located.split(" … ") if f.strip()]
    sents = split_sentences(source or "")
    nsents = [norm(s) for s in sents]
    head = norm(frags[0])[:40] if frags else ""
    tail = norm(frags[-1])[-40:] if frags else ""
    i = next((k for k, s in enumerate(nsents) if head and head in s), None)
    if i is None:
        if len(frags) > 1:
            windows = []
            for fragment in frags:
                match = ground(fragment, abstract or "", fulltext or "")
                windows.append(context_window(match.text, match.locator, abstract, fulltext, n)
                               if match else f"[[{fragment}]]")
            return " … ".join(windows)
        return f"[[{located}]]"
    j = next((k for k in range(i, len(nsents)) if tail and tail in nsents[k]), i)
    if len(frags) > 1 and j - i > 3:
        return " … ".join(context_window(f, locator, abstract, fulltext, n) for f in frags)
    if len(frags) > 1 and (not tail or not any(tail in sentence for sentence in nsents[i:])):
        windows = []
        for fragment in frags:
            match = ground(fragment, abstract or "", fulltext or "")
            windows.append(context_window(match.text, match.locator, abstract, fulltext, n) if match else f"[[{fragment}]]")
        return " … ".join(windows)
    before = " ".join(sents[max(0, i - n):i])
    marked = "[[" + " ".join(sents[i:j + 1]) + "]]"
    after = " ".join(sents[j + 1:j + 1 + n])
    return " ".join(x for x in (before, marked, after) if x)


def presettle(qc) -> Optional[str]:
    """A judgement the script can give without the reader, or None to read it."""
    if not qc.outcome:
        return judge.NO_QUOTE
    if qc.outcome == FOUND:
        return None
    if qc.outcome == ABSENT:
        return judge.QUOTE_ABSENT
    if "not retrieved" in qc.note or "no DOI" in qc.note:
        return judge.PAPER_NOT_FOUND
    return judge.QUOTE_UNVERIFIABLE


def _clear(out_dir: str) -> None:
    if not os.path.isdir(out_dir):
        return
    for name in os.listdir(out_dir):
        if (name == "prepared.json" or name.startswith(("batch_", "retry"))) and name.endswith(".json"):
            os.remove(os.path.join(out_dir, name))


def seed_saved_sources(net: str, store: Store) -> int:
    """Reuse DOI-keyed source material already saved by the preceding research stages."""
    from pathlib import Path
    data = Path(net, "data").resolve()
    manifest = data / "evidence_sources.json"
    if not manifest.is_file():
        return 0
    rows = json.loads(manifest.read_text(encoding="utf-8"))
    count = 0
    for row in rows:
        doi = bare_doi(row.get("doi", ""))
        if not doi or row.get("source") not in {"europepmc", "pubmed", "PMC OAI-PMH"}:
            continue
        record = dict(store.get(doi) or {})
        record.update({k: row[k] for k in ("title", "abstract", "year", "journal", "pmcid", "source")
                       if row.get(k) and not record.get(k)})
        record["doi"] = doi
        if row.get("fulltext_file"):
            path = (data / row["fulltext_file"]).resolve()
            if path.is_relative_to(data) and path.is_file():
                value = path.read_text(encoding="utf-8")
                header, _, article = value.partition("\n")
                if header.startswith("DOI: ") and bare_doi(header[5:].strip()) == doi and article.strip():
                    record["fulltext"] = article.strip()
        if record.get("abstract") or record.get("fulltext"):
            store.put(record)
            count += 1
    return count


def write_progress(out_dir: str, total: int, processed: int, located: int, doi: str = "", phase: str = "locating", seeded: int = 0) -> None:
    """A small atomic status record for any client displaying the native stage."""
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "progress.json")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"total": total, "processed": processed, "located": located,
                   "settled": processed - located, "doi": doi, "phase": phase, "seeded": seeded}, f)
    os.replace(path + ".tmp", path)


def prepare_network(net: str, out_dir: Optional[str] = None, cfg: Optional[Config] = None,
                    cache: Optional[str] = None, only_new: bool = False,
                    batch_size: int = 40, strict_reader: bool = False) -> dict:
    cfg = cfg or Config()
    out_dir = out_dir or os.path.join(net, BATCH_DIR)
    edges, tests, meta = load_claims(net)
    if only_new:
        prior = ve.load_prior(os.path.join(net, "data", ve.EVIDENCE_FILE)) or {}
        edges, _ = ve.split_new("edge", edges, reader_rows(prior.get("edges")))
        tests, _ = ve.split_new("test", tests, reader_rows(prior.get("perturbations")))
    pheno, definition = phenotype_of(meta)
    species = meta.get("species", "")
    full = node_full_names(net)

    claims, items, seen = [], [], set()
    attempted_fulltext = set()
    total = len(edges) + len(tests)
    write_progress(out_dir, total, 0, 0, phase="prefetch")
    with Store(cache or default_path()) as store:
        seeded = seed_saved_sources(net, store)
        ve.prefetch_papers(edges + tests, store, cfg, quiet=True)
        write_progress(out_dir, total, 0, 0, seeded=seeded)
        for kind, recs in (("edge", edges), ("test", tests)):
            for rec in recs:
                key = ve._claim_key(kind, rec)[1]
                try:
                    doi = rec.get("doi", "")
                    sign = (int(rec["x"]) if kind == "edge"
                            else {"up": 1, "dn": -1}.get(rec.get("ed"), 0))
                    paper = store.get(doi) or {}
                    quote = rec.get("quote", "")
                    qc = check_quote(quote, paper.get("abstract", ""), paper.get("fulltext", ""), sign, paper.get("title", ""))
                    # Only climb the retrieval ladder when the actual saved text cannot settle the quote.
                    if qc.outcome == UNVERIFIABLE and doi and doi not in attempted_fulltext:
                        fetch_cited(doi, store, cfg, seen)
                        qc = check_quote_on_record(quote, doi, sign, store, cfg)
                        if qc.outcome == UNVERIFIABLE:
                            attempted_fulltext.add(doi)
                    elif doi and not paper and quote.strip():
                        qc = QuoteCheck(UNVERIFIABLE, note=f"cited paper {doi} not retrieved")
                    entry = {"kind": kind, "id": key, "fp": fingerprint(kind, rec),
                             **({"reader_protocol": 2} if strict_reader else {}),
                             **ve._quote_fields(qc)}
                    settled = presettle(qc)
                    if settled:
                        entry["judgement"] = settled
                        claims.append(entry)
                        write_progress(out_dir, total, len(claims), len(items), rec.get("doi", ""), seeded=seeded)
                        continue
                    paper = store.get(rec["doi"]) or {}
                    fulltext = paper.get("fulltext") or store.get_fulltext(rec["doi"])
                    names = ([rec["s"], rec["t"]] if kind == "edge"
                             else judge.test_names(rec["g"]) + [pheno])
                    locator = qc.locator or ""
                    items.append({
                        "kind": kind, "id": key, "names": names,
                        **({"reader_protocol": 2} if strict_reader else {}),
                        "full_names": full_names_for(names, full),
                        "phenotype": {"name": pheno, "definition": definition},
                        "species": species, "title": paper.get("title", ""),
                        **({"claim_species": rec.get("sp", ""),
                            "claim_intervention": rec.get("pt", "")} if strict_reader and kind == "test" else {}),
                        "year": paper.get("year"),
                        "section": locator.split(":", 1)[1] if ":" in locator else locator,
                        "context": context_window(qc.text, locator, paper.get("abstract", ""),
                                                  fulltext or ""),
                    })
                except Exception as exc:              # one bad record must not stop Step 1.6
                    qc = QuoteCheck(UNVERIFIABLE,
                                    note=f"prepare error: {type(exc).__name__}: {exc}")
                    entry = {"kind": kind, "id": key, "fp": fingerprint(kind, rec),
                             **({"reader_protocol": 2} if strict_reader else {}),
                             **ve._quote_fields(qc), "judgement": judge.QUOTE_UNVERIFIABLE}
                claims.append(entry)
                write_progress(out_dir, total, len(claims), len(items), rec.get("doi", ""), seeded=seeded)

    _clear(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    name = os.path.basename(os.path.abspath(net.rstrip("/\\")))
    batches = []
    size = max(1, batch_size)
    for b, start in enumerate(range(0, len(items), size), 1):
        tag = f"batch_{b:02d}"
        chunk = items[start:start + size]
        with open(os.path.join(out_dir, tag + ".json"), "w", encoding="utf-8") as f:
            json.dump({"network": name, "batch": tag, "items": chunk}, f, ensure_ascii=False, indent=1)
        batches.append(tag)
        for it in chunk:
            for c in claims:
                if (c["kind"], c["id"]) == (it["kind"], it["id"]):
                    c["batch"] = tag
    prepared = {"metadata": {"network": name, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                             "only_new": only_new, "batches": batches},
                "claims": claims}
    with open(os.path.join(out_dir, "prepared.json"), "w", encoding="utf-8") as f:
        json.dump(prepared, f, ensure_ascii=False, indent=1)
    write_progress(out_dir, total, len(claims), len(items), phase="ready", seeded=seeded)
    return prepared


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Prepare evidence reader batches (Step 1.6a).")
    ap.add_argument("network")
    ap.add_argument("--out-dir", default=None)
    ap.add_argument("--only-new", action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--cache", default=None)
    ap.add_argument("--batch-size", type=int, default=24)
    args = ap.parse_args(argv)
    data = os.path.join(args.network, "data")
    if not any(os.path.isfile(os.path.join(data, f))
               for f in ("curated_edges.json", "perturbation_dataset.json")):
        print(f"no Step 1 files under {data}", file=sys.stderr)
        return 2
    out_dir = args.out_dir or os.path.join(args.network, BATCH_DIR)
    p = prepare_network(args.network, out_dir, Config(offline=args.offline), args.cache,
                        args.only_new, args.batch_size, strict_reader=True)
    settled = {}
    for c in p["claims"]:
        if "judgement" in c:
            settled[c["judgement"]] = settled.get(c["judgement"], 0) + 1
    n_items = sum(1 for c in p["claims"] if "batch" in c)
    print(f"{len(p['claims'])} claims: {n_items} for the reader in {len(p['metadata']['batches'])} "
          f"batch(es); settled here: {json.dumps(settled)}")
    paths = [os.path.join(out_dir, b + ".json") for b in p["metadata"]["batches"]]
    print("batches: " + (" ".join(paths) if paths else "none"))
    return 0


def cli(argv: Optional[List[str]] = None) -> None:
    """``main`` with ``exit code: N`` as the last output line (read through ``| tail``)."""
    cli_exit.run(lambda: main(argv))


if __name__ == "__main__":
    cli()
