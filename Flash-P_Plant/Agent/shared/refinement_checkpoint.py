#!/usr/bin/env python3
"""Native Step 5: fixed visible assessment, durable diagnoses and iteration comparison."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path


if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import light_io
from snapshot_iteration import init_iteration0, next_iteration
from validation_common import held_out_ids, ungrounded_selection_ids
from validation_progress import ValidationProgress
from validator_checkpoint import METHODS, fit_rows
from model_judge_audit import load, save

SCRIPT = Path(__file__).resolve().parent
FIXED = ["network/network.json", "network/algebraic_equations.json", "network/ode_equations.json",
         "network/node_annotations.json", "data/perturbation_dataset.json",
         "data/reconciled_perturbation_dataset.json", "data/holdout.json",
         "validation/ode_validation_results.json", "validation/script_validation_results.json",
         "validation/rwr_validation_results.json", "validation/failure_review_queue.json",
         "validation/failure_analysis.json", "validation/validation_quality.json"]


def digest(net):
    return {name: hashlib.sha256((net / name).read_bytes()).hexdigest() for name in FIXED if (net / name).exists()}


def reports(net, iteration):
    directory = best_model.iteration_paths(net, iteration).results_dir
    return {method: load(directory / best_model.ITERATION_RESULT_NAMES[method]) for method, *_ in METHODS}


def fixed_scores(net, current, manifest):
    """Score the same baseline-visible records against their original observations."""
    original = reports(net, 0)
    result = {}
    eligible = set(manifest["eligible_ids"])
    for method, report in current.items():
        rows = {row["test_id"]: row for row in report["detailed_results"]}
        comparable = []
        new_failures, recovered, missing = [], [], []
        for prior in original[method]["detailed_results"]:
            tid = prior["test_id"]
            if tid not in eligible:
                continue
            after = rows.get(tid)
            correct = bool(after and after["converged"] and after["predicted_direction"] == prior["expected_direction"])
            comparable.append({"expected_direction": prior["expected_direction"], "correct": correct})
            if after is None:
                missing.append(tid)
            if prior["correct"] and not correct:
                new_failures.append(tid)
            if not prior["correct"] and correct:
                recovered.append(tid)
        result[method] = {**fit_rows(comparable), "new_failures": new_failures, "recovered": recovered, "missing": missing}
    return result


def search_records(net):
    path = net / "data/lit_search_log.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def prepare(net):
    directory = net / "refinement"
    if (directory / "manifest.json").exists():
        raise ValueError("Refinement already prepared.")
    init_iteration0(net)
    source = load(net / "validation/failure_review_queue.json")["failures"]
    audit = {row["test_id"]: row for row in load(net / "validation/failure_analysis.json")["failures"]}
    held = held_out_ids(net)
    excluded = ungrounded_selection_ids(net)
    base = reports(net, 0)
    eligible = {row["test_id"] for row in base["ODE"]["detailed_results"]} - held - excluded
    visible = [{**row, "validator_review": audit[row["test_id"]]} for row in source if row["test_id"] not in held]
    manifest = {"baseline_inputs": digest(net), "failure_total": len(source),
                "search_log_count": len(search_records(net)),
                "reserved_ids": sorted(row["test_id"] for row in source if row["test_id"] in held),
                "visible_ids": [row["test_id"] for row in visible],
                "eligible_ids": sorted(eligible),
                "ungrounded_visible_ids": sorted(row["test_id"] for row in visible if row["test_id"] in excluded)}
    manifest["baseline_scores"] = fixed_scores(net, base, manifest)
    save(directory / "manifest.json", manifest)
    save(directory / "visible_failure_queue.json", {"failures": visible})
    (directory / "diagnosis_parts").mkdir()
    publish_report(net)
    print(f"Prepared {len(visible)} visible disagreements; {len(manifest['reserved_ids'])} held-out disagreements reserved for reporting.")


def diagnoses(net):
    directory = net / "refinement"
    manifest = load(directory / "manifest.json")
    allowed = set(manifest["visible_ids"])
    found = {}
    for part in sorted((directory / "diagnosis_parts").glob("part_*.json")):
        for row in load(part)["decisions"]:
            tid = row["test_id"]
            if tid not in allowed or tid in found or row.get("outcome") not in {"propose", "retain", "defer", "evidence_limited"} or not row.get("reason"):
                raise ValueError(f"Invalid or duplicate visible diagnosis: {tid}")
            if tid in manifest["ungrounded_visible_ids"] and row["outcome"] == "propose":
                raise ValueError(f"Ungrounded observation {tid} cannot drive refinement")
            found[tid] = row
    if set(found) != allowed:
        raise ValueError(f"Missing visible diagnoses: {sorted(allowed - set(found))}")
    if "search_log_count" in manifest:
        review = load(directory / "cluster_reviews.json")["clusters"]
        known_queries = {row["query"] for row in search_records(net)[manifest["search_log_count"]:] if not row.get("failed")}
        accounted = []
        for cluster in review:
            ids = cluster.get("ids", [])
            accounted.extend(ids)
            classification = cluster.get("classification")
            if classification not in {"mechanism_gap","context_or_encoding","framework_limitation","method_artifact","evidence_limited"}:
                raise ValueError("Invalid cluster classification.")
            if not cluster.get("conclusion"):
                raise ValueError("Each cluster needs a scientific conclusion.")
            queries = cluster.get("search_queries", [])
            if not set(queries)<=known_queries:
                raise ValueError("Cluster search query not recorded in this run.")
            if classification in {"mechanism_gap","context_or_encoding"} and not queries:
                sources=cluster.get("source_checks", [])
                if not sources or any(not entry.get("doi") or not entry.get("quote") for entry in sources) or not cluster.get("source_resolution"):
                    raise ValueError("Investigate actionable clusters with targeted searches or exact resolving archived evidence.")
        if len(accounted)!=len(set(accounted)) or set(accounted)!=allowed:
            raise ValueError("Cluster ledger must account for each visible disagreement exactly once.")
    return found


def trial_digest(folder):
    names = ("network_snapshot.json","equations_snapshot.json","reconciled_perturbation_dataset_snapshot.json",
             "algebraic_validation_results.json","ode_validation_results.json","rwr_validation_results.json",
             "ode_sensitivity_results.json","rwr_sensitivity_results.json")
    return {name: hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in names}


def latest_comparisons(net):
    directory = net / "refinement"
    return [load(path) for path in sorted(directory.glob("iteration_*/comparison.json"))]


def selected(net):
    return next((row["iteration"] for row in reversed(latest_comparisons(net)) if row["kept"]), 0)


def publish_report(net):
    directory = net / "refinement"
    best = selected(net)
    comparisons = latest_comparisons(net)
    iterations = [0] + [row["iteration"] for row in comparisons]
    history, fixes = [], []
    for iteration in iterations:
        current = reports(net, iteration)
        entry = {"iteration": iteration, "description": "Fixed baseline" if iteration == 0 else next(row["reason"] for row in comparisons if row["iteration"] == iteration)}
        for method, report in current.items():
            entry[method.lower()+"_accuracy"] = report["metrics"]["changed_fit"]
        entry["failures"] = [row["test_id"] for row in current["ODE"]["detailed_results"] if not row["correct"]]
        part = directory / f"iteration_{iteration}" / "fixes_applied.json"
        edits = load(part)["fixes"] if part.exists() else []
        entry.update(fixes_applied=len(edits), edges_added=sum(row["action"]=="edge_addition" for row in edits),
                     edges_removed=sum(row["action"]=="edge_removal" for row in edits))
        history.append(entry)
        fixes.extend(edits)
    model = light_io.read_raw(str(best_model.iteration_paths(net, best).network), "network")
    meta = {key:model["metadata"].get(key,"") for key in ("flash_p_version","phenotype","species","created")}
    meta.update(iterations_run=len(comparisons), best_iteration=best)
    entry = history[iterations.index(best)]
    save(directory / "refinement_report.json", {"metadata":meta,"iteration_history":history,"fixes_applied":fixes,
         "best_model": {"location":f"refinement/iteration_{best}/","total_nodes":len(model["nodes"]),"total_edges":len(model["edges"]),
                        **{name:entry[name] for name in ("ode_accuracy","algebraic_accuracy","rwr_accuracy")}}})


def start(net):
    diagnoses(net)
    if len(latest_comparisons(net)) >= 2:
        raise ValueError("The two-iteration checkpoint is complete.")
    folder = next_iteration(net, selected(net))
    save(folder / "parent.json", {"iteration": selected(net)})
    print(folder)


def candidate_integrity(net, parent, number, current, fixes):
    """Reject a scoring gain if the candidate breaks encoding or evidence provenance."""
    before = light_io.read_raw(str(best_model.iteration_paths(net,parent).network), "network")
    after = light_io.read_raw(str(best_model.iteration_paths(net,number).network), "network")
    tests = light_io.read_raw(str(best_model.iteration_paths(net,number).tests), "reconciled")["perturbations"]
    nodes = {row["id"] for row in after["nodes"]}
    def references(row):
        return set().union(*(set(row.get(key) or {}) for key in ("m","exo","bm","be")))
    invalid_targets = {row["id"]:sorted(references(row)-nodes) for row in tests if references(row)-nodes}
    def edge_key(row):
        return (row.get("s",row.get("source")), row.get("t",row.get("target")), row.get("x",row.get("sign")))
    older = {edge_key(row) for row in before["edges"]}
    evidence = load(net/"data/evidence.json")
    by_eid = {row["eid"]:row for row in evidence.get("edges",[])}
    unsupported = []
    for edge in after["edges"]:
        if edge_key(edge) in older:
            continue
        row = by_eid.get(edge.get("eid",edge.get("edge_id")),{})
        if row.get("judgement")!="supported" and row.get("verification")!="database":
            unsupported.append({"edge":edge_key(edge),"eid":edge.get("eid",edge.get("edge_id")),"judgement":row.get("judgement","missing")})
    # A removal must identify the exact original edge's source and quote, independently of the new phenotype disagreement.
    missing_source_review=[]
    for fix in fixes:
        if fix.get("action")=="edge_removal" and (not fix.get("original_edge_doi") or not fix.get("original_edge_quote") or not fix.get("context_justification")):
            missing_source_review.append(fix.get("description",""))
    nonconverged={method:report["metrics"].get("non_converged",0) for method,report in current.items() if report["metrics"].get("non_converged",0)}
    return {"invalid_targets":invalid_targets,"unsupported_added_edges":unsupported,"missing_removal_source_reviews":missing_source_review,"nonconverged":nonconverged}


def evaluate(net, number):
    directory = net / "refinement"
    manifest = load(directory / "manifest.json")
    if digest(net) != manifest["baseline_inputs"]:
        raise ValueError("Fixed baseline inputs changed.")
    known = diagnoses(net)
    folder = directory / f"iteration_{number}"
    if number not in (1,2) or (folder / "comparison.json").exists():
        raise ValueError("Evaluate one new candidate iteration.")
    parent = load(folder / "parent.json")["iteration"]
    if parent != selected(net):
        raise ValueError("Candidate must start from the retained model.")
    fixes = load(folder / "fixes_applied.json")
    plan = load(folder / "plan.json")
    affected = set(plan["affected_ids"])
    if not affected or not affected <= set(manifest["eligible_ids"]) or not any(known.get(tid,{}).get("outcome")=="propose" for tid in affected):
        raise ValueError("Plan must document an eligible visible proposed failure.")
    if not fixes["fixes"] or any(not row.get("reason") or not row.get("biological_justification") for row in fixes["fixes"]):
        raise ValueError("Every candidate fix needs a biological justification.")
    for row in fixes["fixes"]:
        if row.get("action") in {"edge_addition","edge_removal","sign_change","node_split"} and not row.get("doi"):
            raise ValueError("Structural fix lacks a DOI.")
        if row.get("test_id") and row["test_id"] not in manifest["eligible_ids"]:
            raise ValueError("A held-out or ungrounded test was edited.")
    before_tests = light_io.read_raw(str(best_model.iteration_paths(net,parent).tests),"reconciled")["perturbations"]
    after_tests = light_io.read_raw(str(best_model.iteration_paths(net,number).tests),"reconciled")["perturbations"]
    before_by_id = {row["id"]:row for row in before_tests}
    after_by_id = {row["id"]:row for row in after_tests}
    changed_ids = {tid for tid in before_by_id.keys()|after_by_id.keys() if before_by_id.get(tid)!=after_by_id.get(tid)}
    # Checklist flags can change for all tests when the network changes. Actual encoding/label changes must be authorized.
    modified = {tid for tid in changed_ids if {k:v for k,v in before_by_id.get(tid,{}).items() if k!="fl"} != {k:v for k,v in after_by_id.get(tid,{}).items() if k!="fl"}}
    documented = {row.get("test_id") for row in fixes["fixes"] if row.get("test_id")}
    if not modified<=documented or not modified<=set(manifest["eligible_ids"]):
        raise ValueError(f"Undocumented or ineligible encoding changes: {sorted(modified-documented)}")
    subprocess.run([sys.executable,str(SCRIPT/"validate_schema.py"),str(folder/"fixes_applied.json")],check=True)
    env=dict(os.environ,FLASHP_VALIDATION_PROGRESS="1",OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",VECLIB_MAXIMUM_THREADS="1")
    for method, script, _, _, options in METHODS:
        progress=ValidationProgress(folder,method)
        progress.enabled=True
        progress.emit("method_started")
        args=[item for item in options if item!="--validation-equations"]
        log=folder/(method.lower()+"_native.log")
        with log.open("w") as stream:
            result=subprocess.run([sys.executable,str(SCRIPT/script),str(net),"--iteration",str(number),*args,"--csv","--full-state"],stdout=stream,stderr=subprocess.STDOUT,env=env)
        if result.returncode:
            progress.emit("method_error",exit_code=result.returncode)
            raise RuntimeError(f"{method} failed; inspect {log}")
        report=load(folder/best_model.ITERATION_RESULT_NAMES[method])
        progress.emit("method_completed",metrics=report["metrics"],parameters=report.get("parameters",{}),best_alpha=report.get("best_alpha"))
    gate=subprocess.run([sys.executable,str(SCRIPT/"check_network_structure.py"),str(net),"--iteration",str(number),"--dry-run"],capture_output=True,text=True)
    (folder/"structure_check.log").write_text(gate.stdout+gate.stderr)
    current=reports(net,number)
    scores=fixed_scores(net,current,manifest)
    prior=fixed_scores(net,reports(net,parent),manifest)
    old,new=prior["ODE"],scores["ODE"]
    gain=round(new["changed"]["fit"]-old["changed"]["fit"],6)
    integrity=candidate_integrity(net,parent,number,current,fixes["fixes"])
    integrity_ok=not any(integrity.values())
    kept=gate.returncode==0 and integrity_ok and gain>=.5 and new["all"]["correct"]>=old["all"]["correct"] and new["unchanged"]["correct"]>=old["unchanged"]["correct"]
    reason=("Accepted: fixed visible changed fit improved, with unchanged and all-observation agreement preserved." if kept else
            "Reverted: structure check failed." if gate.returncode else
            "Reverted: candidate has unresolved evidence provenance, invalid encoded targets, or nonconvergence." if not integrity_ok else
            "Reverted: required improvement or unchanged/all-observation safeguards were not met.")
    comparison={"iteration":number,"parent":parent,"kept":kept,"reason":reason,"gain":gain,"structure_passed":gate.returncode==0,
                "fixed_scores":scores,"parent_scores":prior,"native_metrics":{method:report["metrics"] for method,report in current.items()},
                "fixes":fixes["fixes"],"integrity":integrity,"snapshot_hashes":trial_digest(folder)}
    save(folder/"comparison.json",comparison)
    fixes["results"]={**{method.lower()+"_accuracy":report["metrics"]["changed_fit"] for method,report in current.items()},"kept":kept,"reason":reason}
    save(folder/"fixes_applied.json",fixes)
    publish_report(net)
    print(json.dumps({"iteration":number,"kept":kept,"reason":reason,"fixed_visible_ODE_before":old["changed"],"fixed_visible_ODE_after":new["changed"],"new_failures":new["new_failures"],"recovered":new["recovered"]}))


def verify(net):
    directory=net/"refinement"
    manifest=load(directory/"manifest.json")
    known=diagnoses(net)
    if digest(net)!=manifest["baseline_inputs"]:
        raise ValueError("Fixed baseline inputs changed.")
    comparisons=latest_comparisons(net)
    for candidate in comparisons:
        folder=directory/f"iteration_{candidate['iteration']}"
        if candidate.get("snapshot_hashes") and candidate["snapshot_hashes"]!=trial_digest(folder):
            raise ValueError("A compared snapshot or numerical result was edited afterward.")
    if len(best_model.iteration_numbers(net))!=len(comparisons)+1:
        raise ValueError("A candidate snapshot has no native comparison.")
    if not comparisons and any(row["outcome"]=="propose" for row in known.values()):
        raise ValueError("A proposed package was never tested.")
    publish_report(net)
    report=load(directory/"refinement_report.json")
    subprocess.run([sys.executable,str(SCRIPT/"validate_schema.py"),str(directory/"refinement_report.json")],check=True)
    check=subprocess.run([sys.executable,str(SCRIPT/"check_network_structure.py"),str(net),"--dry-run"],capture_output=True,text=True)
    (directory/"final_structure_check.log").write_text(check.stdout+check.stderr)
    if check.returncode:
        raise ValueError("Retained model did not pass the native structure check.")
    result={"verified":True,"diagnosed":len(known),"reserved":len(manifest["reserved_ids"]),"total":manifest["failure_total"],
            "iterations":len(comparisons),"best_iteration":report["metadata"]["best_iteration"],"counts":dict(Counter(row["outcome"] for row in known.values()))}
    save(directory/"refinement_verification.json",result)
    print(json.dumps(result))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net",type=Path)
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--prepare",action="store_true")
    action.add_argument("--start",action="store_true")
    action.add_argument("--evaluate",type=int)
    action.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    net=args.net.resolve()
    if args.prepare:prepare(net)
    elif args.start:start(net)
    elif args.evaluate is not None:evaluate(net,args.evaluate)
    else:verify(net)
