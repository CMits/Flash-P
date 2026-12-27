#!/usr/bin/env python3
"""Run native Step 4 solvers and assemble auditable baseline validation reports."""
import argparse
import json
import os
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path


if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import light_io
from builder_tests import leaked_held_out
from model_judge_audit import load, save
from validation_common import held_out_ids, load_perturbations, simulation_states
from validation_progress import ValidationProgress

METHODS = (
    ("Algebraic", "flashp_validator.py", "script_validation_results.json", "steady_state_dump.json", []),
    ("ODE", "ode_validator.py", "ode_validation_results.json", "ode_steady_state_dump.json", ["--sensitivity", "--validation-equations"]),
    ("RWR", "rwr_validator.py", "rwr_validation_results.json", "rwr_steady_state_dump.json", ["--sensitivity"]),
)
CATEGORIES = {"framework_limitation","composite_collapse","epistasis_complexity","combined_perturbation","edge_case"}
SCRIPT = Path(__file__).resolve().parent


def run(net):
    directory = net / "validation"
    directory.mkdir(exist_ok=True)
    env = dict(os.environ, FLASHP_VALIDATION_PROGRESS="1", OMP_NUM_THREADS="1",
               OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1")
    preflight = ValidationProgress(directory, "Preparation")
    preflight.enabled = True
    preflight.emit("method_started")
    try:
        subprocess.run([sys.executable,str(SCRIPT/"validate_pipeline_inputs.py"),str(net),"--step","4"],check=True,env=env)
    except subprocess.CalledProcessError as error:
        preflight.emit("method_error", exit_code=error.returncode)
        raise
    preflight.emit("method_completed")
    for method, script, filename, dump, options in METHODS:
        progress = ValidationProgress(directory, method)
        progress.enabled = True
        progress.emit("method_started")
        log = directory / (method.lower() + "_native.log")
        command = [sys.executable,str(SCRIPT/script),str(net),*options,"--csv","--full-state"]
        with log.open("w",encoding="utf-8") as stream:
            completed = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, env=env)
        print("\n".join(log.read_text(encoding="utf-8").splitlines()[-25:]),flush=True)
        if completed.returncode or not (directory/filename).exists() or not (directory/dump).exists():
            progress.emit("method_error",exit_code=completed.returncode)
            raise RuntimeError(f"{method} did not complete; see {log}")
        report = load(directory/filename)
        progress.emit("method_completed",metrics=report["metrics"],parameters=report.get("parameters",{}),
                      best_alpha=report.get("best_alpha"))
    prepare(net)


def fit_rows(rows):
    changed = [r for r in rows if r["expected_direction"] != "unchanged"]
    unchanged = [r for r in rows if r["expected_direction"] == "unchanged"]
    def score(group):
        hits=sum(bool(row["correct"]) for row in group)
        return {"correct":hits,"total":len(group),"fit":round(100*hits/len(group),1) if group else None}
    return {"changed":score(changed),"unchanged":score(unchanged),"all":score(rows)}


def report_data(net):
    directory=net/"validation"
    model=light_io.read_raw(str(net/"network/network.json"),"network")
    raw=light_io.read_raw(str(net/"data/perturbation_dataset.json"),"perturbation_dataset")
    encoded=light_io.read_raw(str(net/"data/reconciled_perturbation_dataset.json"),"reconciled")["perturbations"]
    evidence_path=net/"data/evidence.json"
    evidence=load(evidence_path) if evidence_path.exists() else {}
    by_id={row["id"]:row for row in encoded}
    raw_by_id={row["id"]:row for row in raw["perturbations"]}
    ev={row["id"]:row for row in evidence.get("perturbations",[])}
    quality={tid:("ungrounded" if raw_by_id.get(tid,{}).get("v")=="q" or "evidence_ungrounded" in row.get("fl",[])
                  else ev.get(tid,{}).get("judgement","unreviewed")) for tid,row in by_id.items()}
    species=model["metadata"].get("species","")
    held=held_out_ids(net)
    direct_leak=leaked_held_out(str(net),held)
    environment={row["id"] for row in model["nodes"] if light_io.normalise_node_type(row.get("ty",row.get("type")) )=="ENVIRONMENT"}
    groups=defaultdict(set)
    for pert in load_perturbations(str(net/"data/reconciled_perturbation_dataset.json"),environment):
        key=json.dumps(simulation_states(pert),sort_keys=True)
        groups[key].add(pert.test_id)
    repeated_leak=set().union(*(ids&held for ids in groups.values() if ids-held)) if groups else set()
    independent_held=held-direct_leak-repeated_leak
    reports={}
    failures={}
    strata={}
    expected_ids=set(by_id)
    for method,_,filename,dump,_ in METHODS:
        report=load(directory/filename)
        metrics=report["metrics"]
        rows=report["detailed_results"]
        ids=[row["test_id"] for row in rows]
        if len(ids)!=len(set(ids)) or not set(ids)<=expected_ids:
            raise ValueError(f"{method}: unexpected or duplicate scored IDs")
        skipped=set(metrics.get("skipped_tests") or [])
        duplicate=set(metrics.get("duplicate_tests") or [])
        conflict={tid for item in metrics.get("conflicting_tests") or [] for tid in item.get("tests",[])}
        self_baseline=set(metrics.get("self_baseline_tests") or [])
        unaccounted=expected_ids-set(ids)-skipped-duplicate-conflict-self_baseline
        if unaccounted or metrics.get("unknown_modifier_nodes"):
            raise ValueError(f"{method}: unaccounted tests or missing model targets {sorted(unaccounted)}")
        if set(ids)&(skipped|duplicate|conflict|self_baseline):
            raise ValueError(f"{method}: a scored test was also excluded")
        states={row["test_id"]:row for row in load(directory/dump)}
        for row in rows:
            tid=row["test_id"]
            test=by_id[tid]
            if row["expected_direction"]!=light_io.normalise_direction(test["ed"]) or str(row.get("evidence_doi","")).lower()!=str(test["d"]).lower():
                raise ValueError(f"{method}: observed direction or DOI changed for {tid}")
            state=states.get(tid)
            if not state or "reference" not in state.get("steady_state_values",{}):
                raise ValueError(f"{method}: actual reference state missing for {tid}")
            vectors = state["steady_state_values"]
            phenotype = row["phenotype_node"]
            for vector, value_key in (("reference", "comparison_baseline_value"), ("perturbed", "perturbed_value")):
                if abs(vectors[vector][phenotype] - row[value_key]) > 1.1e-6:
                    raise ValueError(f"{method}: saved {vector} phenotype differs from result for {tid}")
            if not row["correct"]:
                failures.setdefault(tid,{})[method]=row
        reports[method]=report
        strata[method]={
            "all_scored":fit_rows(rows),
            "evidence":{name:fit_rows([row for row in rows if quality[row["test_id"]]==name]) for name in sorted(set(quality.values()))},
            "focal_species":fit_rows([row for row in rows if species and str(by_id[row["test_id"]].get("sp","")).casefold()==species.casefold()]),
            "other_or_unspecified_species":fit_rows([row for row in rows if not species or str(by_id[row["test_id"]].get("sp","")).casefold()!=species.casefold()]),
            "eligible_visible":fit_rows([row for row in rows if row["test_id"] not in held and quality[row["test_id"]]!="ungrounded"]),
            "independent_heldout":fit_rows([row for row in rows if row["test_id"] in independent_held and quality[row["test_id"]]!="ungrounded"]),
            "heldout_scored":fit_rows([row for row in rows if row["test_id"] in held]),
            "duplicates":sorted(duplicate),"conflicts":sorted(conflict),"self_baseline":sorted(self_baseline),
            "skipped":sorted(skipped),"nonconverged":[row["test_id"] for row in rows if not row.get("converged",True)]
        }
    selected_equations = load(directory/"ode_equations.json")
    selected_params = reports["ODE"]["parameters"]
    if any(selected_equations["metadata"][key] != selected_params[key] for key in ("K", "n")):
        raise ValueError("ODE equation documentation differs from selected parameters")
    def regulators(equations):
        return {row.get("node", row.get("n")): (sorted(row.get("activators", row.get("a", []))), sorted(row.get("inhibitors", row.get("inh", [])))) for row in equations}
    algebraic_equations = light_io.read_raw(str(net/"network/algebraic_equations.json"), "algebraic_equations")
    if regulators(selected_equations["equations"]) != regulators(algebraic_equations["equations"]):
        raise ValueError("ODE equation documentation differs from the fixed regulator topology")
    ode_grid=load(directory/"ode_sensitivity_results.json")["results_grid"]
    rwr_grid=load(directory/"rwr_sensitivity_results.json")["results"]
    if {(r["K"],r["n"]) for r in ode_grid}!={(k,n) for k in (.1,.5,1.,2.,5.,10.) for n in (1,2,3,4)}:
        raise ValueError("ODE sensitivity grid is incomplete")
    if {r["alpha"] for r in rwr_grid}!={.5,.6,.7,.75,.8,.85,.9,.95,.99}:
        raise ValueError("RWR sensitivity grid is incomplete")
    meta={key:model["metadata"].get(key,"") for key in ("flash_p_version","phenotype","species","created")}
    return meta,reports,failures,by_id,raw_by_id,quality,strata,{"original_heldout":len(held),"encoded_heldout":len(held&expected_ids),
         "direct_source_overlap":sorted(direct_leak),"repeated_encoding_overlap":sorted(repeated_leak),
         "independent_encoded_heldout":len(independent_held&expected_ids)}


def prepare(net):
    meta,reports,failures,encoded,raw,quality,strata,heldout=report_data(net)
    directory=net/"validation"
    scores={}
    entries=[]
    strengths={"Algebraic":"Fixed algebraic parameters.","ODE":"Reported mechanistic steady-state model.","RWR":"Independent signed-network propagation."}
    weaknesses={"Algebraic":"Geometric-mean attenuation and saturation.","ODE":"Hill parameter sensitivity and possible nonconvergence.","RWR":"Signal propagation approximates multi-input gates."}
    for method,report in reports.items():
        m=report["metrics"]
        failed=[row["test_id"] for row in report["detailed_results"] if not row["correct"]]
        score={"accuracy":m["changed_fit"],"correct":m["changed_correct"],"total_tested":m["changed_total"],
               "kappa":m["cohens_kappa"],"mcc":m["mcc"],"convergence_rate":m.get("convergence_rate"),"failures":failed}
        parameters=""
        if method=="ODE":
            score.update(best_K=report["parameters"]["K"],best_n=report["parameters"]["n"])
            parameters=f"K={score['best_K']}, n={score['best_n']}"
        elif method=="RWR":
            score["best_alpha"]=report.get("best_alpha",report["parameters"].get("alpha"))
            parameters=f"alpha={score['best_alpha']}"
        scores[method.lower()]=score
        entries.append({"method":method,**{key:score[key] for key in ("accuracy","kappa","mcc","convergence_rate","failures")},"best_params":parameters,"strengths":strengths[method],"weaknesses":weaknesses[method]})
    ode=reports["ODE"]
    s=ode["summary"]
    save(directory/"accuracy_metrics.json",{"metadata":meta,"tests":{"total":s["total_perturbations"],"tested":s["tested"],"skipped":s.get("skipped",0)},**scores})
    valid=[entry for entry in entries if entry["accuracy"] is not None]
    best=max(valid,key=lambda entry:(entry["accuracy"],entry["kappa"],entry["mcc"])) if valid else None
    save(directory/"method_comparison.json",{"metadata":meta,"summary":{"reported_method":"ODE","reported_fit":ode["metrics"]["changed_fit"],"best_method":best["method"] if best else None,"best_accuracy":best["accuracy"] if best else None,"recommendation":"Review scientific coverage, evidence quality, convergence and failures before refinement."},"comparison":entries})
    queue=[]
    for tid,methods in failures.items():
        test=encoded[tid]
        queue.append({"test_id":tid,"encoding":test,"original_quote":raw[tid].get("qt",""),"evidence_quality":quality[tid],
            "failed_methods":{name:{key:row.get(key) for key in ("predicted_direction","expected_direction","comparison_baseline_value","perturbed_value","ratio","converged","path")} for name,row in methods.items()}})
    save(directory/"failure_review_queue.json",{"failures":queue})
    (directory/"failure_review_parts").mkdir(exist_ok=True)
    save(directory/"validation_quality.json",{"original_experiments":len(raw),"encoded_experiments":len(encoded),
        "evidence_quality":dict(Counter(quality.values())),"heldout":heldout,"methods":strata,
        "failure_queue_total":len(queue),"selection_policy":"Only visible grounded scored observations select sensitivity parameters; ODE is the reported method."})
    print(f"Prepared the exact {len(queue)}-experiment failure queue; native scores and quality report saved.",flush=True)


def verify(net):
    directory=net/"validation"
    meta,reports,failures,encoded,raw,quality,strata,heldout=report_data(net)
    decisions={}
    for path in sorted((directory/"failure_review_parts").glob("part_*.json")):
        for row in load(path)["decisions"]:
            tid=row.get("test_id")
            if tid not in failures or tid in decisions or row.get("category") not in CATEGORIES or not str(row.get("explanation","")).strip() or not isinstance(row.get("fixable"),bool):
                raise ValueError(f"Invalid failure review {tid}")
            if row["fixable"] and not str(row.get("fix_strategy","")).strip():
                raise ValueError(f"{tid}: fixable failure needs a bounded proposed strategy")
            decisions[tid]=row
    if set(decisions)!=set(failures):
        raise ValueError(f"Missing failure decisions: {sorted(set(failures)-set(decisions))}")
    results=[]
    for tid,methods in failures.items():
        row=decisions[tid]
        report=methods.get("ODE") or next(iter(methods.values()))
        results.append({"test_id":tid,"gene":report["gene"],"perturbation_type":report["perturbation_type"],
            "expected_direction":report["expected_direction"],"predicted_direction":report["predicted_direction"],
            "category":row["category"],"explanation":f"Failed methods: {', '.join(methods)}. {row['explanation']}",
            "evidence":encoded[tid]["d"],"fixable":row["fixable"],"fix_strategy":row.get("fix_strategy","")})
    summary={"total_failures":len(results),"by_category":dict(Counter(row["category"] for row in results)),
        "fixable_count":sum(row["fixable"] for row in results),"unfixable_count":sum(not row["fixable"] for row in results)}
    save(directory/"failure_analysis.json",{"metadata":meta,"failures":results,"summary":summary})
    for method,report in reports.items():
        saved=load(directory/"accuracy_metrics.json")[method.lower()]
        metrics=report["metrics"]
        for key,original in (("accuracy","changed_fit"),("correct","changed_correct"),("total_tested","changed_total"),("kappa","cohens_kappa"),("mcc","mcc")):
            if saved[key]!=metrics[original]:
                raise ValueError(f"{method}: summary changed native {original}")
    for filename in [item[2] for item in METHODS]+["ode_sensitivity_results.json","rwr_sensitivity_results.json","accuracy_metrics.json","method_comparison.json","failure_analysis.json"]:
        subprocess.run([sys.executable,str(SCRIPT/"validate_schema.py"),str(directory/filename)],check=True,stdout=subprocess.DEVNULL)
    result={"methods":len(reports),"failure_decisions":len(results),"encoded":len(encoded),"validated":True}
    save(directory/"validator_verification.json",result)
    print(json.dumps(result))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net",type=Path)
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run",action="store_true")
    modes.add_argument("--prepare",action="store_true")
    modes.add_argument("--verify",action="store_true")
    args=parser.parse_args()
    net=args.net.resolve()
    if args.run:
        run(net)
    elif args.prepare:
        prepare(net)
    else:
        verify(net)
