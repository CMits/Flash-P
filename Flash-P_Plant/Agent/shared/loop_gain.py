#!/usr/bin/env python3
"""Feedback loops that the log-linear ODE cannot solve.

The log-linear model solves (I - A) ln x = u, where A[i][j] is the share node j passes to node i
(a for an activator, -b for an inhibitor; ode_validator.LogLinearSimulator). Its answer is the
continuation of the loop-free answer only while det(I - tA) stays positive for t from 0 to 1. If it
reaches 0 on the way, A has a real eigenvalue of 1 or more: at exactly 1 the system is singular
(predictions through the loop are numerical noise); above 1 the solution is the unstable fixed
point, and every effect that passes through the loop has its sign reversed.

Only a positive loop (an even number of inhibitions; mutual inhibition is one) can do this:
det(I - tA) is a sum over sets of disjoint loops of the product of -t^L w(loop), and every term is
positive when every loop is negative (w < 0). Negative loops with a large gain only make the
dynamics oscillate; the steady state the solver reports keeps its sign. At K = 1, n = 2
(a = b = 1) every loop has gain exactly 1, so any positive loop makes the default singular.

Pure Python: no numpy in the pipeline scripts.

usage: python Agent/shared/loop_gain.py <NET> [--K 1.0 --n 2]    (prints the loops and the check)
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

GRID = 400            # steps of t in (0, 1]; det(I - tA) is checked at each
SINGULAR_TOL = 1e-9   # det at or below this counts as zero
MAX_LOOPS = 2000      # cap on simple loops listed (Johnson's enumeration can explode)


def slopes(K: float, n: float) -> Tuple[float, float]:
    """(a, b): the share an activator and an inhibitor pass in the log-linear model."""
    Kn = K ** n
    return n * Kn / (Kn + 1), n / (Kn + 1)


def signed_edges(equations: Dict[str, object]) -> List[Tuple[str, str, int]]:
    """(source, target, +1 / -1) for every regulator that has an equation of its own (a regulator
    without one is not part of the solve). ``equations`` maps node -> object with ``activators``
    and ``inhibitors`` (validation_common.load_equations)."""
    edges = []
    for node, eq in equations.items():
        for a in eq.activators:
            if a in equations:
                edges.append((a, node, +1))
        for h in eq.inhibitors:
            if h in equations:
                edges.append((h, node, -1))
    return edges


def strongly_connected(nodes: Sequence[str], edges: Iterable[Tuple[str, str, int]]) -> List[List[str]]:
    """Components that contain a loop (two or more nodes, or one node with a self-edge)."""
    succ: Dict[str, List[str]] = {v: [] for v in nodes}
    selfloop = set()
    for s, t, _ in edges:
        succ.setdefault(s, []).append(t)
        succ.setdefault(t, [])
        if s == t:
            selfloop.add(s)
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]

    def visit(root):                      # iterative Tarjan
        work = [(root, iter(succ[root]))]
        index[root] = low[root] = counter[0]; counter[0] += 1
        stack.append(root); on.add(root)
        while work:
            v, it = work[-1]
            for w in it:
                if w not in index:
                    index[w] = low[w] = counter[0]; counter[0] += 1
                    stack.append(w); on.add(w)
                    work.append((w, iter(succ[w])))
                    break
                if w in on:
                    low[v] = min(low[v], index[w])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[v])
                if low[v] == index[v]:
                    comp = []
                    while True:
                        w = stack.pop(); on.discard(w); comp.append(w)
                        if w == v:
                            break
                    if len(comp) > 1 or comp[0] in selfloop:
                        out.append(sorted(comp))

    for v in list(succ):
        if v not in index:
            visit(v)
    return out


def simple_loops(edges: Sequence[Tuple[str, str, int]], limit: int = MAX_LOOPS) -> List[dict]:
    """Simple loops (Johnson-style search from each start node, smallest start first), each as
    {nodes, activations, inhibitions, positive}. Stops after ``limit`` loops."""
    nodes = sorted({v for e in edges for v in e[:2]})
    comp_of = {v: i for i, comp in enumerate(strongly_connected(nodes, edges)) for v in comp}
    sign = {}
    succ: Dict[str, List[str]] = {}
    for s, t, x in edges:                 # a loop never leaves its component
        if s in comp_of and comp_of.get(t) == comp_of[s]:
            sign[(s, t)] = sign.get((s, t), 0) or x
            succ.setdefault(s, []).append(t)
    order = sorted(succ)
    rank = {v: i for i, v in enumerate(order)}
    loops: List[dict] = []
    for start in order:
        path, on_path = [start], {start}
        stack = [iter(sorted(w for w in succ.get(start, []) if rank[w] >= rank[start]))]
        while stack and len(loops) < limit:
            for w in stack[-1]:
                if w == start:
                    cyc = path[:]
                    xs = [sign[(cyc[i], cyc[(i + 1) % len(cyc)])] for i in range(len(cyc))]
                    inh = xs.count(-1)
                    loops.append({"nodes": cyc, "activations": len(xs) - inh,
                                  "inhibitions": inh, "positive": inh % 2 == 0})
                elif w not in on_path:
                    path.append(w); on_path.add(w)
                    stack.append(iter(sorted(u for u in succ.get(w, []) if rank[u] >= rank[start])))
                    break
            else:
                stack.pop()
                on_path.discard(path.pop())
        if len(loops) >= limit:
            break
    return loops


def _det(M: List[List[float]]) -> float:
    M = [row[:] for row in M]
    size, det = len(M), 1.0
    for k in range(size):
        p = max(range(k, size), key=lambda r: abs(M[r][k]))
        if abs(M[p][k]) < 1e-300:
            return 0.0
        if p != k:
            M[k], M[p] = M[p], M[k]
            det = -det
        det *= M[k][k]
        for r in range(k + 1, size):
            f = M[r][k] / M[k][k]
            if f:
                for c in range(k, size):
                    M[r][c] -= f * M[k][c]
    return det


def check(equations: Dict[str, object], K: float, n: float,
          edge_scale: Optional[Dict[Tuple[str, str], float]] = None, combine: str = "and") -> dict:
    """Whether the log-linear model at (K, n) has a real eigenvalue of 1 or more.

    Returns {invalid, largest_real_eigenvalue (approximate, only when invalid), loop_nodes (the
    component that fails), positive_loops (count)}. Each loop-containing component is checked
    on its own (the eigenvalues of A are those of its components)."""
    a, b = slopes(K, n)
    edge_scale = edge_scale or {}
    edges = signed_edges(equations)
    weight: Dict[Tuple[str, str], float] = {}
    for s, t, x in edges:
        # combine="mean" (a variant): an activator's share is divided among the target's activators
        share = a / len(equations[t].activators) if (x > 0 and combine == "mean") else (a if x > 0 else -b)
        weight[(s, t)] = weight.get((s, t), 0.0) + share * edge_scale.get((s, t), 1.0)
    comps = strongly_connected(list(equations), edges)
    result = {"invalid": False, "largest_real_eigenvalue": None, "loop_nodes": [],
              "positive_loops": sum(l["positive"] for l in simple_loops(edges))}
    worst = None
    for comp in comps:
        idx = {v: i for i, v in enumerate(comp)}
        A = [[0.0] * len(comp) for _ in comp]
        for (s, t), w in weight.items():
            if s in idx and t in idx:
                A[idx[t]][idx[s]] += w

        def q(t):
            return _det([[float(i == j) - t * A[i][j] for j in range(len(comp))] for i in range(len(comp))])

        hit = None
        prev_t = 0.0
        for k in range(1, GRID + 1):
            t = k / GRID
            if q(t) <= SINGULAR_TOL:
                lo, hi = prev_t, t                 # bisect the first crossing
                for _ in range(40):
                    mid = (lo + hi) / 2
                    if q(mid) <= SINGULAR_TOL:
                        hi = mid
                    else:
                        lo = mid
                hit = hi
                break
            prev_t = t
        if hit is not None:
            lam = 1.0 / hit
            if worst is None or lam > worst[0]:
                worst = (lam, comp)
    if worst:
        result.update(invalid=True, largest_real_eigenvalue=round(worst[0], 3), loop_nodes=worst[1])
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET> (its reported model is checked)")
    ap.add_argument("--K", type=float, default=1.0)
    ap.add_argument("--n", type=float, default=2)
    args = ap.parse_args(argv)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import best_model
    from validation_common import load_equations
    net = load_equations(str(best_model.best_model(args.net).equations))
    edges = signed_edges(net.equations)
    for l in simple_loops(edges):
        if l["positive"]:
            print(f"positive loop: {' -> '.join(l['nodes'] + [l['nodes'][0]])} "
                  f"({l['activations']} activations, {l['inhibitions']} inhibitions)")
    r = check(net.equations, args.K, args.n)
    print(f"K={args.K:g} n={args.n:g}: " + (
        f"INVALID - real eigenvalue {r['largest_real_eigenvalue']} >= 1 in {', '.join(r['loop_nodes'])}"
        if r["invalid"] else "solvable (no real eigenvalue >= 1)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
