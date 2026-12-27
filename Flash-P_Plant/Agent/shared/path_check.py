"""
Two structural marks on a test whose phenotype changed: no path in the observed direction, and a
single-member knockout of a composite node that changed the phenotype.

    python Agent/shared/path_check.py <NET> [--iteration N]

**No path in the observed direction.** Every simple path (up to ``CUTOFF`` edges) from a node the
test perturbs to the PHENOTYPE node implies a direction: the path's sign times the direction of
the perturbation (a knockout lowers the node, overexpression or supply raises it). When every path
implies the opposite of the observed direction, no setting of K and n can fit the test: an edge
on the path has the wrong sign, a path in the observed direction is missing, or the test is
encoded or labelled wrongly. The mark names the shortest opposite path with its edge IDs.

**Available in the curated edges.** When ``curated_edges.json`` has a path in the observed
direction that the network does not use, the first mark adds the shortest one, with its edge
IDs: ``available: ABA -| Tiller_Number (E164)`` — at most ``EXTRA_EDGES`` edges longer than the
shortest opposite path, since a much longer route is a weak candidate for the missing wiring. Only usable edges count (not ``gap: true``, not
an ungrounded edge between two concrete nodes: ``linking_check.blocked``), and the path uses at
least one edge the network leaves out. A network node with members (``mb``) searches from its
members' curated names too. The edge is a candidate for the build, not a fix: whether it belongs
is the BUILDER's (or REFINEMENT's) call on its evidence, and with a path each way the stronger
one decides the prediction.

**Composite not redundant.** A knockout of some members of a composite node is encoded with the
paralog modifier (0.997, ``PIPELINE_REFERENCE.md`` → *Paralog and redundancy modifiers*), which
assumes the members are redundant. A test where that knockout changed the phenotype shows they are
not (``BUILDER_AGENT.md`` §9.2, criterion 1).

``builder_tests.py`` adds both marks to the shown tests at Step 2. Run as a script (Step 5,
``REFINEMENT_AGENT.md`` Step A2), it reads the model's network, equations and Step 3 tests (the
baseline, or ``refinement/iteration_N/``) and the ODE results, and prints one line per marked test:

    T036 | CKX9 | ODE MISFIT | no path in the observed direction (up): shortest opposite CKX9 -| Cytokinin -> Tiller_Number (E012, E031)

Always exits 0 (information for the diagnosis); 1 only when a model file is missing.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Dict, Iterable, List, Optional, Set, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

PARALOG_LOSS = 0.997                                   # PIPELINE_REFERENCE → Paralog and redundancy modifiers
CUTOFF = 10                                            # longest path searched, in edges
BUDGET = 200000                                        # path-search steps per test before giving up
EXTRA_EDGES = 2                                        # an available path: at most this much longer than the opposite one

Graph = Dict[str, List[Tuple[str, int, str]]]          # source -> [(target, sign, eid)]


def signed_graph(edges: Iterable[dict]) -> Graph:
    """From ``network.json`` edges (short ``s``/``t``/``x`` or long ``source``/``target``/``sign``)."""
    g: Graph = {}
    for e in edges:
        s, t = e.get("s", e.get("source")), e.get("t", e.get("target"))
        x = e.get("x", e.get("sign", 1))
        if s is None or t is None or s == t:
            continue
        g.setdefault(s, []).append((t, 1 if float(x) > 0 else -1, str(e.get("eid", ""))))
    return g


def perturbed_inputs(base: Tuple[Dict[str, float], Dict[str, float]],
                     pert: Tuple[Dict[str, float], Dict[str, float]]) -> Dict[str, int]:
    """The nodes a test changes against its baseline, each with the direction it moves them:
    ``base`` and ``pert`` are (gene modifiers, exogenous supply)."""
    (bm, be), (pm, pe) = base, pert
    out: Dict[str, int] = {}
    for k in set(bm) | set(pm):
        a, b = bm.get(k, 1.0), pm.get(k, 1.0)
        if a != b:
            out[k] = 1 if b > a else -1
    for k in set(be) | set(pe):
        a, b = be.get(k, 0.0), pe.get(k, 0.0)
        if a != b:
            out[k] = 1 if b > a else -1
    return out


def _reaches(g: Graph, target: str) -> Set[str]:
    rev: Dict[str, Set[str]] = {}
    for s, outs in g.items():
        for t, _, _ in outs:
            rev.setdefault(t, set()).add(s)
    seen, todo = {target}, [target]
    while todo:
        for s in rev.get(todo.pop(), ()):
            if s not in seen:
                seen.add(s)
                todo.append(s)
    return seen


def observed_direction_path(g: Graph, inputs: Dict[str, int], phenotype: str, observed: int
                            ) -> Tuple[str, Optional[List[Tuple[str, int, str]]]]:
    """("supported", None) when some path implies ``observed`` (+1 or -1); ("opposite only", the
    shortest opposite path as [(node, sign of the edge into it, eid)], starting with the input)
    when every path implies the opposite; ("no path", None) or ("not searched", None) otherwise
    (no input reaches the phenotype; the search budget ran out)."""
    ok = _reaches(g, phenotype)
    best: Optional[List[Tuple[str, int, str]]] = None
    steps = 0
    for start, direction in sorted(inputs.items()):
        if start not in ok:
            continue
        if start == phenotype:
            if direction == observed:
                return "supported", None
            best = best or [(start, 0, "")]
            continue
        stack = [(start, [(start, 0, "")], direction, {start})]
        while stack:
            node, path, sign, on_path = stack.pop()
            steps += 1
            if steps > BUDGET:
                return "not searched", None
            for t, x, eid in g.get(node, ()):
                if t not in ok or t in on_path:
                    continue
                s2, p2 = sign * x, path + [(t, x, eid)]
                if t == phenotype:
                    if s2 == observed:
                        return "supported", None
                    if best is None or len(p2) < len(best):
                        best = p2
                elif len(p2) <= CUTOFF:
                    stack.append((t, p2, s2, on_path | {t}))
    return ("opposite only", best) if best else ("no path", None)


def curated_graph(cur: dict) -> Graph:
    """The signed graph of the usable curated edges (``linking_check.usable_graph``'s rule)."""
    from linking_check import _types, blocked                      # noqa: E402
    types = _types(cur)
    return signed_graph(e for e in cur.get("edges", []) if not e.get("gap") and not blocked(e, types))


def shortest_observed_path(g: Graph, inputs: Dict[str, int], phenotype: str, observed: int,
                           avoid: Set[str] = frozenset(), max_edges: int = CUTOFF
                           ) -> Optional[List[Tuple[str, int, str]]]:
    """The shortest simple path (up to ``max_edges`` edges) from an input to ``phenotype`` that
    implies ``observed`` and uses at least one edge whose eid is not in ``avoid`` (the
    network's edges), as [(node, sign of the edge into it, eid)]; None when there is none."""
    ok = _reaches(g, phenotype)
    frontier = [(n, [(n, 0, "")], d) for n, d in sorted(inputs.items()) if n in ok and n != phenotype]
    steps = 0
    for _ in range(min(max_edges, CUTOFF)):
        nxt = []
        for node, path, sign in frontier:
            on_path = {p[0] for p in path}
            for t, x, eid in g.get(node, ()):
                steps += 1
                if steps > BUDGET:
                    return None
                if t not in ok or t in on_path:
                    continue
                p2, s2 = path + [(t, x, eid)], sign * x
                if t == phenotype:
                    if s2 == observed and any(e and e not in avoid for _, _, e in p2[1:]):
                        return p2
                    continue
                nxt.append((t, p2, s2))
        frontier = nxt
        if not frontier:
            break
    return None


def format_path(path: List[Tuple[str, int, str]]) -> str:
    text = path[0][0]
    for node, x, _ in path[1:]:
        text += f" {'->' if x > 0 else '-|'} {node}"
    eids = [eid for _, _, eid in path[1:] if eid]
    return text + (f" ({', '.join(eids)})" if eids else "")


def marks(g: Graph, composites: Set[str], phenotype: str, observed: int,
          base: Tuple[Dict[str, float], Dict[str, float]],
          pert: Tuple[Dict[str, float], Dict[str, float]],
          curated: Optional[Graph] = None, members: Optional[Dict[str, List[str]]] = None) -> List[str]:
    """The marks for one test whose phenotype changed (``observed`` +1 or -1). With
    ``curated`` (``curated_graph``), a ``no path`` mark also names the shortest curated path
    in the observed direction that the network does not use; ``members`` maps a composite
    node to its members' names."""
    out = []
    for node, v in sorted(pert[0].items()):
        if node in composites and v == PARALOG_LOSS and base[0].get(node, 1.0) != v:
            out.append(f"composite {node} not redundant: a knockout of some of its members changed the phenotype "
                       "(BUILDER_AGENT.md §9.2)")
    state, path = observed_direction_path(g, perturbed_inputs(base, pert), phenotype, observed)
    if state == "opposite only":
        text = (f"no path in the observed direction ({'up' if observed > 0 else 'dn'}): "
                f"shortest opposite {format_path(path)}")
        if curated is not None:
            inputs = {}
            for n, d in perturbed_inputs(base, pert).items():
                for m in [n] + list((members or {}).get(n, [])):
                    inputs[m] = d
            used = {eid for outs in g.values() for _, _, eid in outs if eid}
            # a much longer route than the opposite one rarely decides the prediction
            avail = shortest_observed_path(curated, inputs, phenotype, observed, used,
                                           max_edges=len(path) - 1 + EXTRA_EDGES)
            if avail:
                text += f"; available: {format_path(avail)}"
        out.append(text)
    return out


def validator_settings(p) -> Tuple[Tuple[dict, dict], Tuple[dict, dict]]:
    """(baseline, perturbed) of a ``validation_common.Perturbation``, as the validators simulate them."""
    cb = p.comparison_baseline
    if cb in ("WT", "wt"):
        base = ({}, {})
    elif cb == "condition" or (cb == "epistasis" and p.baseline_modifiers):
        base = (p.baseline_modifiers or {}, p.baseline_exogenous or {})
    else:
        base = (p.gene_modifiers, p.baseline_exogenous or {})
    return base, (p.gene_modifiers, p.exogenous_supply)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("--iteration", type=int, help="refinement/iteration_N/ instead of the baseline")
    args = ap.parse_args(argv)
    import best_model                                  # noqa: E402
    from validation_common import environment_nodes, load_equations, load_perturbations   # noqa: E402
    paths = best_model.baseline_paths(args.net) if args.iteration is None else \
        best_model.iteration_paths(args.net, args.iteration)
    for p in (paths.network, paths.equations, paths.tests):
        if not os.path.isfile(p):
            print(f"missing: {p}")
            return 1
    network = json.load(open(paths.network, encoding="utf-8"))
    g = signed_graph(network.get("edges", []))
    composites = {n["id"] for n in network.get("nodes", []) if n.get("mb", n.get("members"))}
    eqs = load_equations(str(paths.equations))
    # a supplied node outside the network acts through the nodes whose equations list it
    routes: Dict[str, List[Tuple[str, int, str]]] = {}
    for node, eq in eqs.equations.items():
        for x in eq.exogenous_positive:
            routes.setdefault(x, []).append((node, 1, ""))
        for x in eq.exogenous_negative:
            routes.setdefault(x, []).append((node, -1, ""))
    for x, outs in routes.items():
        if x not in g and x not in eqs.equations:
            g[x] = outs
    cur_path = os.path.join(args.net, "data", "curated_edges.json")
    curated = curated_graph(json.load(open(cur_path, encoding="utf-8"))) if os.path.isfile(cur_path) else None
    members = {n["id"]: list(n.get("mb", n.get("members")) or []) for n in network.get("nodes", [])
               if n.get("mb", n.get("members"))}
    perts = load_perturbations(str(paths.tests), environment_nodes(str(paths.equations)))
    res_path = os.path.join(paths.results_dir, "ode_validation_results.json")
    fit = {}
    if os.path.isfile(res_path):
        fit = {r["test_id"]: r.get("correct") for r in json.load(open(res_path, encoding="utf-8")).get("detailed_results", [])}
    obs_of = {"increased": 1, "decreased": -1}
    n = 0
    for p in perts:
        observed = obs_of.get(p.expected_direction)
        if not observed:
            continue
        base, pert = validator_settings(p)
        ms = marks(g, composites, p.phenotype_node or eqs.phenotype_node, observed, base, pert,
                   curated, members)
        if ms:
            n += 1
            state = "" if p.test_id not in fit else " | ODE fits" if fit[p.test_id] else " | ODE MISFIT"
            print(f"{p.test_id} | {p.gene}{state} | " + " | ".join(ms))
    print(f"\n{paths.label}: {n} tests whose phenotype changed carry a mark")
    return 0


if __name__ == "__main__":
    sys.exit(main())
