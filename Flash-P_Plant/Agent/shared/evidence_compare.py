"""
Step 1.6c — turn the evidence reader's records into data/evidence.json (spec 2026-10-09 §6-7).

Reads <NET>/data/evidence_batches/: prepared.json (evidence_prepare.py), the batches and the
reader's *.out.json files. Missing or malformed records are written to retry files for one more
reader each (exit 3): retryRR_NN.json, round RR, at most RETRY_CHUNK items per file, so a later
round never overwrites an earlier round's records; --finalise marks whatever is still missing as not_read. Each claim is read
once: one the reader leaves ungrounded stays ungrounded. Each claim's judgement comes from
provenance/judge.py; `verification` is filled from it (supported and partial -> co-mentioned,
everything else -> ungrounded) so every consumer of evidence.json keeps working.

    python Agent/shared/evidence_compare.py <NET> [--apply] [--finalise] [--out PATH]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from collections import Counter
from typing import Dict, List, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cli_exit                                        # noqa: E402
import evidence_prepare as ep                          # noqa: E402
import light_io                                        # noqa: E402
import verify_evidence as ve                           # noqa: E402
from provenance import Store, judge                    # noqa: E402
from provenance.resolve import CO_MENTIONED, DATABASE, UNGROUNDED   # noqa: E402
from provenance.store import default_path              # noqa: E402

_QUOTE_KEYS = ("quote_check", "quote_source_text", "quote_locator", "quote_direction_ok",
               "quote_note")
_SETTLED_REASON = {
    judge.NO_QUOTE: "Step 1 recorded no quote",
    judge.QUOTE_ABSENT: "the quote is not in the cited paper's open full text",
    judge.QUOTE_UNVERIFIABLE: "the quote is not in the abstract and no open full text exists",
    judge.PAPER_NOT_FOUND: "the cited paper could not be retrieved",
    judge.NOT_READ: "the evidence reader returned no usable record",
}


# Readers drop records from long batches (about 34-40 items in the 2026-10-09 benchmark).
RETRY_CHUNK = 30
# --finalise is a hard failure when more reader items than this are still unread: the readers
# failed across the run, and going on would leave most claims ungrounded.
NOT_READ_SHARE = 0.10
NOT_READ_MIN = 5


def _load_outputs(batch_dir: str) -> Dict[Tuple[str, str], dict]:
    """Every reader record, later files overriding earlier ones (retry files sort after the
    batches, and later rounds after earlier ones)."""
    outs: Dict[Tuple[str, str], dict] = {}
    for path in sorted(glob.glob(os.path.join(batch_dir, "*.out.json"))):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        records = data.get("items", []) if isinstance(data, dict) else data
        for r in records if isinstance(records, list) else []:
            if isinstance(r, dict) and r.get("kind") and r.get("id") is not None:
                outs[(r["kind"], str(r["id"]))] = r
    return outs


def _load_items(batch_dir: str, batches: List[str]) -> Dict[Tuple[str, str], dict]:
    items = {}
    for b in batches:
        with open(os.path.join(batch_dir, b + ".json"), encoding="utf-8") as f:
            for it in json.load(f)["items"]:
                items[(it["kind"], it["id"])] = it
    return items


def _row(kind: str, rec: dict, entry: dict, item: Optional[dict], out: Optional[dict],
         j: str, reason: str, flags: List[str]) -> dict:
    keep = ("eid", "s", "t", "x") if kind == "edge" else ("id", "g", "pt", "ed", "sp")
    row = {k: rec.get(k) for k in keep}
    grounded = j in judge.GROUNDED
    read_sp = (out or {}).get("species", "")
    if kind == "test":
        flags = flags + judge.species_flag(rec.get("sp", ""), read_sp)
    row.update({
        "doi": rec.get("doi", ""), "quote": rec.get("quote", ""), "previous_doi": "",
        "judgement": j, "judgement_reason": reason, "reader": out or {},
        "context": (item or {}).get("context", ""),
        "verification": CO_MENTIONED if grounded else UNGROUNDED,
        "verification_reason": reason,
        "evidence": entry.get("quote_source_text", "") if grounded else "",
        "source_locator": entry.get("quote_locator", "") if grounded else "",
        "confidence": 0.0, "direction_ok": None, "flags": list(dict.fromkeys(flags)), "tried": [],
        "species": rec.get("sp") or read_sp,
        "species_source": "curated" if rec.get("sp") else ("reader" if read_sp else ""),
    })
    if entry.get("reader_protocol") == 2 or item and item.get("reader_protocol") == 2:
        row["reader_protocol"] = 2
    row.update({k: entry.get(k) for k in _QUOTE_KEYS})
    if entry.get("source_review"):
        row["source_review"] = entry["source_review"]
        alternate = entry["source_review"]
        if alternate["mode"] == "alternative" and grounded:
            row["evidence"] = alternate["alternative_text"]
            row["source_locator"] = alternate["alternative_locator"]
            row["verification_reason"] = "; ".join(filter(None, [reason, "independently checked alternative source passage; original quotation was not located"]))
    return row


def compare_network(net: str, batch_dir: Optional[str] = None, out_path: Optional[str] = None,
                    apply: bool = False, finalise: bool = False,
                    cache: Optional[str] = None) -> Tuple[int, Optional[dict]]:
    batch_dir = batch_dir or os.path.join(net, ep.BATCH_DIR)
    default_out = os.path.join(net, "data", ve.EVIDENCE_FILE)
    out_path = out_path or default_out
    in_network = os.path.abspath(out_path) == os.path.abspath(default_out)
    if apply and not in_network:
        print("--apply writes the network's flags; it cannot be used with --out", file=sys.stderr)
        return 2, None

    try:
        with open(os.path.join(batch_dir, "prepared.json"), encoding="utf-8") as f:
            prepared = json.load(f)
        only_new = bool(prepared["metadata"].get("only_new"))
        recheck = bool(prepared["metadata"].get("recheck"))
        source_review = bool(prepared["metadata"].get("source_review"))
        items = _load_items(batch_dir, prepared["metadata"].get("batches", []))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"cannot read the prepared batches in {batch_dir} ({exc}): re-run evidence_prepare",
              file=sys.stderr)
        return 2, None
    outs = _load_outputs(batch_dir)

    problems = {key: judge.validate(it, outs.get(key)) for key, it in items.items()}
    bad = {k: p for k, p in problems.items() if p}
    if bad and not finalise:
        done = glob.glob(os.path.join(batch_dir, "retry??_??.json"))
        rnd = len({os.path.basename(p)[5:7] for p in done}) + 1
        todo = [dict(items[k], problems=p) for k, p in bad.items()]
        paths = []
        for n, i in enumerate(range(0, len(todo), RETRY_CHUNK), 1):
            name = f"retry{rnd:02d}_{n:02d}"
            paths.append(os.path.join(batch_dir, name + ".json"))
            with open(paths[-1], "w", encoding="utf-8") as f:
                json.dump({"network": prepared["metadata"]["network"], "batch": name,
                           "items": todo[i:i + RETRY_CHUNK]}, f, ensure_ascii=False, indent=1)
        # one line, so a `| tail` keeps every path however many files there are
        print(f"retry ({len(todo)} items, {len(paths)} files): {' '.join(paths)}")
        return 3, None

    edges, tests, meta = ep.load_claims(net)
    pheno, _ = ep.phenotype_of(meta)
    entries = {(c["kind"], c["id"]): c for c in prepared["claims"]}
    prior = ve.load_prior(default_out) if only_new else None
    if recheck:
        prior_dir = "evidence_source_review_prior" if source_review else "evidence_recheck_prior"
        prior = ve.load_prior(os.path.join(net, "data", prior_dir, ve.EVIDENCE_FILE))
        if only_new or not prior or set(entries) != set(items):
            print("invalid fixed reread selection", file=sys.stderr)
            return 2, None
        original = {ve._claim_key(kind, row): row for kind, group in
                    (("edge", prior["edges"]), ("test", prior["perturbations"])) for row in group}
        if any(key not in original or original[key]["verification"] != UNGROUNDED
               or (original[key].get("quote_check") == "found") == source_review for key in entries):
            print("reread must match the fixed previously ungrounded claim selection", file=sys.stderr)
            return 2, None

    rows_by_kind = {}
    for kind, recs, prior_key in (("edge", edges, "edges"), ("test", tests, "perturbations")):
        todo, reusable = (ve.split_new(kind, recs, ep.reader_rows((prior or {}).get(prior_key)))
                          if only_new else (recs, {}))
        if recheck:
            todo = []
            reusable = {}
            for rec in recs:
                key = ve._claim_key(kind, rec)
                if key not in original or not ve._same_claim(kind, original[key], rec):
                    print(f"original claim changed: {key}", file=sys.stderr)
                    return 2, None
                if key in entries:
                    todo.append(rec)
                else:
                    reusable[key] = original[key]
        new_rows = []
        for rec in todo:
            key = (kind, ve._claim_key(kind, rec)[1])
            entry = entries.get(key)
            if entry is None or entry.get("fp") != ep.fingerprint(kind, rec):
                why = "is not in" if entry is None else "changed since it was written to"
                print(f"{kind} {key[1]} {why} prepared.json (its DOI, quote or names): "
                      f"re-run evidence_prepare", file=sys.stderr)
                return 2, None
            if "judgement" in entry:
                j, reason, flags, out = entry["judgement"], _SETTLED_REASON[entry["judgement"]], [], None
            elif problems.get(key):
                j, reason, flags, out = judge.NOT_READ, _SETTLED_REASON[judge.NOT_READ], [], None
            else:
                item = items[key]
                if kind == "test" and ("claim_species" in item or "claim_intervention" in item):
                    if (item.get("claim_species", "") != rec.get("sp", "")
                            or item.get("claim_intervention", "") != rec.get("pt", "")):
                        print(f"{key[1]} recorded intervention or host changed since preparation", file=sys.stderr)
                        return 2, None
                out = outs[key]
                # A name the reader gives in words the passage does not contain is not named
                # there; the row keeps the reader's own record, and a flag says which.
                checked, cleared = judge.check_found(items[key], out, pheno)
                j, reason, flags = (judge.judge_edge(rec, checked, pheno) if kind == "edge"
                                    else judge.judge_test(rec, pheno, checked))
                flags = flags + [f"{judge.FOUND_NOT_IN_TEXT}:{n}" for n in cleared]
            new_rows.append(_row(kind, rec, entry, items.get(key), out, j, reason, flags))
        rows_by_kind[kind] = ve.merge_rows(kind, recs, todo, new_rows, reusable)
        if recheck:
            rows_by_kind[kind] = [reusable.get(ve._claim_key(kind, rec), row)
                                  for rec, row in zip(recs, rows_by_kind[kind])]
    e_rows, t_rows = rows_by_kind["edge"], rows_by_kind["test"]

    with Store(cache or default_path()) as store:
        dois = [r["doi"] for r in e_rows + t_rows if r.get("doi")]
        fulltexts = ve.write_fulltexts(net, dois, store) if in_network else {}
        papers = dict((prior or {}).get("papers") or {})
        papers.update(ve.build_papers(dois, store, fulltexts))
        papers = {d: papers[d] for d in sorted(papers) if d in set(dois)}

    pert_path = os.path.join(net, "data", "perturbation_dataset.json")

    def _sha() -> str:
        return light_io.sha256_file(pert_path) if os.path.isfile(pert_path) else ""

    prior_sha = ((prior or {}).get("metadata") or {}).get("perturbation_dataset_sha256", "")
    sha = prior_sha or _sha()
    e_sum, t_sum = ve.summarise(e_rows), ve.summarise(t_rows)
    evidence = {
        "metadata": {
            "flash_p_version": meta.get("flash_p_version", ""),
            "phenotype": meta.get("phenotype", ""), "species": meta.get("species", ""),
            "verified_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "method": "reader",
            "status_meaning": {
                CO_MENTIONED: "the evidence reader found the cited sentence supports the claim "
                              "(judgement supported or partial)",
                UNGROUNDED: "contradicted, unsupported, or the sentence could not be read",
            },
            "perturbation_dataset_sha256": sha,
        },
        "summary": {
            "edges": e_sum, "perturbations": t_sum,
            "grounded": (e_sum[CO_MENTIONED] + t_sum[CO_MENTIONED]
                         + e_sum[DATABASE] + t_sum[DATABASE]),
            "claims": len(e_rows) + len(t_rows),
            "judgement": {"edges": dict(Counter(r.get("judgement", "") for r in e_rows)),
                          "perturbations": dict(Counter(r.get("judgement", "") for r in t_rows))},
            "quote_check": ve.summarise_quotes(e_rows + t_rows),
            "papers": len(papers),
            "papers_with_fulltext": sum(1 for p in papers.values() if p.get("has_fulltext")),
        },
        "papers": papers, "edges": e_rows, "perturbations": t_rows,
    }
    if recheck:
        if source_review and prior.get("metadata", {}).get("reread"):
            evidence["metadata"]["reread"] = prior["metadata"]["reread"]
        evidence["metadata"]["source_review" if source_review else "reread"] = {
            "reviewed": len(entries),
            "unchanged": len(e_rows) + len(t_rows) - len(entries),
            "unavailable": prepared.get("unavailable", []),
            "previous_grounded": prior["summary"]["grounded"],
        }
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)

    code = 1 if (e_sum[UNGROUNDED] + t_sum[UNGROUNDED]) else 0
    unread = sum(1 for k in items if problems.get(k))
    if finalise and unread > max(NOT_READ_MIN, NOT_READ_SHARE * len(items)):
        print(f"{unread} of {len(items)} reader items have no usable record after the retries: "
              f"the evidence readers failed; stop and report", file=sys.stderr)
        code = 2
    if apply:
        try:
            ve.apply_flags(net, e_rows, t_rows, skip_perturbations=only_new)
        except Exception as exc:                       # e.g. a schema error on write-back
            print(f"error writing flags: {exc}; evidence.json is intact", file=sys.stderr)
            return 2, evidence
        if not only_new and _sha() != sha:
            evidence["metadata"]["perturbation_dataset_sha256"] = _sha()
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(evidence, f, ensure_ascii=False, indent=2)
    if only_new and prior_sha and _sha() and _sha() != prior_sha:
        print("warning: perturbation_dataset.json changed since the last full evidence check",
              file=sys.stderr)
        code = 2
    return code, evidence


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Evidence reader records -> evidence.json (Step 1.6c).")
    ap.add_argument("network")
    ap.add_argument("--batch-dir", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--finalise", action="store_true")
    ap.add_argument("--cache", default=None)
    args = ap.parse_args(argv)
    code, ev = compare_network(args.network, args.batch_dir, args.out, args.apply,
                               args.finalise, args.cache)
    if ev is not None:
        j = ev["summary"]["judgement"]
        print(f"edges: {json.dumps(j['edges'])}")
        print(f"tests: {json.dumps(j['perturbations'])}")
        print(f"grounded {ev['summary']['grounded']} of {ev['summary']['claims']} claims; exit {code}")
    return code


def cli(argv: Optional[List[str]] = None) -> None:
    """``main`` with ``exit code: N`` as the last output line (the orchestrator reads it
    through ``| tail``; hands-off runs cannot read ``$?``)."""
    cli_exit.run(lambda: main(argv))


if __name__ == "__main__":
    cli()
