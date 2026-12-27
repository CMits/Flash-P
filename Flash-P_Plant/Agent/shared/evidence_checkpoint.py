#!/usr/bin/env python3
"""Verify that a full evidence pass preserves claims and has a verdict for each ID."""
import argparse
import json
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import light_io
from provenance import judge
from provenance.litapi import bare_doi
from provenance.resolve import normalise_status, UNGROUNDED
from schemas import EvidenceFile


def verify(net):
    data = Path(net) / "data"
    evidence = json.loads((data / "evidence.json").read_text(encoding="utf-8"))
    EvidenceFile.model_validate(evidence)
    for name, group, key, row_key in (
        ("curated_edges.json", "edges", "edge_id", "eid"),
        ("perturbation_dataset.json", "perturbations", "test_id", "id"),
    ):
        before = light_io.load(str(data / "evidence_prior" / name))
        after = light_io.load(str(data / name))
        original, actual = before[group], after[group]
        rows = evidence[group]
        row_ids = {r[row_key] for r in rows}
        if len(rows) != len(row_ids) or row_ids != {r[key] for r in original}:
            raise ValueError(f"Evidence rows do not cover every original {group} ID exactly once.")
        if len(actual) != len(original):
            raise ValueError(f"Number of {group} changed.")
        # The existing schema writer canonicalizes an omitted optional component list.
        for document in (before, after):
            if not document.get("metadata", {}).get("phenotype_components"):
                document["metadata"].pop("phenotype_components", None)
        if {k:v for k,v in before.items() if k != group} != {k:v for k,v in after.items() if k != group}:
            raise ValueError(f"Non-claim data changed in {name}.")
        by_id = {r[row_key]: r for r in rows}
        for old, new in zip(original, actual):
            def canon(record):
                record = dict(record)
                record.pop("verification", None)
                if record.get("doi"):
                    record["doi"] = bare_doi(record["doi"])
                return record
            if canon(old) != canon(new):
                raise ValueError(f"Original scientific record {old[key]} changed.")
            row = by_id[old[key]]
            if row.get("judgement") not in judge.JUDGEMENTS:
                raise ValueError(f"Missing judgement for {old[key]}.")
            if bare_doi(row.get("doi", "")) != bare_doi(old.get("doi", "")):
                raise ValueError(f"DOI changed for {old[key]}.")
            ungrounded = normalise_status(row.get("verification", "")) == UNGROUNDED
            if (new.get("verification") == "q") != ungrounded:
                raise ValueError(f"Evidence flag disagrees for {old[key]}.")
    # A scoped review may alter its assigned literature verdicts, and KEGG may update
    # database records. All unassigned literature assessments must stay identical.
    for folder, queue in (("evidence_recheck_prior", "evidence_recheck"),
                          ("evidence_source_review_prior", "evidence_source_review")):
        prior_path = data / folder / "evidence.json"
        queue_path = data / queue / "prepared.json"
        if not prior_path.is_file() or not queue_path.is_file():
            continue
        prior = json.loads(prior_path.read_text(encoding="utf-8"))
        selection = json.loads(queue_path.read_text(encoding="utf-8"))["claims"]
        keys = {(row["kind"], row["id"]) for row in selection}
        # For the combined checkpoint allow later source review IDs when checking the
        # original reread, and retain the separate earlier source-review baseline.
        if folder == "evidence_recheck_prior" and (data / "evidence_source_review/prepared.json").is_file():
            later = json.loads((data / "evidence_source_review/prepared.json").read_text(encoding="utf-8"))["claims"]
            keys.update((row["kind"], row["id"]) for row in later)
        for kind, group, id_key in (("edge", "edges", "eid"), ("test", "perturbations", "id")):
            after = {row[id_key]: row for row in evidence[group]}
            for row in prior[group]:
                if (kind, row[id_key]) in keys:
                    continue
                current = after[row[id_key]]
                # KEGG can add or remove its database assessment for an ungrounded
                # literature claim. No other field in that claim may change.
                ignore = {"kegg", "verification", "verification_reason"} if row["judgement"] not in judge.GROUNDED else set()
                if {k:v for k,v in row.items() if k not in ignore} != {k:v for k,v in current.items() if k not in ignore}:
                    raise ValueError(f"Unassigned reader decision changed: {row[id_key]}")
    for group in ("edges", "perturbations"):
        for row in evidence[group]:
            review = row.get("source_review") or {}
            if review.get("mode") != "alternative":
                continue
            paper = evidence["papers"][row["doi"]]
            source = paper.get("abstract", "")
            if review["alternative_locator"].startswith("full_text"):
                path = (data / paper["fulltext_file"]).resolve()
                if not path.is_relative_to(data.resolve()):
                    raise ValueError("Alternative source path escapes the evidence archive.")
                source = path.read_text(encoding="utf-8")
            if review["alternative_text"] not in source or (row["judgement"] in judge.GROUNDED and row["evidence"] != review["alternative_text"]):
                raise ValueError("Alternative source sentence is not an exact saved source passage.")
    print(json.dumps(evidence["summary"], ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network")
    verify(parser.parse_args().network)
