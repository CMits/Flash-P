#!/usr/bin/env python3
"""Prepare, merge and verify the native Step 3 reconciliation decision ledger."""
import argparse
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

import sys
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from model_judge_audit import load, save

FIELDS = ("id", "g", "pt", "ed", "d", "sp", "inv")
ENCODING_FIELDS = {"ng", "m", "exo", "cb", "rt", "bm", "be", "fl"}
BASELINES = {"WT", "mutant", "epistasis", "condition"}
TYPES = {"em", "ci", "oa", "fm", "cm", "cc", "ta", "mm", "ctl"}
REASONS = {"no_node", "missing_component", "missing_comparator", "uncertain_identity", "unrepresentable"}
UNRESOLVED_FLAGS = {"condition_unencoded", "environment_zero", "self_baseline", "reference_line"}


def inputs(net):
    raw = load(net / "data/perturbation_dataset.json")
    model = load(net / "network/network.json")
    evidence_path = net / "data/evidence.json"
    evidence = load(evidence_path) if evidence_path.exists() else {}
    return raw, model, {row["id"]: row for row in evidence.get("perturbations", [])}


def evidence_quality(test, evidence):
    if test.get("v") == "q" or evidence.get("judgement") == "ungrounded":
        return "ungrounded"
    return evidence.get("judgement") or "unreviewed"


def prepare(net, batch_size=30):
    raw, model, evidence = inputs(net)
    folder = net / "data/perturbation_reconciliation"
    folder.mkdir(exist_ok=True)
    (folder / "parts").mkdir(exist_ok=True)
    nodes = model["nodes"]
    lookup = defaultdict(list)
    for node in nodes:
        for field, kind in (("al", "oa"), ("mb", "cm")):
            for name in node.get(field) or []:
                lookup[name.casefold()].append({"node":node["id"],"mapping":kind})
        lookup[node["id"].casefold()].append({"node":node["id"],"mapping":"exact_name"})
    rows = []
    for test in raw["perturbations"]:
        ev = evidence.get(test["id"], {})
        hints = {part: lookup[part.casefold()] for part in
                 (p.strip() for p in re.split(r"\s*\+\s*", test["g"])) if part.casefold() in lookup}
        reader = ev.get("reader") or {}
        source={key:ev[key] for key in ("judgement_reason","flags") if ev.get(key)}
        seen_quotes={" ".join(str(test.get("qt","")).split())}
        for key in ("quote_source_text","evidence"):
            quote=ev.get(key)
            normalized=" ".join(str(quote or "").split())
            if normalized and normalized not in seen_quotes:
                source[key]=quote
                seen_quotes.add(normalized)
        rows.append({"test":test,"quality":evidence_quality(test,ev),"source":source,
                     "reader":{key:reader.get(key) for key in ("found","identity_match","trait_match","perturbation","comparisons","species","note") if reader.get(key)},
                     "mapping_hints":hints})
    # Group by intervention type to make repeated encodings easier to review consistently.
    rows.sort(key=lambda item:(item["test"]["pt"], item["test"]["id"]))
    batches = []
    for i in range(0,len(rows),batch_size):
        name = f"batch_{i//batch_size+1:02}.json"
        # One compact record per line is convenient for both the agent and its scratch scripts.
        records=",\n".join(json.dumps(row,ensure_ascii=False,separators=(",",":")) for row in rows[i:i+batch_size])
        (folder / name).write_text('{"cases":[\n'+records+'\n]}\n',encoding="utf-8")
        batches.append({"file":name,"ids":[item["test"]["id"] for item in rows[i:i+batch_size]]})
    save(folder / "manifest.json", {"total":len(rows),"batches":batches,
        "phenotype_node":raw["metadata"].get("phenotype_node"),"nodes":nodes})
    return len(rows), len(batches)


def exact_quote(quote, test, ev):
    normalize = lambda value: " ".join(str(value or "").split())
    q = normalize(quote)
    return bool(q) and any(q in normalize(value) for value in (
        test.get("qt"),ev.get("quote"),ev.get("quote_source_text"),ev.get("evidence"),ev.get("context")))


def validate_encoding(row, test, ev, nodes):
    encoding = row.get("encoding")
    if not isinstance(encoding,dict) or set(encoding)-ENCODING_FIELDS:
        raise ValueError(f"{test['id']}: invalid encoding fields")
    if encoding.get("cb") not in BASELINES or encoding.get("rt") not in TYPES:
        raise ValueError(f"{test['id']}: invalid baseline or reconciliation type")
    if not isinstance(encoding.get("ng"),list) or not encoding["ng"] or not set(encoding["ng"]).issubset(nodes):
        raise ValueError(f"{test['id']}: ng must list existing model nodes")
    for field in ("m","exo","bm","be"):
        values = encoding.get(field, {})
        if not isinstance(values,dict) or not set(values).issubset(nodes):
            raise ValueError(f"{test['id']}: {field} references a missing node or is not a dictionary")
        if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 for value in values.values()):
            raise ValueError(f"{test['id']}: invalid {field} modifier")
    if not {"m","exo"}.issubset(encoding):
        raise ValueError(f"{test['id']}: both m and exo are required")
    if not (set(encoding["m"])|set(encoding["exo"])).issubset(encoding["ng"]):
        raise ValueError(f"{test['id']}: ng omits an intervention")
    for mapping in row.get("component_mappings",[]):
        parts={part.strip().casefold() for part in re.split(r"\s*\+\s*",test["g"])}
        target=mapping.get("node")
        if (str(mapping.get("component","")).strip().casefold() not in parts
                or target not in set(encoding["m"])|set(encoding["exo"])
                or not str(mapping.get("reason","")).strip()
                or not exact_quote(mapping.get("quote"),test,ev)):
            raise ValueError(f"{test['id']}: component mapping needs an original named component, actual model intervention and exact source")
    correction = row.get("direction_correction")
    if correction:
        if (encoding["cb"]!="epistasis" or correction.get("ed") not in {"up","dn","nc"}
                or correction.get("ed")==test["ed"] or not encoding.get("bm")
                or not correction.get("comparator") or not exact_quote(correction.get("quote"),test,ev)):
            raise ValueError(f"{test['id']}: direction change requires an exact source quote and explicit comparator")
    flags = encoding.get("fl",[])
    if not isinstance(flags,list) or not all(isinstance(flag,str) for flag in flags):
        raise ValueError(f"{test['id']}: flags must be strings")
    if any(flag.startswith("out_of_scope:") for flag in flags) and not exact_quote(row.get("flag_quote"),test,ev):
        raise ValueError(f"{test['id']}: out-of-scope flag requires the exact evidence sentence")
    record = {key:test[key] for key in FIELDS if key in test}
    record.update(encoding)
    if correction:
        record["ed"] = correction["ed"]
    if evidence_quality(test,ev)=="ungrounded":
        record["fl"] = list(dict.fromkeys([*flags,"evidence_ungrounded"]))
    return record


def merge(net, verify_only=False):
    raw, model, evidence = inputs(net)
    folder = net / "data/perturbation_reconciliation"
    manifest = load(folder / "manifest.json")
    tests = {row["id"]:row for row in raw["perturbations"]}
    nodes = {row["id"] for row in model["nodes"]}
    decisions = {}
    for path in sorted((folder / "parts").glob("part_*.json")):
        for row in load(path)["decisions"]:
            tid = row.get("id")
            if tid not in tests or tid in decisions:
                raise ValueError(f"Unknown or duplicate decision {tid}")
            if row.get("decision") not in {"encoded","excluded"} or not str(row.get("reason","")).strip():
                raise ValueError(f"{tid}: missing review decision/reason")
            if row["decision"]=="excluded" and (row.get("category") not in REASONS or row.get("encoding")):
                raise ValueError(f"{tid}: excluded record needs an exclusion category and no encoding")
            decisions[tid] = row
    expected = {tid for batch in manifest["batches"] for tid in batch["ids"]}
    if expected != set(tests) or set(decisions)!=expected:
        raise ValueError(f"Missing decisions ({len(expected-set(decisions))}): {sorted(expected-set(decisions))}")
    records = []
    ledger = []
    for tid,test in tests.items():
        row=decisions[tid]
        ev=evidence.get(tid,{})
        if row["decision"]=="encoded":
            records.append(validate_encoding(row,test,ev,nodes))
        ledger.append({**row,"gene":test["g"],"perturbation":test["pt"],"original_direction":test["ed"],
                       "species":test.get("sp",""),"doi":test["d"],"evidence_quality":evidence_quality(test,ev)})
    metadata={key:value for key,value in raw["metadata"].items() if key!="total_perturbations"}
    metadata.update(total_found=len(tests),total_tested=len(records))
    output=net / "data/reconciled_perturbation_dataset.json"
    ledger_path=folder / "review.json"
    if not verify_only:
        save(output,{"metadata":metadata,"perturbations":records})
        save(ledger_path,{"decisions":ledger})
        return {"total":len(tests),"encoded":len(records),"excluded":len(tests)-len(records)}
    actual=load(output)
    if actual["metadata"].get("total_found")!=len(tests) or actual["metadata"].get("total_tested")!=len(records) or actual["metadata"].get("phenotype_node")!=model["metadata"].get("phenotype_node"):
        raise ValueError("Reconciled metadata does not match the fixed input")
    if len(actual["perturbations"])!=len(records):
        raise ValueError("Reconciled records do not match the complete decisions")
    by_id={row["id"]:row for row in actual["perturbations"]}
    for row in records:
        saved=by_id.get(row["id"],{})
        for key,value in row.items():
            if key=="fl":
                if not set(value).issubset(saved.get("fl",[])):
                    raise ValueError(f"{row['id']}: missing recorded flags")
            elif saved.get(key,{} if key in {"m","exo","bm","be"} else None)!=value:
                raise ValueError(f"{row['id']}: reconciled {key} differs from its recorded decision")
        if set(saved.get("fl",[]))&UNRESOLVED_FLAGS:
            raise ValueError(f"{row['id']}: unresolved encoding flag {set(saved['fl'])&UNRESOLVED_FLAGS}")
    if load(ledger_path)["decisions"]!=ledger:
        raise ValueError("Saved review ledger differs from decision parts")
    flags=Counter(flag.split(":",1)[0] for row in actual["perturbations"] for flag in row.get("fl",[]))
    counts=Counter(row["evidence_quality"] for row in ledger if row["decision"]=="encoded")
    result={"total":len(tests),"encoded":len(records),"excluded":len(tests)-len(records),
            "evidence_quality":dict(counts),"exclusion_reasons":dict(Counter(row["category"] for row in ledger if row["decision"]=="excluded")),
            "flags":dict(flags),"direction_corrections":sum(bool(row.get("direction_correction")) for row in ledger)}
    save(folder / "verification.json",result)
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net",type=Path)
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--merge",action="store_true")
    mode.add_argument("--verify",action="store_true")
    mode.add_argument("--case",help="Print a single original experiment and its full archived evidence context")
    args=parser.parse_args()
    if args.case:
        raw,_,evidence=inputs(args.net)
        test=next(row for row in raw["perturbations"] if row["id"]==args.case)
        print(json.dumps({"test":test,"evidence":evidence.get(args.case)},ensure_ascii=False,indent=2))
    elif args.merge or args.verify:
        print(json.dumps(merge(args.net,args.verify)))
    else:
        total,batches=prepare(args.net)
        print(f"Prepared {total} original experiments in {batches} review batches.")
