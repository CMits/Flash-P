#!/usr/bin/env python3
"""
Merge repair diagnostics: where the merge broke a trait's tests. They point the repair agent
at places to look; neither is itself a change.

    python3 Agent/shared/merge_diagnose.py <WORK> [--workers N]

<WORK> is a repair work folder (merge_repair.py prepare); any other folder is refused (exit 2).
Writes <WORK>/data/merge_diagnosis.json ({K, n, max_len, ablation, shortcuts}) and prints a
summary of at most 40 lines.

Added-input ablation: every new influence on a trait enters the trait's own network through
an input the merge added to one of that network's nodes (an input of the merged equation that
the trait's single-network equation, after renaming, does not have). For each such node, only
those inputs are removed and the work folder's tests re-scored at iteration 0's K and n
(log-linear, knockout clamp; iteration 0 as merge_repair.Reference scores it with validate's
sweep). Each row counts the merge-broken shown tests put right (a target already right at
iteration 0 is flagged and not counted) and the fixed-set tests newly wrong (an unscored
test counts as wrong), across all traits.

Redundant-shortcut finder (structure only): edges u -> v of the merged network with another
simple path u ~> v of 2 to max_len edges and the same overall sign (product of the signs),
except edges into a trait (PHENOTYPE) node. An entry is marked when, for each source network
of the edge (``from`` in data/curated_edges.json), its path, or a feedback loop of at most
max_len edges sharing an edge with the shortcut or its path, holds an edge that network did
not have: the redundancy is the merge's, not the source network's own. on_target_route lists
the merge-broken shown tests whose route (perturbed node ~> trait) the edge lies on. Only
marked entries on a target's route may be removed as redundant shortcuts
(merge_repair.check_fixes).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Dict, FrozenSet, List, Optional, Set, Tuple
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import light_io
import merge_repair as mr
from merge_score import _reach
from ode_validator import validate_network_silent
from schemas import NodeType

DIAGNOSIS = Path("data") / "merge_diagnosis.json"
MAX_LEN = 5
PHENOTYPE = NodeType.PHENOTYPE.value

Edge = Tuple[str, str]


# ---------------------------------------------------------------------------
# added-input ablation
# ---------------------------------------------------------------------------

def _single_inputs(source: dict, rename: Dict[str, str]) -> Dict[str, Set[str]]:
    """{node: inputs} of a source network's reported model, in merged names."""
    run_dir = Path(source.get("dir") or "")
    if not source.get("dir") or not run_dir.is_dir():
        raise mr.RepairError(f"source run {source.get('run')} not found at {run_dir}")
    eqs = light_io.load(str(best_model.best_model(run_dir).equations))["equations"]
    name = lambda x: rename.get(x, x)
    return {name(e["node"]): {name(x) for x in e["activators"] + e["inhibitors"]} for e in eqs}


def added_inputs(work: Path) -> List[Tuple[str, str, List[str]]]:
    """(trait, node, inputs the merge added) for every node of each trait's own network."""
    log = mr._read(work / "data" / "merge_log.json")
    rename = mr._read(work / "data" / "name_map.json")["rename"]
    merged = {e["n"]: set(e["a"]) | set(e["inh"])
              for e in mr._read(work / "network" / "algebraic_equations.json")["equations"]}
    out = []
    for source in log["source_networks"]:
        trait = rename.get(source["abbr"], {}).get(source["phenotype"], source["phenotype"])
        for node, inputs in sorted(_single_inputs(source, rename.get(source["abbr"], {})).items()):
            if node not in merged:
                raise mr.RepairError(f"node {node} of {source['run']} has no merged equation")
            extra = merged[node] - inputs
            if extra:
                out.append((trait, node, sorted(extra)))
    return out


def _score_without(task) -> Dict[str, dict]:
    """Result rows of the work folder's tests with ``drop`` removed from ``node``'s inputs."""
    work, K, n, node, drop = task
    eqs = mr._read(work / "network" / "algebraic_equations.json")
    for e in eqs["equations"]:
        if e["n"] == node:
            e["a"] = [x for x in e["a"] if x not in drop]
            e["inh"] = [x for x in e["inh"] if x not in drop]
    with tempfile.TemporaryDirectory(prefix="merge_ablation_") as tmp:
        # light_io reads the file kind from the name
        path = Path(tmp) / "algebraic_equations.json"
        path.write_text(json.dumps(eqs), encoding="utf-8")
        paths = replace(best_model.iteration_paths(work, 0), equations=path)
        report = validate_network_silent(str(work), K=K, n=n, paths=paths, variant=mr.VARIANT)
    if "error" in report:
        raise mr.RepairError(f"ablating {node}: {report['error']}")
    return mr.rows_by_id(report)


def ablate_added_inputs(work: Path, workers: int = 1) -> List[dict]:
    work = mr.require_work_folder(work)
    ref = mr.Reference.load(work)
    K, n = ref.K, ref.n
    found = added_inputs(work)
    tasks = [(work, K, n, node, set(drop)) for _, node, drop in found]
    if workers > 1 and len(tasks) > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            scored = list(pool.map(_score_without, tasks))
    else:
        scored = [_score_without(t) for t in tasks]
    rows = []
    for (trait, node, drop), new_rows in zip(found, scored):
        cmp = ref.compare(ref.rows0, new_rows)
        rows.append({"trait": trait, "node": node, "added_inputs": drop,
                     "targets_put_right": len(cmp["put_right"]),
                     "shown_newly_wrong": len(cmp["newly_wrong"]),
                     "put_right_ids": cmp["put_right"], "newly_wrong_ids": cmp["newly_wrong"]})
    rows.sort(key=lambda r: (r["shown_newly_wrong"] - r["targets_put_right"],
                             -r["targets_put_right"], r["trait"], r["node"]))
    return rows


# ---------------------------------------------------------------------------
# redundant-shortcut finder
# ---------------------------------------------------------------------------

def _distances_to(target: str, backward: Dict[str, Set[str]], limit: int) -> Dict[str, int]:
    """Fewest edges from each node to ``target`` (up to ``limit``)."""
    dist, frontier = {target: 0}, [target]
    for d in range(1, limit + 1):
        nxt = []
        for node in frontier:
            for prev in backward.get(node, ()):
                if prev not in dist:
                    dist[prev] = d
                    nxt.append(prev)
        frontier = nxt
    return dist


def _simple_paths(u: str, v: str, forward, backward, min_len: int, max_len: int):
    """Simple paths u ~> v of min_len..max_len edges, as node lists; the search only enters
    nodes that can still reach v in the edges left."""
    dist = _distances_to(v, backward, max_len)
    path = [u]

    def walk(node: str):
        for nxt in sorted(forward.get(node, ())):
            left = max_len - len(path)              # edges still allowed after this one
            if nxt == v:
                if len(path) >= min_len:
                    yield path + [v]
                continue
            if nxt in path or dist.get(nxt, max_len + 1) > left:
                continue
            path.append(nxt)
            yield from walk(nxt)
            path.pop()

    if u != v and dist.get(u, max_len + 1) <= max_len:
        yield from walk(u)


def _edges_of(path: List[str]) -> List[Edge]:
    return list(zip(path, path[1:]))


def _loops(forward, backward, max_len: int) -> List[FrozenSet[Edge]]:
    """Every simple directed cycle of at most max_len edges, as its edge set (each found once,
    from its smallest node)."""
    out = []
    for start in sorted(forward):
        sub = {s: {t for t in ts if t >= start} for s, ts in forward.items() if s >= start}
        sub_back: Dict[str, Set[str]] = {}
        for s, ts in sub.items():
            for t in ts:
                sub_back.setdefault(t, set()).add(s)
        for nxt in sorted(sub.get(start, ())):
            if nxt == start:
                out.append(frozenset({(start, start)}))
                continue
            for p in _simple_paths(nxt, start, sub, sub_back, 1, max_len - 1):
                out.append(frozenset(_edges_of([start] + p)))
    return out


def _graph(folder: Path):
    net = mr._read(folder / "network" / "network.json")
    curated = mr._read(folder / "data" / "curated_edges.json")
    nets_of: Dict[Edge, Set[str]] = {}
    for e in curated["edges"]:
        nets_of.setdefault((e["s"], e["t"]), set()).update(f["net"] for f in e.get("from", []))
    sign: Dict[Edge, int] = {}
    forward: Dict[str, Set[str]] = {}
    backward: Dict[str, Set[str]] = {}
    for e in net["edges"]:
        key = (e["s"], e["t"])
        if key not in nets_of:
            raise mr.RepairError(f"edge {key[0]} -> {key[1]} of network.json has no record in "
                                 f"curated_edges.json, so its source network is unknown")
        sign[key] = 1 if e.get("x", 1) >= 0 else -1
        forward.setdefault(key[0], set()).add(key[1])
        backward.setdefault(key[1], set()).add(key[0])
    traits = {n["id"] for n in net["nodes"] if n.get("ty") == PHENOTYPE}
    return sign, forward, backward, nets_of, traits


def _target_routes(folder: Path, targets: List[dict], forward,
                   backward) -> Dict[str, Tuple[Set[str], Set[str]]]:
    """{target test: (nodes downstream of its perturbed nodes, nodes upstream of its trait)}."""
    tests = {t["id"]: t for t in
             mr._read(folder / "data" / "reconciled_perturbation_dataset.json")["perturbations"]}
    out = {}
    for target in targets:
        t = tests.get(target["test_id"])
        if t is None:
            raise mr.RepairError(f"target {target['test_id']} is not in {folder}'s tests")
        perturbed = set(t.get("ng", [])) | set(t.get("exo", {}))
        out[target["test_id"]] = (_reach(perturbed, forward),
                                  _reach({t["phenotype_node"]}, backward))
    return out


def find_shortcuts(work: Path, max_len: int = MAX_LEN, trusted: Optional[Path] = None
                   ) -> List[dict]:
    """Same-sign shortcuts of the merged network, each marked or not and with the targets on
    its route. With ``trusted`` (the merged folder; apply passes it, Ruling AF) the network,
    the curated edges' ``from`` and the targets are read from there, the targets re-derived
    from its merge_scores.csv as prepare derived them, never from the agent-writable work
    folder."""
    work = mr.require_work_folder(work)
    if trusted is None:
        folder = work
        targets = mr._read(work / "data" / "repair_targets.json")["targets"]
    else:
        folder = Path(trusted)
        targets = mr._plan(mr._score_rows(folder))["targets"]
    sign, forward, backward, nets_of, traits = _graph(folder)
    loops_by_edge: Dict[Edge, List[FrozenSet[Edge]]] = {}
    for c in _loops(forward, backward, max_len):
        for e in c:
            loops_by_edge.setdefault(e, []).append(c)
    routes = _target_routes(folder, targets, forward, backward)

    def new_to(edges, net: str) -> bool:
        return any(net not in nets_of[e] for e in edges)

    out = []
    for (u, v), x in sorted(sign.items()):
        if v in traits:
            continue                     # a direct edge into a trait is never a shortcut
        own = nets_of[(u, v)]
        best = None
        for path in _simple_paths(u, v, forward, backward, 2, max_len):
            edges = _edges_of(path)
            prod = 1
            for e in edges:
                prod *= sign[e]
            if prod != x:
                continue
            on_route = set(edges) | {(u, v)}
            touching = {c for e in on_route for c in loops_by_edge.get(e, ())}
            marked = bool(own) and all(new_to(edges, net) or any(new_to(c, net) for c in touching)
                                       for net in own)
            rank = (not marked, len(path), path)
            if best is None or rank < best[0]:
                best = (rank, path, marked)
        if best is None:
            continue
        out.append({"s": u, "t": v, "x": x, "path": best[1], "marked": best[2],
                    "on_target_route": sorted(tid for tid, (down, up) in routes.items()
                                              if u in down and v in up)})
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def diagnose(work: Path, workers: int = 1) -> dict:
    work = mr.require_work_folder(work)
    ref = mr.Reference.load(work)
    data = {"K": ref.K, "n": ref.n, "max_len": MAX_LEN,
            "targets_right_at_iteration_0": ref.already_right,
            "ablation": ablate_added_inputs(work, workers=workers),
            "shortcuts": find_shortcuts(work)}
    mr._write(work / DIAGNOSIS, data)
    return data


def _ids(ids: List[str], limit: int = 6) -> str:
    more = f" and {len(ids) - limit} more" if len(ids) > limit else ""
    return ", ".join(ids[:limit]) + more


def summary(data: dict) -> List[str]:
    ablation, shortcuts = data["ablation"], data["shortcuts"]
    eligible = [s for s in shortcuts if s["marked"] and s["on_target_route"]]
    lines = [f"Added-input ablation at K={data['K']}, n={data['n']}: {len(ablation)} nodes "
             f"gained inputs in the merge (best first; put right = merge-broken shown tests "
             f"right again, newly wrong = fixed-set tests turned wrong)"]
    if data["targets_right_at_iteration_0"]:
        lines.append(f"  targets already right at iteration 0 (not counted as put right): "
                     f"{_ids(data['targets_right_at_iteration_0'])}")
    for r in ablation[:14]:
        lines.append(f"  {r['trait']}: {r['node']} without {', '.join(r['added_inputs'])[:60]}: "
                     f"put right {r['targets_put_right']}, newly wrong {r['shown_newly_wrong']}")
    lines.append(f"Same-sign shortcuts: {len(shortcuts)}; marked and on a target's route "
                 f"(removable as redundant_shortcut): {len(eligible)}")
    for s in eligible[:15]:
        sym = "->" if s["x"] > 0 else "-|"
        lines.append(f"  {s['s']} {sym} {s['t']} beside {' > '.join(s['path'])}; "
                     f"targets {_ids(s['on_target_route'])}")
    lines.append("Full lists: data/merge_diagnosis.json")
    return lines[:40]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Merge repair diagnostics on a work folder.")
    ap.add_argument("work")
    ap.add_argument("--workers", type=int, default=mr.DEFAULT_WORKERS,
                    help="parallel ablation runs (default: up to 8)")
    args = ap.parse_args(argv)
    try:
        data = diagnose(Path(args.work), workers=args.workers)
    except mr.NotWorkFolder as exc:
        print(f"merge diagnosis refused: {exc}", file=sys.stderr)
        return 2
    except mr.RepairError as exc:
        print(f"merge diagnosis failed: {exc}", file=sys.stderr)
        return 1
    print("\n".join(summary(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
