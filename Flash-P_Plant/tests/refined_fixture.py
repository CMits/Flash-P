"""Synthetic refinement fixture (Plan 3, contract §3.8), built at test time.

A tmp_path copy of the committed ``Bud_Outgrowth_In_Pea`` fixture gets a new-layout
``refinement/`` folder whose best iteration (``iteration_1``) contains exactly one of each
thing Plan 3 teaches the scripts to handle:

* **one relabel** — T023 (psbrc1 + GR24, recorded ``nc``) becomes ``dn`` with ``ed0: nc`` and a
  ``test_relabel`` fix carrying ``test_id``, ``doi`` and ``quote``;
* **one exclusion** — T067 (decapitation + auxin, scored against intact wild type) is removed
  from the iteration's tests by a ``test_exclusion`` fix with a reason;
* **one duplicate encoding** — T900 is T053 entered a second time (same ``m``, ``exo``, ``cb``,
  ``bm``, ``ed``), so the encoding checklist flags it ``duplicate_of:T053`` and the validators
  skip it;
* **one composite node** — ``TIR1_ARF`` (``mb: [PsTIR1, PsARF]``, both in
  ``curated_edges.json`` but not network nodes) gates auxin's two transcriptional effects:
  ``Auxin → RMS1`` and ``Auxin ⊣ PSIPT1`` become ``Auxin → TIR1_ARF → RMS1`` and
  ``TIR1_ARF ⊣ PSIPT1``. None of the three new edges has its own evidence row; check 6 grounds
  each one through a member's curated edge (E030 Auxin→PsTIR1, E032 PsARF→RMS1,
  E042 PsARF⊣PsIPT1).

The relabel and the exclusion exercise mechanics, not biology: the T023 quote is the Step 1.6
sentence from the cited paper, and it states that psbrc1 does NOT respond to strigolactone — so it
supports the original ``nc``. Check 8 is a presence gate (addendum P3) and passes it anyway; that
is the case the Plan 4 content gate is for.

The committed fixtures are never modified: everything happens in the copy.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

TESTS_DIR = Path(__file__).resolve().parent
FIXTURES = TESTS_DIR / "fixtures"
SHARED = TESTS_DIR.parent / "Agent" / "shared"

FIXTURE = "Bud_Outgrowth_In_Pea"
ITERATION = 1
RELABEL_ID, RELABEL_FROM, RELABEL_TO = "T023", "nc", "dn"
EXCLUDE_ID = "T067"
DUPLICATE_SOURCE_ID, DUPLICATE_ID = "T053", "T900"
COMPOSITE_ID = "TIR1_ARF"
COMPOSITE_MEMBERS = ["PsTIR1", "PsARF"]
# (source, target, sign, DOI of the member edge that grounds it in curated_edges.json)
COMPOSITE_EDGES = [
    ("Auxin", COMPOSITE_ID, 1, "10.1371/journal.pgen.1007089"),      # E030 Auxin -> PsTIR1
    (COMPOSITE_ID, "RMS1", 1, "10.1371/journal.pgen.1007089"),       # E032 PsARF -> RMS1
    (COMPOSITE_ID, "PSIPT1", -1, "10.1111/j.1365-313X.2006.02656.x"),  # E042 PsARF -| PsIPT1
]
# The direct edges the composite replaces (ligand gating: auxin acts through its receptor).
REPLACED_EDGES = [("Auxin", "RMS1", 1), ("Auxin", "PSIPT1", -1)]
FIX_DATE = "2026-09-29"
VALIDATORS = ("flashp_validator.py", "ode_validator.py", "rwr_validator.py")


def _read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run(script: str, *args: str, cwd: Path) -> subprocess.CompletedProcess:
    p = subprocess.run([sys.executable, str(SHARED / script), *args], cwd=str(cwd),
                       capture_output=True, text=True, timeout=900)
    if p.returncode != 0:
        raise RuntimeError(f"{script} {' '.join(args)} exit {p.returncode}\n"
                           f"STDOUT:\n{p.stdout[-2000:]}\nSTDERR:\n{p.stderr[-2000:]}")
    return p


def _ground_all_edge_records(net: Path) -> None:
    """Mark every ungrounded edge record co-mentioned.

    The committed pea network fails check 6 on ten ungrounded concrete edges (a Step 1.6
    finding that has nothing to do with refinement). Without this the refined network could
    never reach exit 0, and the test could not tell "check 8 blocks" from "check 6 blocks".
    Done BEFORE refinement starts, like any Step 1.6 re-run.
    """
    ev_path = net / "data" / "evidence.json"
    ev = _read(ev_path)
    for rec in ev.get("edges", []):
        if str(rec.get("verification", "")).lower() in ("quarantine", "ungrounded"):
            rec["verification"] = "verified"
            rec["verification_reason"] = "synthetic fixture: marked co-mentioned (Plan 3 Task 10)"
    _write(ev_path, ev)


def _edit_network(it: Path) -> None:
    import best_model
    path = it / best_model.NETWORK_SNAPSHOT
    net = _read(path)
    net["nodes"].append({
        "id": COMPOSITE_ID, "ty": "PC",
        "fn": "Auxin receptor-response module (TIR1/AFB receptor and ARF transcription factor)",
        "src": False, "mb": list(COMPOSITE_MEMBERS),
    })
    replaced = {(s.upper(), t.upper(), x) for s, t, x in REPLACED_EDGES}
    before = len(net["edges"])
    net["edges"] = [e for e in net["edges"]
                    if (e["s"].upper(), e["t"].upper(), int(e["x"])) not in replaced]
    assert before - len(net["edges"]) == len(REPLACED_EDGES), "fixture drift: replaced edges not found"
    for i, (s, t, x, doi) in enumerate(COMPOSITE_EDGES, start=1):
        net["edges"].append({"eid": f"R{i:03d}", "s": s, "t": t, "x": x, "d": doi})
    md = net["metadata"]
    md["total_nodes"] = len(net["nodes"])
    md["total_edges"] = len(net["edges"])
    _write(path, net)


def _edit_equations(it: Path) -> None:
    """Same rewiring in the algebraic equations (the file all three validators read)."""
    import best_model
    path = it / best_model.EQUATIONS_SNAPSHOT
    eqs = _read(path)
    by_node = {q["n"]: q for q in eqs["equations"]}
    rms1, ipt1 = by_node["RMS1"], by_node["PSIPT1"]
    assert "Auxin" in rms1["a"] and "Auxin" in ipt1["inh"], "fixture drift: auxin inputs moved"
    rms1["a"] = [COMPOSITE_ID if a == "Auxin" else a for a in rms1["a"]]
    rms1["f"] = rms1["f"].replace("max(Auxin, 0.01)", f"max({COMPOSITE_ID}, 0.01)")
    ipt1["inh"] = [COMPOSITE_ID if a == "Auxin" else a for a in ipt1["inh"]]
    ipt1["f"] = ipt1["f"].replace("max(Auxin, 0.1)", f"max({COMPOSITE_ID}, 0.1)")
    at = eqs["equations"].index(rms1)
    eqs["equations"].insert(at, {
        "n": COMPOSITE_ID, "ty": "PC", "src": False, "a": ["Auxin"], "inh": [],
        "f": f"{COMPOSITE_ID} = max(Auxin, 0.01)^(1/1) * gene_modifier + exogenous_supply",
    })
    eqs["metadata"]["total_equations"] = len(eqs["equations"])
    _write(path, eqs)


def _edit_tests(it: Path) -> None:
    import best_model
    path = it / best_model.TESTS_SNAPSHOT
    data = _read(path)
    tests: List[Dict[str, Any]] = data["perturbations"]
    by_id = {t["id"]: t for t in tests}
    relabel = by_id[RELABEL_ID]
    assert relabel["ed"] == RELABEL_FROM, "fixture drift: relabel test changed"
    relabel["ed0"] = relabel["ed"]
    relabel["ed"] = RELABEL_TO
    data["perturbations"] = [t for t in tests if t["id"] != EXCLUDE_ID]
    dup = copy.deepcopy(by_id[DUPLICATE_SOURCE_ID])
    dup["id"] = DUPLICATE_ID
    data["perturbations"].append(dup)
    _write(path, data)


def _fixes(net: Path) -> List[Dict[str, Any]]:
    ev = _read(net / "data" / "evidence.json")
    row = next(r for r in ev["perturbations"] if r["id"] == RELABEL_ID)
    quote = row["evidence"]
    assert quote and row["doi"], "fixture drift: relabel test lost its Step 1.6 sentence"
    removals = [{"iteration": ITERATION, "action": "edge_removal",
                 "description": f"Removed {s} -> {t} ({x:+d}); replaced by the gated path through {COMPOSITE_ID}.",
                 "reason": "Ligand gating: auxin's transcriptional effects act through its receptor.",
                 "source": s, "target": t, "sign": x} for s, t, x in REPLACED_EDGES]
    additions = [{"iteration": ITERATION, "action": "edge_addition",
                  "description": f"Added {s} -> {t} ({x:+d}) through composite {COMPOSITE_ID}.",
                  "reason": f"Grounded through a member edge of {COMPOSITE_ID} in curated_edges.json.",
                  "source": s, "target": t, "sign": x, "doi": doi}
                 for s, t, x, doi in COMPOSITE_EDGES]
    relabel = {"iteration": ITERATION, "action": "test_relabel", "test_id": RELABEL_ID,
               "doi": row["doi"], "quote": quote,
               "description": f"{RELABEL_ID} expected direction {RELABEL_FROM} -> {RELABEL_TO}.",
               "reason": "Synthetic relabel (Plan 3 Task 10 fixture): exercises the check 8 gate."}
    exclusion = {"iteration": ITERATION, "action": "test_exclusion", "test_id": EXCLUDE_ID,
                 "description": f"{EXCLUDE_ID} removed from iteration_{ITERATION} tests.",
                 "reason": ("Decapitation + auxin is scored against intact wild type, but the paper "
                            "compares with decapitated plants and reports the effect only with boron.")}
    return removals + additions + [relabel, exclusion]


def _refinement_report(net: Path, fixes: List[Dict[str, Any]]) -> Dict[str, Any]:
    import best_model
    history = []
    for n in (0, ITERATION):
        res = best_model.results_in(best_model.iteration_paths(net, n).results_dir)
        fits = {m: best_model.fit_of(res.get(m)) or 0.0 for m in best_model.METHODS}
        history.append({"iteration": n,
                        "description": "baseline copy" if n == 0 else "synthetic Plan 3 fixture",
                        "algebraic_accuracy": fits["Algebraic"], "ode_accuracy": fits["ODE"],
                        "rwr_accuracy": fits["RWR"],
                        "fixes_applied": 0 if n == 0 else len(fixes),
                        "edges_added": 0 if n == 0 else len(COMPOSITE_EDGES),
                        "edges_removed": 0 if n == 0 else len(REPLACED_EDGES)})
    netmeta = _read(net / "network" / "network.json")["metadata"]
    snap = _read(best_model.iteration_paths(net, ITERATION).network)
    last = history[-1]
    return {
        "metadata": {k: netmeta.get(k, "") for k in
                     ("flash_p_version", "build_variant", "phenotype", "species")}
                    | {"created": FIX_DATE, "iterations_run": ITERATION, "best_iteration": ITERATION},
        "iteration_history": history,
        "fixes_applied": fixes,
        "best_model": {"location": f"refinement/iteration_{ITERATION}",
                       "algebraic_accuracy": last["algebraic_accuracy"],
                       "ode_accuracy": last["ode_accuracy"], "rwr_accuracy": last["rwr_accuracy"],
                       "total_nodes": len(snap["nodes"]), "total_edges": len(snap["edges"])},
    }


def build_refined_pea(dst_root: Path) -> Path:
    """Build the fixture under ``dst_root`` and return its network folder."""
    import best_model
    import snapshot_iteration

    net = Path(dst_root) / FIXTURE
    shutil.copytree(FIXTURES / FIXTURE, net)
    # The committed pea run has an original-pipeline refinement folder (iteration_1 only, with
    # *_AFTER.json and refined_network.json). Drop it so the new layout starts at iteration_0.
    shutil.rmtree(net / "refinement")
    _ground_all_edge_records(net)

    snapshot_iteration.init_iteration0(net)
    it = snapshot_iteration.next_iteration(net)
    assert it.name == f"iteration_{ITERATION}", it

    _edit_network(it)
    _edit_equations(it)
    _edit_tests(it)
    fixes = _fixes(net)
    _write(it / "fixes_applied.json", {"iteration": ITERATION, "date": FIX_DATE, "fixes": fixes})

    # REFINEMENT order: flag the changed encodings, then validate the iteration.
    _run("encoding_checklist.py", str(net), "--iteration", str(ITERATION), cwd=net.parent)
    for script in VALIDATORS:
        _run(script, str(net), "--iteration", str(ITERATION), cwd=net.parent)

    _write(net / "refinement" / "refinement_report.json", _refinement_report(net, fixes))
    assert best_model.best_iteration(net) == ITERATION
    return net
