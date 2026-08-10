#!/usr/bin/env python3
"""
Phase 3 (canvas) — deterministic hierarchical layout for the cross-species
comparison canvases.

Replaces the hand-authored x/y/bp coordinates that the Canvas agent used to
write by eye. Produces the yFiles-style hierarchic layout with orthogonal
edge routing:

  * layered top-to-bottom (sources on the top band, phenotype on the bottom
    band), layers assigned by longest-path on the cycle-broken graph;
  * within-layer ordering by iterated barycenter (crossing reduction), then
    median alignment to straighten cascades into vertical columns;
  * edges leave the source through a port on its lower boundary and enter the
    target through a port on its upper boundary, ports spread evenly when a
    node carries several edges in the same direction;
  * routing is strictly orthogonal — every segment is horizontal or vertical,
    never diagonal — through allocated horizontal channels in the inter-layer
    gaps so that parallel edges never overlap.

THE LAYOUT IS COMPUTED ONCE ON THE UNION GRAPH of the two species, and each
species' panel then renders its own subset of those coordinates. That is what
makes the two canvases pixel-registered: a node or edge conserved between the
species sits at the identical position in both panels, so the reader's eye
picks up the differences rather than layout noise. Do not lay the two species
out independently.

Usage:
    python Agent/comparison/hierarchical_layout.py [--work-dir DIR] [--seed-positions]

Default work-dir: networks/_comparisons/_work

Reads:  {work_dir}/_comparison_data.json      (written by merge_comparison.py)
Writes: {work_dir}/_sec_canvas.js             (CANVAS_DATA slot)
        {work_dir}/_layout_audit.json         (layer/lane assignment, for review)

This script is the ONLY sanctioned source of canvas coordinates. Never copy
node positions or `bp` waypoint arrays out of an existing comparison report —
see the Provenance guardrails section of Agent/comparison/COMPARISON_AGENT.md.
"""

import argparse
import json
import os
import sys
from collections import defaultdict

DEFAULT_WORK_DIR = os.path.join("networks", "_comparisons", "_work")

# ── Style constants (yFiles hierarchic look) ──────────────────────────────
# These reproduce the geometry of the reference report. Changing them changes
# the house style for every comparison document, so change them deliberately.
X_MIN, X_MAX = 130.0, 503.0     # usable canvas width
Y_TOP, Y_BOTTOM = 50.0, 610.0   # source band → phenotype band
NODE_SEP = 46.0                 # nominal gap between siblings — wide enough
MIN_NODE_SEP = 38.0             # for node labels not to collide at 1:1 zoom
PORT_INSET = 8.2                # port distance from node centre, along y
PORT_SPAN = 11.0                # total width ports are spread over
PORT_STEP_MAX = 2.75            # cap on spacing between adjacent ports
CHANNEL_STEP = 5.5              # vertical spacing between routing channels
CHANNEL_FIRST_FRAC = 0.35       # first channel, as a fraction of the gap
CHANNEL_LAST_FRAC = 0.78        # last channel before we start reusing
CORRIDOR_MARGIN = 17.0          # clearance a vertical corridor needs from nodes
X_EPS = 1.0                     # below this, treat two x values as aligned
BARYCENTER_SWEEPS = 8
ALIGNMENT_PASSES = 4


# ── Graph assembly ────────────────────────────────────────────────────────

def build_union(cmp_data):
    """Union of both species' nodes and edges. sp1 wins on attribute conflicts."""
    nodes = {}
    for key in ("sp2", "sp1"):          # sp1 last so it overwrites
        for n in cmp_data.get(key, {}).get("nodes", []):
            nodes[n["id"]] = {
                "id": n["id"],
                "ty": n.get("ty", "GENE"),
                "fn": n.get("fn", ""),
                "src": bool(n.get("src", False)),
            }
    edges = {}
    for key in ("sp2", "sp1"):
        for e in cmp_data.get(key, {}).get("edges", []):
            s, t = e["s"], e["t"]
            if s not in nodes or t not in nodes:
                continue
            edges[(s, t)] = int(e.get("x", 1))
    return nodes, edges


def find_phenotype(nodes, cmp_data):
    for nid, n in nodes.items():
        if n["ty"] == "PHENOTYPE":
            return nid
    for key in ("sp1", "sp2"):
        p = cmp_data.get(key, {}).get("phenotype")
        if p and p in nodes:
            return p
    return None


def break_cycles(nodes, edges):
    """DFS cycle break. Returns (dag_edges, back_edge_set)."""
    succ = defaultdict(list)
    for (s, t) in edges:
        succ[s].append(t)
    for s in succ:
        succ[s].sort()

    WHITE, GRAY, BLACK = 0, 1, 2
    color = {n: WHITE for n in nodes}
    back = set()

    for root in sorted(nodes):
        if color[root] != WHITE:
            continue
        stack = [(root, iter(succ.get(root, ())))]
        color[root] = GRAY
        while stack:
            node, it = stack[-1]
            advanced = False
            for nxt in it:
                if color[nxt] == GRAY:
                    back.add((node, nxt))
                elif color[nxt] == WHITE:
                    color[nxt] = GRAY
                    stack.append((nxt, iter(succ.get(nxt, ()))))
                    advanced = True
                    break
            if not advanced:
                color[node] = BLACK
                stack.pop()
    return {e for e in edges if e not in back}, back


def assign_layers(nodes, dag_edges, phenotype):
    """
    Layering in three steps:

    1. longest-path from the sources, which fixes a feasible topological depth;
    2. re-tighten every node downwards so it sits just above its first
       consumer — putting all sources on the top band makes for a crowded
       first row and long edges spanning the whole drawing;
    3. local refinement, moving each node to the median of its neighbours
       within its feasible range, which is what actually shortens edges.

    The phenotype always ends up alone on the bottom band.
    """
    preds = defaultdict(list)
    succs = defaultdict(list)
    indeg = {n: 0 for n in nodes}
    for (s, t) in dag_edges:
        preds[t].append(s)
        succs[s].append(t)
        indeg[t] += 1

    # 1. Longest path from sources.
    layer = {n: 0 for n in nodes}
    queue = sorted(n for n in nodes if indeg[n] == 0)
    remaining = dict(indeg)
    order = []
    while queue:
        n = queue.pop(0)
        order.append(n)
        for t in sorted(succs[n]):
            layer[t] = max(layer[t], layer[n] + 1)
            remaining[t] -= 1
            if remaining[t] == 0:
                queue.append(t)
                queue.sort()

    # Any node not reached (inside a residual cycle) goes below its predecessors.
    for n in sorted(nodes):
        if n not in order and preds[n]:
            layer[n] = max(layer[p] for p in preds[n]) + 1

    if phenotype:
        others = [layer[n] for n in nodes if n != phenotype]
        layer[phenotype] = (max(others) + 1) if others else 1

    bottom = max(layer.values())
    pinned = {phenotype} if phenotype else set()

    # 2. Pull each node down to just above its earliest consumer.
    for n in sorted(nodes, key=lambda v: -layer[v]):
        if n in pinned or not succs[n]:
            continue
        layer[n] = min(layer[t] for t in succs[n]) - 1

    # 3. Median refinement inside the feasible range.
    for _ in range(4):
        moved = False
        for n in sorted(nodes):
            if n in pinned:
                continue
            lo = max((layer[p] for p in preds[n]), default=0) + 1
            hi = min((layer[t] for t in succs[n]), default=bottom) - 1
            if not preds[n]:
                lo = 0
            if hi < lo:
                continue
            neighbours = sorted([layer[p] for p in preds[n]] + [layer[t] for t in succs[n]])
            if not neighbours:
                continue
            target = neighbours[len(neighbours) // 2]
            best = max(lo, min(target, hi))
            if best != layer[n]:
                layer[n] = best
                moved = True
        if not moved:
            break

    # Compact away empty layers.
    used = sorted(set(layer.values()))
    remap = {old: i for i, old in enumerate(used)}
    return {n: remap[l] for n, l in layer.items()}


# ── Ordering and coordinates ──────────────────────────────────────────────

def order_layers(nodes, edges, layer):
    layers = defaultdict(list)
    for n in sorted(nodes):
        layers[layer[n]].append(n)
    n_layers = max(layers) + 1

    preds = defaultdict(list)
    succs = defaultdict(list)
    for (s, t) in edges:
        if layer[s] == layer[t]:
            continue
        upper, lower = (s, t) if layer[s] < layer[t] else (t, s)
        preds[lower].append(upper)
        succs[upper].append(lower)

    pos = {n: i for l in layers for i, n in enumerate(layers[l])}

    def sweep(indices, neighbours):
        for li in indices:
            row = layers[li]
            if len(row) < 2:
                continue
            keyed = []
            for i, n in enumerate(row):
                nb = [pos[m] for m in neighbours[n] if m in pos]
                keyed.append((sum(nb) / len(nb) if nb else float(pos[n]), i, n))
            keyed.sort()
            layers[li] = [n for _, _, n in keyed]
            for i, n in enumerate(layers[li]):
                pos[n] = i

    for _ in range(BARYCENTER_SWEEPS):
        sweep(range(1, n_layers), preds)
        sweep(range(n_layers - 2, -1, -1), succs)

    return layers, n_layers, preds, succs


def assign_coordinates(layers, n_layers, preds, succs):
    """x from ordering + median alignment; y from evenly spaced layer bands."""
    centre = (X_MIN + X_MAX) / 2.0
    x = {}
    for li in range(n_layers):
        row = layers[li]
        k = len(row)
        if k == 0:
            continue
        step = NODE_SEP if k == 1 else min(NODE_SEP, (X_MAX - X_MIN) / (k - 1))
        start = centre - step * (k - 1) / 2.0
        for i, n in enumerate(row):
            x[n] = start + i * step

    def relax(indices, neighbours):
        for li in indices:
            row = layers[li]
            if not row:
                continue
            desired = []
            for n in row:
                nb = [x[m] for m in neighbours[n] if m in x]
                desired.append(sorted(nb)[len(nb) // 2] if nb else x[n])
            # Left-to-right then right-to-left, each enforcing min separation.
            for i in range(len(row)):
                lo = X_MIN if i == 0 else x[row[i - 1]] + MIN_NODE_SEP
                x[row[i]] = max(lo, desired[i])
            x[row[-1]] = min(x[row[-1]], X_MAX)
            for i in range(len(row) - 2, -1, -1):
                x[row[i]] = min(x[row[i]], x[row[i + 1]] - MIN_NODE_SEP)
            # A crowded layer can still overflow on the left — compress it to fit.
            width = x[row[-1]] - x[row[0]]
            if x[row[0]] < X_MIN:
                if width <= X_MAX - X_MIN:
                    shift = X_MIN - x[row[0]]
                    for n in row:
                        x[n] += shift
                else:
                    scale = (X_MAX - X_MIN) / width
                    left = x[row[0]]
                    for n in row:
                        x[n] = X_MIN + (x[n] - left) * scale

    for _ in range(ALIGNMENT_PASSES):
        relax(range(1, n_layers), preds)
        relax(range(n_layers - 2, -1, -1), succs)

    # Alignment tends to drag the drawing against one wall — re-centre it.
    if x:
        lo, hi = min(x.values()), max(x.values())
        shift = (X_MIN + X_MAX) / 2.0 - (lo + hi) / 2.0
        for n in x:
            x[n] += shift

    y = {}
    span = Y_BOTTOM - Y_TOP
    for li in range(n_layers):
        band = Y_TOP if n_layers == 1 else Y_TOP + span * li / (n_layers - 1)
        for n in layers[li]:
            y[n] = round(band, 1)

    return {n: round(v, 1) for n, v in x.items()}, y


# ── Ports and orthogonal routing ──────────────────────────────────────────

def assign_ports(edges, layer, x, y):
    """Spread ports along the node boundary; returns {(s,t): (sx, sy, tx, ty)}."""
    out_edges = defaultdict(list)
    in_edges = defaultdict(list)
    for (s, t) in edges:
        down = layer[t] >= layer[s]
        out_edges[(s, down)].append((s, t))
        in_edges[(t, down)].append((s, t))

    def spread(k):
        if k <= 1:
            return [0.0]
        step = min(PORT_STEP_MAX, PORT_SPAN / (k - 1))
        return [(i - (k - 1) / 2.0) * step for i in range(k)]

    port = {}
    for (node, down), group in out_edges.items():
        group.sort(key=lambda e: (x[e[1]], e[1]))
        for off, e in zip(spread(len(group)), group):
            sy = y[node] + PORT_INSET if down else y[node] - PORT_INSET
            port.setdefault(e, {})["s"] = (round(x[node] + off, 1), round(sy, 1))
    for (node, down), group in in_edges.items():
        group.sort(key=lambda e: (x[e[0]], e[0]))
        for off, e in zip(spread(len(group)), group):
            ty = y[node] - PORT_INSET if down else y[node] + PORT_INSET
            port.setdefault(e, {})["t"] = (round(x[node] + off, 1), round(ty, 1))
    return port


class ChannelAllocator:
    """Hands out non-overlapping horizontal routing channels per inter-layer gap."""

    def __init__(self):
        self.gaps = defaultdict(list)   # gap key -> [(y, [ (x0,x1), ... ]) ]

    def get(self, gap_key, y_upper, y_lower, x0, x1):
        lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
        lo -= 2.0
        hi += 2.0
        height = y_lower - y_upper
        base = y_upper + height * CHANNEL_FIRST_FRAC
        limit = y_upper + height * CHANNEL_LAST_FRAC
        lanes = self.gaps[gap_key]

        for cy, spans in lanes:
            if all(hi <= a or lo >= b for a, b in spans):
                spans.append((lo, hi))
                return cy
        cy = base + len(lanes) * CHANNEL_STEP
        if cy > limit:
            # Gap is saturated — reuse the lane with the least crowding.
            idx = min(range(len(lanes)), key=lambda i: len(lanes[i][1]))
            lanes[idx][1].append((lo, hi))
            return lanes[idx][0]
        lanes.append((round(cy, 1), [(lo, hi)]))
        return round(cy, 1)


def crossed_node_xs(layers, x, l_from, l_to):
    """x positions of every node on a layer strictly between the two endpoints."""
    blocked = []
    for li in range(min(l_from, l_to) + 1, max(l_from, l_to)):
        blocked.extend(x[n] for n in layers[li])
    return sorted(blocked)


def corridor_candidates(blocked, prefer):
    """Vertical corridors with CORRIDOR_MARGIN clearance, nearest to `prefer` first."""
    if not blocked:
        return [round(prefer, 1)]
    cands = [X_MIN + CORRIDOR_MARGIN / 2, X_MAX - CORRIDOR_MARGIN / 2,
             blocked[0] - CORRIDOR_MARGIN, blocked[-1] + CORRIDOR_MARGIN]
    for a, b in zip(blocked, blocked[1:]):
        if b - a >= 2 * CORRIDOR_MARGIN:
            cands.append((a + b) / 2.0)
    ok = [c for c in cands
          if X_MIN <= c <= X_MAX and all(abs(c - v) >= CORRIDOR_MARGIN for v in blocked)]
    if not ok:
        # Fully blocked: fall back to the widest available gap.
        widest = max(zip(blocked, blocked[1:]), key=lambda p: p[1] - p[0],
                     default=(prefer, prefer))
        ok = [(widest[0] + widest[1]) / 2.0]
    return [round(c, 1) for c in sorted(set(ok), key=lambda c: abs(c - prefer))]


def route_edges(edges, layer, layers, x, y, port):
    """Strictly orthogonal polylines. Every segment is horizontal or vertical."""
    alloc = ChannelAllocator()
    band = {}
    for li, row in layers.items():
        if row:
            band[li] = y[row[0]]

    routed = {}
    # Deterministic order, short edges first so they claim the tight channels.
    for (s, t) in sorted(edges, key=lambda e: (abs(layer[e[1]] - layer[e[0]]), e)):
        sx, sy = port[(s, t)]["s"]
        tx, ty = port[(s, t)]["t"]
        ls, lt = layer[s], layer[t]
        blocked = crossed_node_xs(layers, x, ls, lt)

        # Straight vertical, but only when it does not spear a node on one of
        # the layers in between.
        if abs(sx - tx) < X_EPS and all(abs(sx - v) >= CORRIDOR_MARGIN
                                        for v in blocked):
            mid = round((sx + tx) / 2.0, 1)
            routed[(s, t)] = [[mid, sy], [mid, ty]]
            continue

        if ls == lt:
            # Same-layer edge: dip into the gap below and come back up.
            lower = band.get(ls + 1, y[s] + 2 * PORT_INSET + CHANNEL_STEP * 4)
            cy = alloc.get(("flat", ls), y[s] + PORT_INSET, lower, sx, tx)
            routed[(s, t)] = [[sx, sy], [sx, cy], [tx, cy], [tx, ty]]
            continue

        upper_l, lower_l = (ls, lt) if ls < lt else (lt, ls)
        if abs(lt - ls) == 1:
            cy = alloc.get(upper_l, band[upper_l], band[lower_l], sx, tx)
            routed[(s, t)] = [[sx, sy], [sx, cy], [tx, cy], [tx, ty]]
            continue

        # Multi-layer span: jog out to a clear vertical corridor, then back in.
        cands = corridor_candidates(blocked, (sx + tx) / 2.0)
        # A straight drop at the source or target port is tidier when it happens
        # to be clear of every node on the layers the edge crosses.
        for straight in (sx, tx):
            if all(abs(straight - v) >= CORRIDOR_MARGIN for v in blocked):
                cands.insert(0, straight)
                break
        cx = cands[0]
        c1 = alloc.get(upper_l, band[upper_l], band[upper_l + 1], sx, cx)
        c2 = alloc.get(lower_l - 1, band[lower_l - 1], band[lower_l], cx, tx)
        if abs(cx - sx) < X_EPS:
            routed[(s, t)] = [[sx, sy], [sx, c2], [tx, c2], [tx, ty]]
        elif abs(cx - tx) < X_EPS:
            routed[(s, t)] = [[sx, sy], [sx, c1], [tx, c1], [tx, ty]]
        else:
            routed[(s, t)] = [[sx, sy], [sx, c1], [cx, c1], [cx, c2], [tx, c2], [tx, ty]]
    return routed


# ── Emit ──────────────────────────────────────────────────────────────────

def species_payload(sp, nodes, x, y, routed):
    out_nodes = []
    for n in sp.get("nodes", []):
        if n["id"] not in x:
            continue
        out_nodes.append({
            "id": n["id"],
            "ty": n.get("ty", "GENE"),
            "fn": n.get("fn", ""),
            "src": bool(n.get("src", False)),
            "x": x[n["id"]],
            "y": y[n["id"]],
        })
    out_edges = []
    for i, e in enumerate(sp.get("edges", []), start=1):
        key = (e["s"], e["t"])
        if key not in routed:
            continue
        out_edges.append({
            "s": e["s"],
            "t": e["t"],
            "x": int(e.get("x", 1)),
            "id": e.get("eid") or f"E{i:03d}",
            "bp": routed[key],
        })
    return {
        "nodes": out_nodes,
        "edges": out_edges,
        "meta": {
            "slug": sp.get("species_slug", ""),
            "phenotype": sp.get("phenotype", ""),
            "species": sp.get("species_scientific", ""),
            "flash_p_version": "light-1.0-debiasing",
            "n_nodes": len(out_nodes),
            "n_edges": len(out_edges),
        },
    }


def js_set(name, values):
    body = ",".join(json.dumps(v) for v in sorted(values))
    return f"const {name} = new Set([{body}]);"


def main():
    ap = argparse.ArgumentParser(
        description="Deterministic hierarchical layout for comparison canvases.")
    ap.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    args = ap.parse_args()

    data_path = os.path.join(args.work_dir, "_comparison_data.json")
    if not os.path.exists(data_path):
        print(f"ERROR: {data_path} not found — run merge_comparison.py first.",
              file=sys.stderr)
        return 1
    with open(data_path, encoding="utf-8") as f:
        cmp_data = json.load(f)

    nodes, edges = build_union(cmp_data)
    if not nodes:
        print("ERROR: union graph is empty.", file=sys.stderr)
        return 1

    phenotype = find_phenotype(nodes, cmp_data)
    dag_edges, back = break_cycles(nodes, edges)
    layer = assign_layers(nodes, dag_edges, phenotype)
    layers, n_layers, preds, succs = order_layers(nodes, edges, layer)
    x, y = assign_coordinates(layers, n_layers, preds, succs)
    port = assign_ports(edges, layer, x, y)
    routed = route_edges(edges, layer, layers, x, y, port)

    sp1 = species_payload(cmp_data["sp1"], nodes, x, y, routed)
    sp2 = species_payload(cmp_data["sp2"], nodes, x, y, routed)

    lines = [
        "// Generated by Agent/comparison/hierarchical_layout.py — do not hand-edit,",
        "// and never copy coordinates from an existing comparison report.",
        "// Layout computed once on the union graph so both panels are registered:",
        "// a conserved node or edge sits at the identical position in each canvas.",
        f"const SP1_DATA = {json.dumps(sp1, separators=(',', ':'))};",
        f"const SP2_DATA = {json.dumps(sp2, separators=(',', ':'))};",
        js_set("SP1_ONLY", cmp_data.get("sp1_only_nodes", [])),
        js_set("SP2_ONLY", cmp_data.get("sp2_only_nodes", [])),
        js_set("SP1_EDGE_ONLY", cmp_data.get("sp1_only_edges", [])),
        js_set("SP2_EDGE_ONLY", cmp_data.get("sp2_only_edges", [])),
        "",
    ]
    out_path = os.path.join(args.work_dir, "_sec_canvas.js")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

    audit = {
        "n_layers": n_layers,
        "layer_bands": {str(li): (y[layers[li][0]] if layers[li] else None)
                        for li in range(n_layers)},
        "layers": {str(li): layers[li] for li in range(n_layers)},
        "reversed_edges": sorted(f"{s}||{t}" for s, t in back),
        "union_nodes": len(nodes),
        "union_edges": len(edges),
        "waypoint_histogram": {
            str(k): sum(1 for bp in routed.values() if len(bp) == k)
            for k in sorted({len(bp) for bp in routed.values()})
        },
    }
    with open(os.path.join(args.work_dir, "_layout_audit.json"), "w",
              encoding="utf-8") as f:
        json.dump(audit, f, indent=2)

    print(f"Layout: {len(nodes)} union nodes, {len(edges)} union edges, "
          f"{n_layers} layers.")
    print(f"  SP1 panel: {sp1['meta']['n_nodes']} nodes / {sp1['meta']['n_edges']} edges")
    print(f"  SP2 panel: {sp2['meta']['n_nodes']} nodes / {sp2['meta']['n_edges']} edges")
    if back:
        print(f"  {len(back)} feedback edge(s) reversed for layering.")
    print(f"  waypoints: {audit['waypoint_histogram']}")
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
