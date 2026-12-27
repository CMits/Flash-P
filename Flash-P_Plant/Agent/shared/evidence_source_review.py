"""Prepare a narrow source review of unlocated quotations from a saved evidence pass."""
from __future__ import annotations

import argparse
import shutil
from difflib import SequenceMatcher
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import evidence_prepare as ep
import evidence_recheck as er
import verify_evidence as ve
from provenance import judge
from provenance.ground import norm, split_sentences, ground, MIN_QUOTE_CHARS
from provenance.quote import check_quote, FOUND
from provenance.resolve import UNGROUNDED

DIRECTORY = "evidence_source_review"
PRIOR = "evidence_source_review_prior"


def alternative_sentence(quote, abstract, fulltext):
    """Suggest only a very close, unique source sentence. Never call a fuzzy match exact."""
    query = norm(quote)
    if len(query) < MIN_QUOTE_CHARS:
        return None
    candidates = {}
    for source in (abstract, fulltext):
        for sentence in split_sentences(source or ""):
            candidate = norm(sentence)
            if not candidate or not 0.65 <= len(candidate) / len(query) <= 1.6:
                continue
            score = SequenceMatcher(None, query, candidate, autojunk=False).ratio()
            if score >= 0.88:
                candidates[candidate] = (score, sentence)
    ranked = sorted(candidates.values(), reverse=True)
    if not ranked or len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.03:
        return None
    score, sentence = ranked[0]
    match = ground(sentence, abstract, fulltext)
    return (score, match) if match else None


def prepare(network):
    data = Path(network) / "data"
    archive, out = data / PRIOR, data / DIRECTORY
    if archive.exists() or out.exists():
        raise ValueError("This source review was already prepared.")
    evidence = er.read(data / "evidence.json")
    edges, tests, meta = ep.load_claims(str(network))
    records = {ve._claim_key(kind, rec): rec
               for kind, group in (("edge", edges), ("test", tests)) for rec in group}
    pheno, definition = ep.phenotype_of(meta)
    full_names = ep.node_full_names(str(network))
    claims, items, unavailable = [], [], []
    for kind, group in (("edge", "edges"), ("test", "perturbations")):
        for row in evidence[group]:
            if row["verification"] != UNGROUNDED or row.get("quote_check") == FOUND:
                continue
            key = ve._claim_key(kind, row)
            rec = records[key]
            if not ve._same_claim(kind, row, rec):
                raise ValueError(f"Source claim changed: {key}")
            paper = evidence["papers"].get(row["doi"], {})
            abstract, title = paper.get("abstract", ""), paper.get("title", "")
            fulltext = ""
            if paper.get("fulltext_file"):
                path = (data / paper["fulltext_file"]).resolve()
                if path.is_relative_to(data.resolve()) and path.is_file():
                    fulltext = path.read_text(encoding="utf-8")
            sign = int(rec["x"]) if kind == "edge" else {"up":1, "dn":-1}.get(rec.get("ed"), 0)
            check = check_quote(row["quote"], abstract, fulltext, sign, title)
            source_review = {"previous_quote_check": row["quote_check"], "previous_quote_note": row["quote_note"]}
            if check.outcome == FOUND:
                quote, locator = check.text, check.locator
                source_review["mode"] = "exact"
            else:
                proposed = alternative_sentence(row["quote"], abstract, fulltext)
                if not proposed:
                    unavailable.append({"kind":kind, "id":key[1], "reason":check.note})
                    continue
                score, match = proposed
                quote, locator = match.text, match.locator
                source_review.update({"mode":"alternative", "alternative_text":quote,
                                      "alternative_locator":locator, "similarity":round(score, 4)})
            entry = {"kind":kind, "id":key[1], "fp":ep.fingerprint(kind,rec),
                     "reader_protocol":2, "batch":"batch_01", "source_review":source_review,
                     **ve._quote_fields(check)}
            names = [rec["s"],rec["t"]] if kind == "edge" else judge.test_names(rec["g"]) + [pheno]
            item = {"kind":kind,"id":key[1],"names":names,"reader_protocol":2,
                    "full_names":ep.full_names_for(names,full_names),
                    "phenotype":{"name":pheno,"definition":definition},
                    "species":meta.get("species",""),"title":title,
                    "section":locator,"context":ep.context_window(quote,locator,abstract,fulltext,n=6)}
            if kind=="test":
                item.update({"claim_species":rec.get("sp",""),"claim_intervention":rec.get("pt","")})
            claims.append(entry)
            items.append(item)
    if not items:
        raise ValueError("No exact or alternative source passages recovered from the archive.")
    archive.mkdir()
    shutil.copy2(data/"evidence.json",archive/"evidence.json")
    out.mkdir()
    er.write(out/"batch_01.json",{"network":Path(network).name,"batch":"batch_01","items":items})
    er.write(out/"prepared.json",{"metadata":{"network":Path(network).name,"batches":["batch_01"],"recheck":True,"source_review":True},"claims":claims,"unavailable":unavailable})
    print(f"Prepared {len(items)} exact or alternative source passages; {len(unavailable)} still unavailable.")
    print(f"batches: {out/'batch_01.json'}")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("network")
    prepare(parser.parse_args().network)
