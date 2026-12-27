"""Prepare an independent reread of located, ungrounded claims in a completed evidence pass.

The earlier judgments, reader batches and scientific files remain available. The new
reader sees only the original claim's names, recorded intervention/host and cited text.
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import evidence_prepare as ep
from provenance.resolve import UNGROUNDED
import verify_evidence as ve

DIRECTORY = "evidence_recheck"
PRIOR = "evidence_recheck_prior"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def prepare(network, batch_size=16):
    data = Path(network) / "data"
    archive = data / PRIOR
    out = data / DIRECTORY
    if archive.exists() or out.exists():
        raise ValueError("The fixed reread is already prepared; use its saved batches.")
    evidence = read(data / "evidence.json")
    prepared = read(data / "evidence_batches/prepared.json")
    edges, tests, _ = ep.load_claims(str(network))
    records = {ve._claim_key(kind, rec): rec
               for kind, group in (("edge", edges), ("test", tests)) for rec in group}
    source_items = {
        (item["kind"], item["id"]): item
        for name in prepared["metadata"]["batches"]
        for item in read(data / "evidence_batches" / (name + ".json"))["items"]
    }
    entries = {(c["kind"], c["id"]): c for c in prepared["claims"]}
    selected = []
    unavailable = []
    for kind, group in (("edge", "edges"), ("test", "perturbations")):
        for row in evidence[group]:
            if row["verification"] != UNGROUNDED:
                continue
            key = ve._claim_key(kind, row)
            if key not in source_items or row.get("quote_check") != "found":
                unavailable.append({"kind": kind, "id": key[1], "reason": row["judgement_reason"]})
                continue
            rec, entry = records[key], entries[key]
            if not ve._same_claim(kind, row, rec) or entry["fp"] != ep.fingerprint(kind, rec):
                raise ValueError(f"Claim changed since the original read: {key}.")
            item = dict(source_items[key])
            if kind == "test":
                item["claim_species"] = rec.get("sp", "")
                item["claim_intervention"] = rec.get("pt", "")
            paper = evidence["papers"].get(row["doi"], {})
            fulltext = ""
            if paper.get("fulltext_file"):
                path = (data / paper["fulltext_file"]).resolve()
                if path.is_relative_to(data.resolve()) and path.is_file():
                    fulltext = path.read_text(encoding="utf-8")
            quote = row["quote_source_text"]
            locator = row["quote_locator"]
            abstract = paper.get("abstract", "")
            source = abstract if locator == "abstract" else fulltext
            if source:
                from provenance.ground import ground
                if ground(quote, abstract, fulltext):
                    item["context"] = ep.context_window(quote, locator, abstract, fulltext, n=6)
            item["reader_protocol"] = 2
            selected.append((dict(entry), item))

    if not selected:
        raise ValueError("No located ungrounded claims remain to reread.")
    archive.mkdir()
    shutil.copy2(data / "evidence.json", archive / "evidence.json")
    out.mkdir()
    batches = []
    size = max(1, batch_size)
    claims = []
    for index, start in enumerate(range(0, len(selected), size), 1):
        name = f"batch_{index:02d}"
        chunk = selected[start:start + size]
        batches.append(name)
        write(out / (name + ".json"), {"network": Path(network).name, "batch": name,
                                     "items": [item for _, item in chunk]})
        for entry, _ in chunk:
            entry["batch"] = name
            claims.append(entry)
    write(out / "prepared.json", {
        "metadata": {"network": Path(network).name, "batches": batches, "recheck": True},
        "claims": claims, "unavailable": unavailable,
    })
    print(f"Reread {len(selected)} located ungrounded claims; {len(unavailable)} lack a located quotation.")
    print("batches: " + " ".join(str(out / (name + ".json")) for name in batches))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network")
    parser.add_argument("--batch-size", type=int, default=24)
    args = parser.parse_args()
    prepare(args.network, args.batch_size)
