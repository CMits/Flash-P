"""The Studio's log-linear solver (flashp-sim.js runLogLinear) gives the same numbers as the reported
model in ode_validator.py (LogLinearSimulator, knockout clamp), on toy networks and on real runs."""
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Agent" / "shared"))

import best_model  # noqa: E402
import network_to_studio  # noqa: E402
from ode_validator import LogLinearSimulator, ODEConfig  # noqa: E402
from validation_common import load_equations  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
DRIVER = ROOT / "tests" / "js" / "sim_driver.js"
# run folders are untracked; FLASHP_NETWORKS points a worktree at the main checkout's networks/
NETWORKS = Path(os.environ.get("FLASHP_NETWORKS", ROOT / "networks"))


def run_js(tmp_path, job):
    p = tmp_path / f"job_{abs(hash(json.dumps(job, sort_keys=True))) % 10**8}.json"
    p.write_text(json.dumps(job))
    r = subprocess.run(["node", str(DRIVER), str(p)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def toy(tmp_path, edges, extra_nodes=()):
    """edges: [(s, t, +1|-1)]; returns (net, algEq, equations path)."""
    nodes = sorted({x for s, t, _ in edges for x in (s, t)} | set(extra_nodes))
    eqs = [{"n": n, "a": [s for s, t, x in edges if t == n and x > 0],
            "inh": [s for s, t, x in edges if t == n and x < 0], "f": ""} for n in nodes]
    path = tmp_path / "algebraic_equations.json"
    path.write_text(json.dumps({"metadata": {}, "equations": eqs}))
    net = {"nodes": [{"id": n, "ty": "PHENOTYPE" if n == "P" else "GENE"} for n in nodes],
           "edges": [{"s": s, "t": t, "x": x} for s, t, x in edges]}
    return net, {"equations": eqs}, path


def py(path, K, n, mods, exo):
    return LogLinearSimulator(load_equations(str(path)), ODEConfig(K=K, n=n)).simulate(mods, exo)[0]


def close(a, b, tol=1e-9):
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def run(mods=None, exo=None):
    return {"perturbation": {"geneModifiers": mods or {}, "exogenous": exo or {}},
            "baseline": {"geneModifiers": {}, "exogenous": {}}}


CHAIN = [("A", "B", 1), ("B", "P", 1), ("C", "P", -1)]


def test_chain_and_inhibitor_match_python(tmp_path):
    net, alg, path = toy(tmp_path, CHAIN)
    cases = [({"A": 0.0}, {}), ({"A": 2.0}, {}), ({"C": 0.0}, {}), ({}, {"B": 1.0})]
    out = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 2},
                            "runs": [run(m, e) for m, e in cases]})
    for (m, e), res in zip(cases, out):
        want = py(path, 1.0, 2, m, e)
        assert all(close(res["final"][k], v) for k, v in want.items()), (m, e, res["final"], want)


def test_knockout_clamp_blocks_routes_through_the_knocked_out_node(tmp_path):
    net, alg, path = toy(tmp_path, [("A", "B", 1), ("B", "P", 1)])
    out = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 2},
                            "runs": [run({"B": 0.0, "A": 2.0}), run({"B": 0.0})]})
    assert close(out[0]["final"]["P"], out[1]["final"]["P"])
    want = py(path, 1.0, 2, {"B": 0.0, "A": 2.0}, {})
    assert all(close(out[0]["final"][k], v) for k, v in want.items())


def _real_runs():
    names = ["Days_To_Heading_Osa__trim_20261103-1011", "Grain_Chalkiness_Osa__trim_20261103-1111",
             "Days_To_Flowering_Ath__trim_20261014-0743"]
    return [NETWORKS / n for n in names]


@pytest.mark.parametrize("run_dir", _real_runs(), ids=lambda p: p.name.split("__")[0])
def test_real_networks_match_python_on_every_test(tmp_path, run_dir):
    if not (run_dir / "network" / "network.json").exists():
        pytest.skip(f"{run_dir.name} not present")
    paths = best_model.baseline_paths(run_dir)
    inputs = network_to_studio._solver_inputs(paths)
    par = json.loads((run_dir / "validation" / "ode_validation_results.json").read_text())["parameters"]
    K, n = float(par["K"]), int(par["n"])
    tests = json.loads((run_dir / "data" / "reconciled_perturbation_dataset.json").read_text())["perturbations"]
    cases = [(t.get("m") or {}, t.get("exo") or {}) for t in tests]
    out = run_js(tmp_path, {"method": "loglinear", "net": inputs["net"], "algEq": inputs["algEq"],
                            "params": {"K": K, "n": n}, "runs": [run(m, e) for m, e in cases]})
    sim = LogLinearSimulator(load_equations(str(paths.equations)), ODEConfig(K=K, n=n))
    wt = sim.simulate({}, {})[0]
    worst = 0.0
    for (m, e), res in zip(cases, out):
        want = sim.simulate(m, e)[0]
        for k, v in want.items():
            worst = max(worst, abs(res["final"][k] - v) / max(1.0, abs(v)))
        pheno = inputs_phenotype(inputs)
        ratio = want[pheno] / wt[pheno]
        direction = "increased" if ratio > 1.01 else "decreased" if ratio < 0.99 else "unchanged"
        assert res["direction"] == direction, (m, e, res["direction"], direction)
    assert worst < 1e-8


def inputs_phenotype(inputs):
    for nd in inputs["net"]["nodes"]:
        if nd["ty"] == "PHENOTYPE":
            return nd["id"]
    return inputs["net"]["nodes"][-1]["id"]


def test_loop_with_gain_above_one_still_returns_the_exact_solve(tmp_path):
    net, alg, path = toy(tmp_path, [("A", "B", 1), ("B", "A", 1), ("B", "P", 1)])
    out = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 8},
                            "runs": [run({"A": 2.0})]})
    want = py(path, 1.0, 8, {"A": 2.0}, {})
    assert all(close(out[0]["final"][k], v, 1e-7) for k, v in want.items()), (out[0]["final"], want)
    assert out[0]["converged"] is False


def test_without_equations_uses_signed_edges(tmp_path):
    net, _, _ = toy(tmp_path, [("A", "P", 1), ("C", "P", -1)])
    out = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": None, "params": {"K": 1, "n": 2},
                            "runs": [run({"A": 2.0}), run({"C": 2.0})]})
    assert out[0]["direction"] == "increased" and out[1]["direction"] == "decreased"


def test_trace_starts_at_wild_type_and_ends_at_the_answer(tmp_path):
    net, alg, path = toy(tmp_path, CHAIN)
    (res,) = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 2},
                               "runs": [run({"A": 0.0})]})
    assert all(close(v, 1.0) for v in res["first"].values())
    want = py(path, 1.0, 2, {"A": 0.0}, {})
    assert all(close(res["final"][k], v) for k, v in want.items())
    assert res["steps"] > 2


# ---- environment gates (form B), against GatedSimulator ---------------------------------------
from gates import ResolvedGate, load_gates, resolve_levels  # noqa: E402
from ode_validator import GatedSimulator, covered_gates  # noqa: E402
from validation_common import AlgebraicNetwork, Equation, environment_nodes  # noqa: E402

ENV = {"E", "E2", "High_Temperature"}
CFG1 = ODEConfig(K=1.0, n=1)


def gnet(eqdict):
    """(JS net, JS algEq, Python AlgebraicNetwork) for {node: (activators, inhibitors)}."""
    eqs = [{"n": n, "a": a, "inh": h, "f": ""} for n, (a, h) in eqdict.items()]
    net = {"nodes": [{"id": n, "ty": "ENVIRONMENT" if n in ENV else ("PHENOTYPE" if n == "P" else "GENE")}
                     for n in eqdict], "edges": []}
    py_net = AlgebraicNetwork(metadata={}, equations={
        n: Equation(node=n, node_type="ENVIRONMENT" if n in ENV else "GENE", activators=a, inhibitors=h)
        for n, (a, h) in eqdict.items()}, phenotype_node="P")
    return net, {"equations": eqs}, py_net


def studio_gate(g):
    out = {"gid": g.gid, "e": g.env, "open": g.open_value, "closed": g.closed_value, "on": g.on, "source": "literature"}
    out.update({"n": g.node} if g.node is not None else {"s": g.source, "t": g.target})
    return out


def rgate(node=None, env="E", open_value=0.5, closed_value=1.0, source=None, target=None, gid="G001"):
    return ResolvedGate(gid=gid, env=env, on="x", node=node, source=source, target=target,
                        open_value=open_value, closed_value=closed_value)


PARALLEL = {"E": ([], []), "G": ([], []), "P": (["E", "G"], [])}
GCHAIN = {"E": ([], []), "K": ([], []), "G": (["E", "K"], []), "P": (["G"], [])}
BOTH = {"E": ([], []), "G": ([], []), "Q": (["G"], []), "P": (["G", "Q"], [])}
TWO = {"E": ([], []), "E2": ([], []), "G": ([], []), "P": (["G"], [])}
HEAT = {"High_Temperature": ([], []), "G": ([], []), "P": (["High_Temperature", "G"], [])}
H = math.sqrt(0.5)
GATE_CASES = [
    ("gene gate closed / open / partial", PARALLEL, [rgate(node="G")],
     [({"G": 0.0}, {}), ({"G": 0.0, "E": 0.5}, {}), ({"G": 0.0, "E": H}, {}), ({"E": 0.5}, {})]),
    ("upstream gene through a gate open at wild type", GCHAIN, [rgate(node="G", open_value=1.0, closed_value=0.5)],
     [({"K": 0.0, "E": 0.5}, {}), ({"E": 0.5}, {}), ({"K": 0.0}, {}), ({"G": 2.0, "E": 0.5}, {})]),
    ("edge-level gate", BOTH, [rgate(source="G", target="P")], [({"G": 0.0}, {}), ({"G": 0.0, "E": 0.5}, {})]),
    ("two gates on one edge", TWO, [rgate(node="G", env="E", gid="G001"), rgate(node="G", env="E2", gid="G002")],
     [({"G": 0.0, "E": H, "E2": H}, {}), ({"G": 0.0}, {})]),
    ("supply-encoded condition", HEAT, [rgate(node="G", env="High_Temperature", open_value=2.0, closed_value=1.0)],
     [({"G": 0.0}, {"High_Temperature": 1.0}), ({"G": 0.0}, {})]),
]


@pytest.mark.parametrize("name,eqdict,gates,cases", GATE_CASES, ids=[c[0] for c in GATE_CASES])
def test_gated_runs_match_python_gated_simulator(tmp_path, name, eqdict, gates, cases):
    net, alg, py_net = gnet(eqdict)
    out = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 1},
                            "gates": [studio_gate(g) for g in gates], "runs": [run(m, e) for m, e in cases]})
    sim = GatedSimulator(py_net, CFG1, gates, ENV)
    for (m, e), res in zip(cases, out):
        want = sim.simulate(m, e)[0]
        assert all(close(res["final"][k], v) for k, v in want.items()), (name, m, e, res["final"], want)


def test_stage1_network_with_its_gates_matches_python(tmp_path):
    base = os.environ.get("FLASHP_STAGE1_GATED")
    run_dir = Path(base) / "Days_To_Flowering_Ath__trim_20261014-0743" if base else None
    if not run_dir or not (run_dir / "network" / "network.json").exists():
        pytest.skip("set FLASHP_STAGE1_GATED to analysis/gates/stage1_variants/reject")
    paths = best_model.baseline_paths(run_dir)
    tests = json.loads(paths.tests.read_text())["perturbations"]
    resolved, _ = resolve_levels(load_gates(paths.network), tests, json.loads(paths.network.read_text()))
    eqs = load_equations(str(paths.equations))
    resolved, _ = covered_gates(eqs, resolved)
    assert resolved
    par = json.loads((run_dir / "validation" / "ode_validation_results.json").read_text())["parameters"]
    K, n = float(par["K"]), int(par["n"])
    inputs = network_to_studio._solver_inputs(paths)
    cases = [(t.get("m") or {}, t.get("exo") or {}) for t in tests]
    out = run_js(tmp_path, {"method": "loglinear", "net": inputs["net"], "algEq": inputs["algEq"],
                            "params": {"K": K, "n": n}, "gates": [studio_gate(g) for g in resolved],
                            "runs": [run(m, e) for m, e in cases]})
    sim = GatedSimulator(eqs, ODEConfig(K=K, n=n), resolved, environment_nodes(str(paths.equations)))
    worst = 0.0
    for (m, e), res in zip(cases, out):
        for k, v in sim.simulate(m, e)[0].items():
            worst = max(worst, abs(res["final"][k] - v) / max(1.0, abs(v)))
    assert worst < 1e-8


def test_environment_value_zero_is_floored(tmp_path):
    net, alg, _ = gnet(PARALLEL)
    assert run_js(tmp_path, {"call": "envValue", "args": ["E", {"E": 0}, {}]}) == pytest.approx(0.01)
    (res,) = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 1},
                               "gates": [studio_gate(rgate(node="G"))], "runs": [run({"E": 0.0, "G": 0.0})]})
    assert all(math.isfinite(v) for v in res["final"].values()) and math.isfinite(res["ratio"])
    assert all(math.isfinite(g["g"]) for g in res["gates"])


def test_plain_result_is_reported_beside_the_gated_one(tmp_path):
    net, alg, py_net = gnet(PARALLEL)
    (res,) = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 1},
                               "gates": [studio_gate(rgate(node="G"))], "runs": [run({"G": 0.0})]})
    plain = LogLinearSimulator(py_net, CFG1)
    ratio = plain.simulate({"G": 0.0}, {})[0]["P"] / plain.simulate({}, {})[0]["P"]
    assert res["direction"] == "unchanged" and res["plain"]["predictedDirection"] == "decreased"
    assert close(res["plain"]["ratio"], ratio) and res["gatesChanged"] is True
    assert res["gates"] == [{"gid": "G001", "g": 0, "edges": [["G", "P"]]}]


def test_ignore_gates_gives_the_plain_model(tmp_path):
    net, alg, py_net = gnet(PARALLEL)
    (res,) = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 1},
                               "gates": [studio_gate(rgate(node="G"))], "ignoreGates": True,
                               "runs": [run({"G": 0.0})]})
    want = LogLinearSimulator(py_net, CFG1).simulate({"G": 0.0}, {})[0]
    assert all(close(res["final"][k], v) for k, v in want.items())
    assert res["plain"] is None and res["gatesChanged"] is False


def test_diverging_iteration_replays_wild_type_then_the_exact_answer(tmp_path):
    net, alg, path = toy(tmp_path, [("A", "B", 1), ("B", "A", 1), ("B", "P", 1)])
    (res,) = run_js(tmp_path, {"method": "loglinear", "net": net, "algEq": alg, "params": {"K": 1, "n": 8},
                               "runs": [run({"A": 2.0})]})
    assert res["steps"] == 2 and res["converged"] is False
    assert all(close(v, 1.0) for v in res["first"].values())
