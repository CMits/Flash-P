"""Toy run folders for the network-merge tests.

``make_net`` writes the smallest run folder that ``best_model`` and ``light_io`` accept:
short-key network, equations and tests, a holdout list and an evidence file. Later merge
tests reuse it, so keep its signature stable.
"""
import json
from pathlib import Path


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")


def _equations(nodes: list, edges: list) -> list:
    """One equation per node; activators/inhibitors follow the edge signs."""
    rows = []
    for n in nodes:
        into = [e for e in edges if e["t"] == n["id"]]
        act = [e["s"] for e in into if e.get("x", 1) >= 0]
        inh = [e["s"] for e in into if e.get("x", 1) < 0]
        rows.append({"n": n["id"], "ty": n["ty"], "src": bool(n.get("src", False)),
                     "a": act, "inh": inh,
                     "f": f"{n['id']} = toy * gene_modifier + exogenous_supply"})
    return rows


def make_net(root: Path, run: str, phenotype: str, nodes: list, edges: list,
             tests: list, held: list = (), species: str = "Oryza sativa",
             judgements: dict = None, refined: bool = False) -> Path:
    """Write ``root/run`` and return it. With ``refined=True`` the best model is
    ``refinement/iteration_0`` and the baseline files name a different trait, so a test
    can tell which one was read."""
    judgements = judgements or {}
    run_dir = Path(root) / run
    nodes = [{"fn": n["id"], "src": False, **n} for n in nodes]
    edges = [{"d": "", "x": 1, **e} for e in edges]

    def network(trait: str) -> dict:
        return {"metadata": {"phenotype_node": trait, "species": species},
                "nodes": nodes, "edges": edges}

    def equations() -> dict:
        return {"metadata": {"species": species}, "equations": _equations(nodes, edges)}

    def tests_file(trait: str) -> dict:
        return {"metadata": {"phenotype_node": trait}, "perturbations": tests}

    # A refined run keeps a wrong-named trait in the baseline files.
    baseline_trait = f"Baseline_{phenotype}" if refined else phenotype
    _write(run_dir / "network" / "network.json", network(baseline_trait))
    _write(run_dir / "network" / "algebraic_equations.json", equations())
    _write(run_dir / "data" / "reconciled_perturbation_dataset.json", tests_file(baseline_trait))
    _write(run_dir / "data" / "holdout.json", {"fraction": 0.2, "held_out": list(held)})
    _write(run_dir / "data" / "evidence.json",
           {"edges": [{"eid": e["eid"], "judgement": judgements.get(e["eid"], "supported")}
                      for e in edges]})
    if refined:
        it = run_dir / "refinement" / "iteration_0"
        _write(it / "network_snapshot.json", network(phenotype))
        _write(it / "equations_snapshot.json", equations())
        _write(it / "reconciled_perturbation_dataset_snapshot.json", tests_file(phenotype))
        # best_iteration() only trusts an iteration that has a results file with metrics
        _write(it / "ode_validation_results.json", {"metrics": {"changed_fit": 90.0}})
        _write(run_dir / "refinement" / "refinement_report.json",
               {"metadata": {"best_iteration": 0}})
    return run_dir
