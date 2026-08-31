#!/usr/bin/env python3
"""
Phase 3 (canvas) — deterministic hierarchical layout for the cross-species
comparison canvases.

Replaces the hand-authored x/y/bp coordinates that the Canvas agent used to
write by eye. Produces the yFiles-style hierarchic layout with orthogonal
edge routing:

  * layered top-to-bottom (sources on the top band, phenotype on the bottom
    band), layers assigned by longest-path on the cycle-broken graph;
  * every edge spanning more than one layer is split into a chain of per-layer
    placeholders, so it takes part in crossing reduction and gets a column
    reserved for it instead of being threaded past the nodes afterwards;
  * within-layer ordering by iterated barycenter (crossing reduction), then
    median alignment to straighten cascades — and whole chains — into columns;
  * edges leave the source through a port on its lower boundary and enter the
    target through a port on its upper boundary, ports spread evenly when a
    node carries several edges on the same side;
  * routing is strictly orthogonal — every segment is horizontal or vertical,
    never diagonal. Horizontal lanes are assigned symbolically first, and each
    inter-layer gap is then given exactly the height its lane count needs, so
    the allocator never has to put two edges on one lane.

Nothing here may leave two segments drawn on top of each other: coincident ink
cannot be separated by zooming, and clicking it gives you the wrong citation.
`audit_overlaps` measures this on every run and comparison_guard.py fails on
it. Edges that merely come close — chiefly the fan into a high-degree node,
which cannot be spread across a 20px glyph — are left to the reader's zoom and
to the renderer's edge chooser.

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
X_MIN, X_MAX = 130.0, 570.0     # PROVISIONAL. Like the bottom band, the width
                                # is an OUTPUT — set_x_band() replaces these
                                # before assign_x() runs. See X_BAND_* below.
Y_TOP = 50.0                    # source band; the bottom is now an OUTPUT of
Y_BOTTOM_MAX = 1400.0           # size_bands(), not a fixed constant. This is
                                # only the ceiling past which we compress.
# The 440px band these two used to pin was the drawing's worst constraint. A
# real comparison union lays out 16–18 layers tall — 1500 to 1900 units — so at
# 440 wide the drawing's aspect is about 0.25 against a panel that can show
# 0.58. The fit is then always height-limited, which left over half the canvas
# width unused while rows overflowed the band and were compressed past their
# own minimum separations. Width taken up to the point where the panel becomes
# width-limited is therefore FREE: it costs no zoom, and it measurably buys
# back bends, near-overlaps and row overflow at once.
X_BAND_MIN = 440.0              # a sparse graph keeps the old proportions
X_BAND_SLACK = 1.35             # room beyond the bare demand, for the
                                # alignment passes to straighten chains into
MIN_NODE_SEP = 38.0             # floor between two labelled nodes; the real
                                # separation is measured from the labels (sep())
DUMMY_SEP = 9.0                 # two adjacent routing columns (no label)
DUMMY_SEP_MIN = 7.5             # hard floor when a layer has to be compressed
REAL_DUMMY_SEP = 18.0           # a routing column beside a labelled node glyph
PORT_INSET = 8.2                # fallback inset; the real one is per glyph, see
                                # glyph_metrics() — a node's end symbol has to
                                # clear the shape it points at
PORT_SPAN = 26.0                # total width ports are spread over
PORT_STEP_MAX = 8.0             # cap on spacing between adjacent ports
PORT_STEP_MIN = 2.6             # floor: 14 ports still fan inside MIN_NODE_SEP,
                                # and no two stubs can ever land on one x
# A stub has to touch the glyph it belongs to. The fan used to be allowed to
# widen past PORT_SPAN whenever a node had more edges than the span could hold
# at PORT_STEP_MIN, which put stubs up to 37 px from a 10 px node — an edge
# apparently starting in empty space beside the gene rather than on it. The fan
# is now capped at the glyph instead, and hops that do not fit leave through the
# node's left or right face, which reads as an attachment because the stub still
# starts on the outline.
PORT_X_MAX = 9.0                # furthest a top/bottom port may sit from centre
SIDE_PORT_GAP = 9.0             # air between a side anchor and its vertical run.
                                # With ARROW_GAP this is the whole length of a
                                # side port's horizontal leg, and an end symbol
                                # drawn on a leg shorter than itself reaches back
                                # around the corner. Keep the sum over ARROW_LEN.
SIDE_PORT_STEP = 5.0            # spacing between stacked ports on one face
SIDE_PORT_Y_MAX = 6.0           # a stacked side port stays within the glyph
SIDE_PORT_RUN_SLACK = 18.0      # how far out a side run may be pushed
PORT_FACE_STEP = 3.0            # working spacing a boundary is sized for
# Vertical spacing between routing channels — SOLVED per run, not a constant.
# It was justified as "above the renderer's 7px pick threshold", which is not a
# fixed number of world units at all: the threshold is 7/scale, so 12 is
# generous at a fit of 0.9 and not enough at 0.48. Meanwhile it is the single
# largest term in the drawing's height — this graph spends 39 lane-steps across
# its 12 gaps, so every unit costs 39 units of height. Solving it against the
# fit spends exactly what pickability needs and no more, and it composes with
# the band solver: a shorter drawing fits larger, which lowers the threshold,
# which shortens it again.
CHANNEL_STEP_MIN = 8.0          # below this, lanes read as one thick line
CHANNEL_STEP_MAX = 12.0         # a CEILING, never a target. Letting the solver
                                # raise the step when the fit is poor is a
                                # feedback loop pointing the wrong way: wider
                                # lanes make the drawing taller, which fits
                                # smaller, which demands wider lanes again. The
                                # step may only ever be spent DOWN from here,
                                # when a good fit means pickability is already
                                # satisfied with less.
CHANNEL_STEP = 12.0             # provisional; set by solve_channel_step()
LANE_MARGIN = 11.0              # clearance between a node band and the lanes.
                                # This is also the shortest a final stub can be,
                                # and the arrowhead drawn on it is 8 long: at
                                # the old 6 the head reached back past the bend
                                # and reads as a barb pointing off sideways.
                                # Keep it clear of ARROW_LEN.
MIN_GAP = 34.0                  # a sparse inter-layer gap never collapses below
X_EPS = 1.0                     # below this, treat two x values as aligned
AXIS_EPS = 0.6                  # a polyline leg shorter than this counts as zero
BARYCENTER_SWEEPS = 8
ALIGNMENT_PASSES = 6
CHAIN_ALIGN_ROUNDS = 8          # straighten_chains sweeps; chains fight each
                                # other for room, so one pass does not settle
SIMPLIFY_ROUNDS = 6             # ceiling on simplify_bends; it reaches a
                                # fixpoint well before this and stops early

# Mirrored from comparison_template.html — these are the RENDERER's numbers and
# must be kept in step with it, or the pickability estimate below goes stale.
NODE_RADIUS = 10.0              # draw(): const R=10
NODE_RADIUS_UNIQUE = 12.0       # nodeAt(): species-unique nodes draw larger
PHENOTYPE_EXTRA = 4.0           # draw(): const R = ty==='PHENOTYPE' ? base+4
ARROW_LEN = 8.0                 # draw(): const al=8, the arrowhead's length
ARROW_GAP = 2.0                 # clear air between a glyph and the symbol
# The shapes draw(): most node types are a circle or a rounded rect and carry
# their full width right up to the boundary, but HORMONE/METABOLITE draw as a
# diamond and ENVIRONMENT/REGULATORY_RNA as a triangle. Those taper to a point
# at the top, so a port fanned out to the side of one arrives level with the
# apex and several units clear of any ink — an arrow aimed at nothing. Give the
# tapering shapes a narrow fan and let their overflow go out the sides.
TAPERED_TYPES = frozenset({"HORMONE", "METABOLITE", "ENVIRONMENT",
                           "REGULATORY_RNA"})
PORT_X_MAX_TAPERED = 4.0
PANEL_CANVAS_W = 528.0          # .page 1120 − 48 padding − 16 gap, ÷ 2
PANEL_CANVAS_H = 700.0          # resize(): this.H when not fullscreen. Kept to
                                # what a laptop window can show at once. A
                                # 1440x900 window has an 813px viewport, and the
                                # panel also carries a ~40px header and a ~30px
                                # caption, so 700 lands the whole panel on
                                # screen with room to spare. At 880 the canvas
                                # alone overflowed it and the reader had to
                                # scroll a diagram whose whole point is being
                                # taken in at a glance. The renderer clamps below this again
                                # on a short window (see resize()); the drawing
                                # is fitted, so a smaller panel costs zoom, not
                                # content. MIRRORED IN comparison_template.html.
FIT_PAD = 14.0                  # fitScale() breathing room
FIT_MARGIN = 16.0               # unionBounds() padding, each side
PICK_THRESHOLD_PX = 7.0         # edgeAt(): const THRESH = 7/this.scale

# Overlap audit
MIN_OVERLAP_LEN = 3.0           # parallel spans must share more than this
NEAR_NODE_RADIUS = 22.0         # inside this of a node, fan crowding is expected
NODE_CLEARANCE = NODE_RADIUS_UNIQUE   # an edge closer than this to an unrelated
                                # node is drawn across its glyph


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


# ── Dummy chains ──────────────────────────────────────────────────────────
# An edge spanning several layers used to be routed after the coordinates were
# frozen, by searching for a vertical corridor that missed the nodes in
# between. Nothing reserved those corridors, so long edges piled into the same
# one and their verticals coincided exactly.
#
# The standard Sugiyama answer is to give every long edge a placeholder vertex
# on each layer it crosses. They cost nothing to draw, but they make the long
# edge a first-class citizen of the two phases that matter: barycenter ordering
# finally sees it (so its crossings are minimised rather than discovered), and
# x-relaxation reserves it a column of its own (so it cannot collide with
# another edge or with a node). Routing then has nothing left to search for.

DUMMY_MARK = "·"     # a node id can never contain this


def is_dummy(v):
    return isinstance(v, str) and v.startswith(DUMMY_MARK)


def glyph_metrics(ty, unique=False):
    """(radius, port inset, boundary half-width) for one node's drawn shape.

    Edges are painted before nodes, so an end symbol placed inside the glyph is
    simply covered by it — which is how an inhibition bar ends up invisible
    behind the gene it inhibits. The inset therefore has to clear the radius the
    renderer will actually use, and that radius is not one number: a
    species-unique node draws 1.2× larger and the phenotype larger again.

    Kept here, beside the mirrored renderer constants, so the layout and the
    guard cannot end up with different ideas of where a port belongs.
    """
    radius = NODE_RADIUS_UNIQUE if unique else NODE_RADIUS
    if ty == "PHENOTYPE":
        radius += PHENOTYPE_EXTRA
    if ty in TAPERED_TYPES:
        x_max = PORT_X_MAX_TAPERED
    else:
        # The boundary a node offers is as wide as the node is, so scale with
        # the drawn radius rather than assuming everything is a plain gene. The
        # phenotype draws half again as large and carries the most edges in the
        # graph; sizing its fan for a gene sent five of them out of the side
        # faces, and each of those costs the edge an extra bend.
        x_max = round(radius - 1.0, 1)
    return radius, round(radius + ARROW_GAP, 1), x_max


# ── Labels ────────────────────────────────────────────────────────────────
# A node's name is drawn BELOW its glyph, not inside it. Inside was never
# survivable: at 6.5px on a 20px circle, 52% of the node names in this
# repository are wider than the glyph they sit on and 28 of them are wider than
# MIN_NODE_SEP, so they ran through the neighbouring node. Nothing measured the
# text either — MIN_NODE_SEP was a fixed guess with no relation to it.
#
# Below the glyph, uniformly for every node, the glyph goes back to being a
# pure type-and-species token and the name gets as much width as it needs. The
# cost is that the label crosses the routing lanes under its own node, which is
# what the renderer's halo is for.

# Helvetica-Bold advance widths, per 1000 em. The renderer asks for
# "bold <n>px Helvetica,Arial,sans-serif"; Arial's bold advances match
# Helvetica's to within a per-mille or two, so one table covers the fallback.
_ADV_UPPER = {"I": 278, "J": 556, "M": 833, "W": 944}
_ADV_LOWER = {"i": 278, "j": 278, "l": 278, "f": 333, "t": 333, "r": 389,
              "m": 889, "w": 778}
_ADV_PUNCT = {" ": 278, "_": 556, ".": 278, "-": 333, "/": 278, "+": 584,
              "(": 333, ")": 333, ",": 278, "'": 238}


def _advance(ch):
    if ch.isupper():
        return _ADV_UPPER.get(ch, 722)
    if ch.islower():
        return _ADV_LOWER.get(ch, 556)
    if ch.isdigit():
        return 556
    return _ADV_PUNCT.get(ch, 556)


def text_width(s, size):
    """Width of `s` in world units at `size`, in the renderer's bold face."""
    return sum(_advance(c) for c in s) / 1000.0 * size


LABEL_PX_TARGET = 7.2      # the size the reader actually gets, in CSS pixels,
                           # once the panel's fit scale is applied. The old
                           # fixed 6.5 world units rendered at 3.1 CSS px on a
                           # real comparison graph — the world size has to be
                           # solved for the fit, not asserted.
LABEL_WORLD_MIN = 6.5      # never smaller than the old constant
LABEL_WORLD_MAX = 13.0     # past this the reserved widths grow faster than the
                           # extra legibility is worth, and the band blows out
LABEL_LINE_GAP = 1.15      # line height, as a multiple of the font size
LABEL_GLYPH_GAP = 2.5      # air between the bottom of the glyph and the text
LABEL_SEP_GAP = 5.0        # air between two neighbouring labels
LABEL_MAX_LINES = 2        # a third line pushes into the next layer's lanes
LABEL_SPLIT_CHARS = 11     # a single token longer than this is hyphen-split,
                           # because one unbreakable word sets the row's width

# Solved once per run by plan_labels(); read by sep(), the payload writer and
# the audit. Module-level for the same reason the style constants are: every
# function in the pipeline has to agree on one set of numbers.
LABEL_SIZE = LABEL_WORLD_MIN
LABEL_LINES = {}
LABEL_HALF = {}


def label_lines(name):
    """Wrap a node name to at most LABEL_MAX_LINES, balancing the lines.

    The old renderer wrapped on the FIRST underscore only and only when the
    name was over 12 characters, so `Node_Of_Flowering_Initiation` drew as
    `Node` / `Of_Flowering_Initiation` and `WATER_STRESS` — exactly 12 — did
    not wrap at all.
    """
    tokens = [t for t in name.split("_") if t]
    if not tokens:
        return [name]
    if len(tokens) == 1:
        # Only an unbreakable single word is hyphenated. Doing it to every
        # token turned `Nitrogen_Availability` into "Nitrogen availabili-" over
        # "ty", when the underscore was already offering a clean break.
        t = tokens[0]
        if len(t) <= LABEL_SPLIT_CHARS:
            return [t]
        cut = (len(t) + 1) // 2
        return [t[:cut] + "-", t[cut:]]
    # Break at whichever point leaves the two lines closest in width, so a
    # label reads as a block rather than a long line over a short one.
    best, best_cost = None, None
    for i in range(1, len(tokens)):
        a = " ".join(tokens[:i])
        b = " ".join(tokens[i:])
        cost = abs(text_width(a, 10.0) - text_width(b, 10.0))
        if best_cost is None or cost < best_cost:
            best, best_cost = (a, b), cost
    lines = list(best)
    return lines[:LABEL_MAX_LINES]


def label_metrics(name, size):
    """(lines, half-width) for one node's label at `size`."""
    lines = label_lines(name)
    return lines, max(text_width(l, size) for l in lines) / 2.0


def plan_labels(nodes, size):
    """Fix the label size for the run and measure every name against it."""
    global LABEL_SIZE, LABEL_LINES, LABEL_HALF
    LABEL_SIZE = round(size, 2)
    LABEL_LINES, LABEL_HALF = {}, {}
    for v in nodes:
        lines, half = label_metrics(v, LABEL_SIZE)
        LABEL_LINES[v] = lines
        LABEL_HALF[v] = round(half, 2)


def label_block_height(n_lines=LABEL_MAX_LINES, size=None):
    """How far below a node's centre its label reaches."""
    size = LABEL_SIZE if size is None else size
    return LABEL_GLYPH_GAP + n_lines * size * LABEL_LINE_GAP


def chain_key(v):
    """The edge a placeholder belongs to, recovered from its id."""
    return v[len(DUMMY_MARK):].rsplit("@", 1)[0]


def chain_members(vertices):
    """{edge key: [placeholder, ...]} — the columns straightening works on.

    Sorted throughout: these lists drive geometry, and a set's iteration order
    leaking into coordinates would make the layout non-deterministic, which the
    guard's panel-registration check would then fail intermittently.
    """
    groups = defaultdict(list)
    for v in sorted(vertices):
        if is_dummy(v):
            groups[chain_key(v)].append(v)
    return groups


def insert_dummies(nodes, edges, layer):
    """Expand multi-layer edges into chains of per-layer placeholders.

    Returns (vertices, hops, chains):
      vertices  every real node plus every dummy, with its layer
      hops      the adjacent-layer segment graph the layout works on
      chains    {(s, t): [s, d1, ..., dk, t]} in DRAWING order

    Chains are built in layer order and then flipped for edges that run
    upwards, because draw() takes the arrowhead angle from the last two
    waypoints — building a feedback edge's chain top-down and forgetting to
    reverse it points the arrow at the wrong end, silently.
    """
    vertices = dict(layer)
    hops = {}
    chains = {}
    for (s, t) in sorted(edges):
        sign = edges[(s, t)]
        ls, lt = layer[s], layer[t]
        if abs(lt - ls) <= 1:
            hops[(s, t)] = sign
            chains[(s, t)] = [s, t]
            continue
        upper, lower = (s, t) if ls < lt else (t, s)
        lu, ll = layer[upper], layer[lower]
        path = [upper]
        for li in range(lu + 1, ll):
            d = f"{DUMMY_MARK}{s}→{t}@{li}"
            vertices[d] = li
            path.append(d)
        path.append(lower)
        for a, b in zip(path, path[1:]):
            hops[(a, b)] = sign
        chains[(s, t)] = path if ls < lt else path[::-1]
    return vertices, hops, chains


# ── Ordering and coordinates ──────────────────────────────────────────────

def order_layers(nodes, edges, layer):
    layers = defaultdict(list)
    # Seed dummies next to their chain-mates so the sweeps start from a
    # near-straight column rather than having to discover it.
    for n in sorted(nodes, key=lambda v: (v.lstrip(DUMMY_MARK), is_dummy(v))):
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


def sep(a, b):
    """Minimum x separation between two neighbours on a layer.

    A dummy is a routing waypoint, not a glyph: it carries no label and draws
    nothing, so two of them only have to end up far enough apart for the reader
    to pick one of the two edges passing through. A labelled node needs room
    for its text, and a dummy passing one needs to clear the glyph.

    Between two labelled nodes the room needed is MEASURED, not assumed. The
    flat MIN_NODE_SEP was a guess that nothing checked against the text: it is
    enough for `FT` beside `SL` and nowhere near enough for `Brassinosteroid`
    beside `Leaf_Water_Potential`. It stays as the floor — two short names
    should not be allowed to collapse onto each other — and the labels set the
    separation whenever they need more than it.
    """
    return PAIR_SEP.get((a, b)) or base_sep(a, b)


def base_sep(a, b):
    """Separation from the glyphs alone, before labels are taken into account."""
    da, db = is_dummy(a), is_dummy(b)
    if da and db:
        return DUMMY_SEP
    if da or db:
        return REAL_DUMMY_SEP
    return MIN_NODE_SEP


def label_sep(a, b):
    """Room two labelled nodes' names need between their centres."""
    if is_dummy(a) or is_dummy(b):
        return 0.0
    return LABEL_HALF.get(a, 0.0) + LABEL_HALF.get(b, 0.0) + LABEL_SEP_GAP


# Per-adjacent-pair minimum gaps, rebuilt by plan_row_seps() whenever the label
# size changes. sep() reads it, so every pass that moves a node — the relax
# sweeps, straighten_chains, settle_chains, decollide_stubs, _fit_row — honours
# the labels without any of them having to know about labels.
PAIR_SEP = {}


def row_pair_seps(row):
    """Minimum gap for each adjacent pair in one row.

    Two labelled nodes need their names to clear each other, but a row is
    mostly routing columns and they are usually not adjacent: `SMXL7` and
    `Brassinosteroid` with two placeholders between them are 45 units apart by
    base_sep and their labels want 72, so the names overlapped. That is a
    constraint across a SPAN, which no pairwise rule can express — so the
    shortfall is measured per span and spread evenly over the gaps inside it,
    turning it into pairwise minimums that every mover already respects.
    """
    gaps = [base_sep(a, b) for a, b in zip(row, row[1:])]
    reals = [i for i, v in enumerate(row) if not is_dummy(v)]
    for a, b in zip(reals, reals[1:]):
        need = label_sep(row[a], row[b])
        span = sum(gaps[a:b])
        if need > span:
            extra = (need - span) / (b - a)
            for k in range(a, b):
                gaps[k] += extra
    return gaps


def plan_row_seps(layers, n_layers):
    """Rebuild PAIR_SEP for the current label sizes."""
    PAIR_SEP.clear()
    for li in range(n_layers):
        row = layers[li]
        for (a, b), g in zip(zip(row, row[1:]), row_pair_seps(row)):
            PAIR_SEP[(a, b)] = g


def row_offsets(row):
    """Minimal cumulative x offsets for a row."""
    offs = [0.0]
    for g in row_pair_seps(row):
        offs.append(offs[-1] + g)
    return offs


def panel_fit(width, height):
    """The zoom the panel will settle on for a drawing of this size.

    Mirrors unionBounds() + fitScale() in the template. Shared by the band
    solver and by fit_scale_estimate(), so the two cannot drift apart.
    """
    avail_w = PANEL_CANVAS_W - 2 - 2 * FIT_PAD
    avail_h = PANEL_CANVAS_H - 2 * FIT_PAD
    return min(avail_w / max(width + 2 * FIT_MARGIN, 1.0),
               avail_h / max(height + 2 * FIT_MARGIN, 1.0))


def solve_channel_step(fit):
    """Lane spacing that just clears the renderer's pick radius at this fit.

    The pick threshold is PICK_THRESHOLD_PX/scale world units, so what it takes
    for two adjacent lanes to be separately clickable depends on how far out the
    panel is showing the drawing. Spending more than that buys nothing and is
    charged to every gap in the graph.
    """
    global CHANNEL_STEP
    need = PICK_THRESHOLD_PX / max(fit, 0.01)
    CHANNEL_STEP = round(max(CHANNEL_STEP_MIN, min(CHANNEL_STEP_MAX, need)), 2)
    return CHANNEL_STEP


def affordable_width(height):
    """The widest the drawing can be before the panel stops being height-limited.

    Below this the fit is set by the height alone, so the extra width is free.
    """
    avail_w = PANEL_CANVAS_W - 2 - 2 * FIT_PAD
    avail_h = PANEL_CANVAS_H - 2 * FIT_PAD
    return avail_w * (height + 2 * FIT_MARGIN) / avail_h - 2 * FIT_MARGIN


def natural_band_width(layers, n_layers):
    """The width the widest row wants with nothing compressed."""
    widest = 0.0
    for li in range(n_layers):
        row = layers[li]
        if len(row) < 2:
            continue
        widest = max(widest, row_offsets(row)[-1])
    return widest


def set_x_band(width):
    """Fix the usable x band for this run.

    Anchored at the reference left edge and grown rightwards, so every
    coordinate the layout emits stays positive whatever width it solves for.
    """
    global X_MIN, X_MAX
    X_MIN = 130.0
    X_MAX = round(X_MIN + max(X_BAND_MIN, width), 1)
    return X_MAX - X_MIN


def assign_x(layers, n_layers, preds, succs, overflow):
    """x from ordering + median alignment. y is decided later, from lane demand."""
    centre = (X_MIN + X_MAX) / 2.0
    x = {}
    for li in range(n_layers):
        row = layers[li]
        if not row:
            continue
        # Lay the row out by cumulative pairwise separation, then centre it —
        # a single uniform step cannot express "dummies pack tighter".
        offs = row_offsets(row)
        start = centre - offs[-1] / 2.0
        for n, o in zip(row, offs):
            x[n] = start + o

    def relax(indices, neighbours):
        for li in indices:
            row = layers[li]
            if not row:
                continue
            desired = []
            for n in row:
                nb = sorted(x[m] for m in neighbours[n] if m in x)
                if not nb:
                    desired.append(x[n])
                elif len(nb) % 2:
                    desired.append(nb[len(nb) // 2])
                else:
                    # True median. Taking the upper of the two middles biases
                    # every even-degree vertex rightward, and a dummy — which
                    # has exactly one neighbour on each side — never settles
                    # between them, so its chain stays a staircase.
                    desired.append((nb[len(nb) // 2 - 1] + nb[len(nb) // 2]) / 2.0)
            # Left-to-right then right-to-left, each enforcing min separation —
            # both the adjacent one and, between labelled nodes, the one their
            # names need across whatever routing columns lie between.
            last_real = None
            for i in range(len(row)):
                lo = X_MIN if i == 0 else x[row[i - 1]] + sep(row[i - 1], row[i])
                if not is_dummy(row[i]) and last_real is not None:
                    lo = max(lo, x[last_real] + label_sep(last_real, row[i]))
                x[row[i]] = max(lo, desired[i])
                if not is_dummy(row[i]):
                    last_real = row[i]
            x[row[-1]] = min(x[row[-1]], X_MAX)
            next_real = None
            for i in range(len(row) - 1, -1, -1):
                if i < len(row) - 1:
                    hi = x[row[i + 1]] - sep(row[i], row[i + 1])
                    if not is_dummy(row[i]) and next_real is not None:
                        hi = min(hi, x[next_real] - label_sep(row[i], next_real))
                    x[row[i]] = min(x[row[i]], hi)
                if not is_dummy(row[i]):
                    next_real = row[i]
            if x[row[0]] < X_MIN:
                _fit_row(row, x, li, overflow)

    for _ in range(ALIGNMENT_PASSES):
        relax(range(1, n_layers), preds)
        relax(range(n_layers - 2, -1, -1), succs)

    straighten_chains(layers, x)

    # Alignment tends to drag the drawing against one wall — re-centre it.
    if x:
        lo, hi = min(x.values()), max(x.values())
        shift = (X_MIN + X_MAX) / 2.0 - (lo + hi) / 2.0
        for n in x:
            x[n] += shift

    return {n: round(v, 1) for n, v in x.items()}


def straighten_chains(layers, x):
    """Pull each long edge's placeholders onto one x, so it draws as a column.

    Relaxation alone leaves chains as staircases: every layer the chain crosses
    is a separate separation problem, and a chain nudged right on one layer and
    left on the next zigzags down the drawing. A long edge that bends a dozen
    times is harder to follow than one that overlaps something, so give inner
    segments priority — this is the point of the dummy chains, and it is also
    what keeps horizontal-lane demand (and so the height of the drawing) down,
    because an aligned chain needs no jog in the gaps it passes through.

    Longest chains first: they have the most to gain and the most to lose.

    Clamping each placeholder to the gap between its immediate neighbours is not
    enough. A chain crossing ten layers has to satisfy ten separate clamps, and
    on any layer where the row is packed the clamp pins it where it already is —
    so the column keeps whatever staircase relaxation left it with. Measured on
    the reference graph, that left chains spread over 55 units on average and
    119 at worst, which is most of the drawing's width.

    What the clamp is missing is that a packed row is not an immovable one: the
    neighbours can shuffle along and the row as a whole almost always has slack
    at its ends. _row_limit/_cascade are exactly that "how far can this move,
    pushing whoever is in the way" primitive, so ask them instead — once for the
    whole column rather than layer by layer, since a chain that can only reach
    its target on some of its layers is still a staircase.
    """
    slot = {}                      # vertex -> (layer row, index)
    for li, row in layers.items():
        for i, v in enumerate(row):
            slot[v] = (row, i)

    chains = chain_members(x)

    def align(members):
        """Cascade one chain onto a single x, as near its median as it can get."""
        # One feasible interval for the entire column: the intersection of what
        # every layer it passes through can offer.
        lo, hi = X_MIN, X_MAX
        for v in members:
            row, i = slot[v]
            lo = max(lo, _row_limit(row, i, -1, x))
            hi = min(hi, _row_limit(row, i, +1, x))
        if lo > hi:
            return
        xs = sorted(x[v] for v in members)
        target = max(lo, min(xs[len(xs) // 2], hi))
        # Nearest members first: they move without disturbing much, and the
        # room they free is what lets the far ones follow.
        for v in sorted(members, key=lambda v: (abs(x[v] - target), v)):
            row, i = slot[v]
            _cascade(row, i, target - x[v], x)

    # Longest first, ties broken by key so the order never depends on the hash.
    order = sorted(chains.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    long_chains = [m for _k, m in order if len(m) >= 2]

    # Straightening one chain cascades its neighbours, which can bend a chain
    # settled earlier in the same sweep. Repeat until the moves get small.
    for _ in range(CHAIN_ALIGN_ROUNDS):
        for members in long_chains:
            align(members)


def settle_chains(layers, x):
    """One last straightening pass, worst-first, on the final coordinates.

    The sweeps inside straighten_chains reach an equilibrium rather than a
    solution: chains competing for the same column trade it back and forth, and
    after two rounds the arrangement stops changing with about a dozen still
    crooked. Which of them ends up bent is then decided by nothing better than
    which one happened to move last.

    So finish with a single pass in worst-first order, once the drawing has been
    re-centred and snapped to its final grid. Every chain still gets
    straightened, but the ones with the most to gain go first, and the ones that
    follow are by construction moving less and disturbing them less. On the
    reference graph this is what takes DELLA→Bud_Outgrowth from an eleven-bend
    weave down to five, and it drops the total from 251 bends to 209.
    """
    slot = {}
    for _li, row in layers.items():
        for i, v in enumerate(row):
            slot[v] = (row, i)

    def spread(members):
        return max(x[v] for v in members) - min(x[v] for v in members)

    members_by_chain = [m for m in chain_members(x).values() if len(m) >= 2]
    for members in sorted(members_by_chain, key=lambda m: (-spread(m), sorted(m))):
        if spread(members) < 0.5:
            continue
        lo, hi = X_MIN, X_MAX
        for v in members:
            row, i = slot[v]
            lo = max(lo, _row_limit(row, i, -1, x))
            hi = min(hi, _row_limit(row, i, +1, x))
        if lo > hi:
            continue
        xs = sorted(x[v] for v in members)
        target = max(lo, min(xs[len(xs) // 2], hi))
        for v in sorted(members, key=lambda v: (abs(x[v] - target), v)):
            row, i = slot[v]
            _cascade(row, i, target - x[v], x)


def _fit_row(row, x, li, overflow):
    """Bring an overflowing layer back inside the band without losing separation.

    The old code rescaled the whole row uniformly, which silently violated
    every minimum separation it had just enforced — the exact overlaps this
    module exists to prevent, reintroduced by the fallback meant to save it.
    Compress in order of what can afford it: first the gaps between routing
    columns, then the gaps between labelled nodes, and only then give up and
    record it so the run can be inspected instead of quietly shipping.
    """
    width = x[row[-1]] - x[row[0]]
    avail = X_MAX - X_MIN
    if width <= avail:
        shift = X_MIN - x[row[0]]
        for n in row:
            x[n] += shift
        return

    gaps = [x[b] - x[a] for a, b in zip(row, row[1:])]
    # The room labels asked for is the LAST thing given up, not the first: an
    # overflow warning is a better outcome than two names drawn on top of each
    # other. So compression works down to the bare glyph separations, and only
    # a row that still does not fit after that falls through to the rescale.
    for floor_of in (lambda a, b: DUMMY_SEP_MIN if (is_dummy(a) and is_dummy(b)) else None,
                     lambda a, b: (30.0 if not (is_dummy(a) or is_dummy(b))
                                   else base_sep(a, b))):
        excess = sum(gaps) - avail
        if excess <= 0:
            break
        slack = []
        for i, (a, b) in enumerate(zip(row, row[1:])):
            f = floor_of(a, b)
            if f is not None and gaps[i] > f:
                slack.append((i, gaps[i] - f))
        total = sum(s for _, s in slack)
        if total <= 0:
            continue
        take = min(excess, total)
        for i, s in slack:
            gaps[i] -= take * (s / total)

    if sum(gaps) > avail:
        overflow[li] = round(sum(gaps) - avail, 1)
        scale = avail / sum(gaps)
        gaps = [g * scale for g in gaps]

    pos = X_MIN
    x[row[0]] = pos
    for i, (a, b) in enumerate(zip(row, row[1:])):
        pos += gaps[i]
        x[b] = pos


# ── Ports and orthogonal routing ──────────────────────────────────────────
# Routing happens in two moves. First a SYMBOLIC pass decides, for every hop,
# which horizontal lane of its inter-layer gap it runs along — an integer, not
# a y. Only then do we know how many lanes each gap actually needs, which is
# what sizes the gap. Deciding y first is what starved the old allocator: it
# had a fixed ~4 lanes per gap and, when it ran out, quietly put two edges on
# the same one.
#
# The lane assignment depends only on x-spans, and x is already final here, so
# a second routing pass would make identical decisions. One pass, then resolve.


def build_glyphs(cmp_data, nodes):
    """Per-node (inset, boundary half-width), from the shape it will draw as.

    A node unique to one species draws larger, and only ever appears in that
    species' panel, so sizing its ports for the larger glyph costs the other
    panel nothing — conserved nodes are the only ones drawn twice and they draw
    the same size in both.
    """
    unique = set(cmp_data.get("sp1_only_nodes", []))
    unique |= set(cmp_data.get("sp2_only_nodes", []))
    ty = {}
    for key in ("sp1", "sp2"):
        for n in cmp_data.get(key, {}).get("nodes", []):
            ty.setdefault(n["id"], n.get("ty", "GENE"))
    glyphs = {}
    for v in nodes:
        _r, inset, x_max = glyph_metrics(ty.get(v, "GENE"), v in unique)
        glyphs[v] = (inset, x_max)
    return glyphs


def port_inset(v, glyphs, incoming=True):
    """How far this vertex's port stands off it.

    Only the arriving end of an edge draws a symbol, and that symbol has to
    clear the glyph or the node is painted over the top of it. The leaving end
    draws nothing, so it can sit close in and let the line emerge from under
    the node — which is both how graph drawings normally look and what keeps
    the whole drawing from growing by twice the difference on every layer.
    """
    if is_dummy(v):
        return 0.0
    if not incoming:
        return PORT_INSET
    return glyphs.get(v, (PORT_INSET, PORT_X_MAX))[0]


def port_half_width(v, glyphs, arriving=True):
    """How wide a fan this vertex's boundary can carry.

    The narrow fan a diamond or triangle gets exists so an ARRIVING arrow lands
    near the apex instead of level with it and clear of any ink. A leaving stub
    draws no symbol — the line simply emerges from under the glyph — so holding
    it to the same width buys nothing and costs a great deal: the hormones are
    the hubs of these networks, and squeezing their outgoing edges into a
    four-unit fan pushed most of them out of the side faces, one extra bend
    each. Leaving ports use the full width of the shape.
    """
    inset, narrow = glyphs.get(v, (PORT_INSET, PORT_X_MAX))
    if arriving:
        return narrow
    return max(narrow, round(inset - ARROW_GAP - 1.0, 1))


def assign_port_offsets(hops, layer, x, glyphs):
    """Fan each node's hops across its boundary. x only — y is not known yet.

    Ports are grouped by the SIDE of the node they touch, not by direction.
    A reciprocal pair (A→B alongside B→A) puts one outgoing and one incoming
    port on the same boundary; allocating the two directions in separate
    groups gives each of them offset zero, so both stubs land on the node's
    centre x and are drawn as the same line.

    Every stub must start on the glyph. A boundary only has 2*PORT_X_MAX of
    width to offer, so once a node carries more hops on one side than fit there
    at PORT_STEP_MIN, the outermost ones move to its left and right faces and
    leave horizontally instead. Widening the fan past the glyph — what this used
    to do — is not an option: it detaches the edge from the node it belongs to,
    which is worse than any bend.

    Returns (port_x, anchors) where anchors holds {(hop, end): [x, y]} for the
    side-face ports only: the point on the outline the polyline starts from,
    before it runs horizontally out to its vertical run.
    """
    side_hops = defaultdict(list)
    for (s, t) in hops:
        # Which boundary of each endpoint this hop touches.
        s_side = "bot" if layer[t] >= layer[s] else "top"
        t_side = "top" if layer[s] < layer[t] else "bot"
        side_hops[(s, s_side)].append(("s", (s, t)))
        side_hops[(t, t_side)].append(("t", (s, t)))

    def spread(k, x_max):
        """Offsets for k ports across the boundary, never wider than the glyph.

        Two stubs landing on one x is coincident ink and no amount of zooming
        recovers it, so the step never goes below PORT_STEP_MIN — but k is
        capped at the boundary's capacity by the caller, so it never has to.
        """
        if k <= 1:
            return [0.0]
        step = min(PORT_STEP_MAX, 2 * x_max / (k - 1))
        step = max(step, PORT_STEP_MIN)
        return [(i - (k - 1) / 2.0) * step for i in range(k)]

    port_x = {}
    anchors = {}
    # A node's two boundaries are fanned independently, but they share the same
    # two side faces. Allocating each boundary's overflow against its own face
    # gives the top group and the bottom group the same offsets, and their
    # horizontal legs are then drawn on top of each other — the coincident ink
    # the routing exists to prevent, arriving from the one place nothing was
    # checking. So decide face membership per boundary, but hand out positions
    # on a face once, across everything that lands on it.
    face_members = defaultdict(list)
    for (node, side), group in sorted(side_hops.items()):
        if is_dummy(node):
            # A placeholder has one hop in and one out and no glyph to fan
            # across. Leaving it out of port_x means both its legs read their x
            # straight from the vertex, so the column moves as one thing.
            continue
        # Order the fan by where each hop is heading, so stubs do not cross
        # each other before they even leave the node.
        def away(item):
            end, e = item
            other = e[1] if end == "s" else e[0]
            return (x.get(other, x[node]), other)
        group.sort(key=away)

        # How many ports this boundary can hold. Not "how many fit at the
        # absolute floor" — packing to PORT_STEP_MIN leaves decollide_stubs no
        # room to separate anything later, and since a port may no longer
        # wander off the glyph to find room, two stubs simply stay on top of
        # each other. It also has to leave room for the end symbols themselves,
        # which are about as wide as PORT_FACE_STEP. A tapering glyph offers
        # almost no boundary at all and sends nearly everything out the sides.
        # A boundary is nearly always all-arriving (the top) or all-leaving
        # (the bottom); reciprocal pairs are the only mixture, and they are
        # rare. Size the fan for whichever the group mostly is.
        arriving = sum(1 for end, e in group
                       if (end == "t") == (e[1] == node))
        x_max = port_half_width(node, glyphs, arriving * 2 >= len(group))
        face_capacity = max(1, int(2 * x_max / PORT_FACE_STEP) + 1)

        # Overflow leaves sideways, and which side is not arbitrary: the group
        # is ordered by where each hop is headed, so the ones at the front are
        # reaching left and the ones at the back right. Sending them out of the
        # near face is what stops a side port from doubling back across the node.
        over = max(0, len(group) - face_capacity)
        n_left = (over + 1) // 2
        n_right = over // 2
        left = group[:n_left]
        right = group[len(group) - n_right:] if n_right else []
        middle = group[n_left:len(group) - n_right]

        for off, (end, e) in zip(spread(len(middle), x_max), middle):
            port_x.setdefault(e, {})[end] = round(x[node] + off, 1)

        for face, members in (("left", left[::-1]), ("right", right)):
            for k, (end, e) in enumerate(members):
                face_members[(node, face)].append((side, k, end, e))

    for (node, face), members in sorted(face_members.items()):
        sign = -1.0 if face == "left" else 1.0
        # Ports serving the top boundary sit high on the face and those serving
        # the bottom sit low, so a stub never has to cross the node to reach the
        # boundary it belongs to.
        members.sort(key=lambda m: (0 if m[0] == "top" else 1, m[1], m[3]))
        n = len(members)
        # Stacked side ports must stay on the glyph in y just as boundary ports
        # must in x, so the stack is compressed to fit rather than allowed to
        # run off the top and bottom of the node.
        step = SIDE_PORT_STEP if n < 2 else min(
            SIDE_PORT_STEP, 2 * SIDE_PORT_Y_MAX / (n - 1))
        inset = port_inset(node, glyphs)
        for j, (_side, _k, end, e) in enumerate(members):
            # Offsets, not coordinates. A node can still move after its ports
            # are placed — decollide_stubs cascades whole rows — and an anchor
            # pinned to an absolute x simply gets left behind, which is the very
            # detachment this is all meant to prevent.
            run_dx = sign * (inset + ARROW_GAP + SIDE_PORT_GAP
                             + j * SIDE_PORT_STEP)
            dy = (j - (n - 1) / 2.0) * step
            port_x.setdefault(e, {})[end] = round(x[node] + run_dx, 1)
            anchors[(e, end)] = (round(sign * inset, 1),
                                 round(dy, 1), round(run_dx, 1))
    return port_x, anchors


class LaneAllocator:
    """Hands out non-overlapping horizontal lanes per inter-layer gap.

    First-fit over x-spans, exactly as before — but returning a lane INDEX with
    no upper bound, so the saturation branch that used to double-book a lane is
    gone. How much vertical room those lanes need is size_bands()' problem.
    """

    def __init__(self):
        self.gaps = defaultdict(list)   # gap key -> [ [ (x0,x1), ... ], ... ]

    def get(self, gap_key, x0, x1):
        lo, hi = (x0, x1) if x0 <= x1 else (x1, x0)
        lo -= 2.0
        hi += 2.0
        lanes = self.gaps[gap_key]
        for k, spans in enumerate(lanes):
            if all(hi <= a or lo >= b for a, b in spans):
                spans.append((lo, hi))
                return k
        lanes.append([(lo, hi)])
        return len(lanes) - 1

    def counts(self):
        return {k: len(v) for k, v in self.gaps.items()}


def route_symbolic(hops, layer, x, port_x):
    """Per hop, the lane index it uses in its gap. No y anywhere in here."""
    alloc = LaneAllocator()
    lane = {}
    # Short jogs first so they pack into the low lanes densely.
    def span(e):
        a = port_x.get(e, {}).get("s", x[e[0]])
        b = port_x.get(e, {}).get("t", x[e[1]])
        return abs(a - b)
    for e in sorted(hops, key=lambda e: (span(e), e)):
        s, t = e
        ls, lt = layer[s], layer[t]
        sx = port_x.get(e, {}).get("s", x[s])
        tx = port_x.get(e, {}).get("t", x[t])
        if ls == lt:
            lane[e] = ("flat", ls, alloc.get(("flat", ls), sx, tx))
        elif abs(sx - tx) < X_EPS:
            lane[e] = None                      # straight drop, needs no lane
        else:
            gap = min(ls, lt)
            lane[e] = (gap, alloc.get(gap, sx, tx))
    return lane, alloc.counts()


def layer_label_lines(layers, n_layers):
    """Tallest label block each layer actually carries, in lines.

    Reserving LABEL_MAX_LINES for every layer charges the whole drawing for the
    handful of names that wrap — on the reference pair, 6 of 51. The floor is a
    per-layer question, so ask it per layer.
    """
    out = {}
    for li in range(n_layers):
        reals = [v for v in layers[li] if not is_dummy(v)]
        out[li] = max((len(LABEL_LINES.get(v, [v])) for v in reals), default=1)
    return out


def size_bands(lane_counts, n_layers, gap_top=None, gap_bot=None, lines=None):
    """Give every inter-layer gap exactly the height its lanes need.

    Uniform bands were the other half of the starvation: a 46.7px gap has room
    for about four lanes however many the graph wants. Sizing each gap to its
    own demand is what lets the allocator stop double-booking.
    """
    # Each gap is sized from the two layers it actually separates. Taking the
    # largest inset in the drawing instead would let one oversized glyph — the
    # phenotype is half again the size of a gene — push every gap in the graph
    # apart, and the taller drawing then fits at a smaller zoom, which costs
    # more legibility than the extra room buys.
    top_of = (lambda li: PORT_INSET) if gap_top is None \
        else (lambda li: gap_top.get(li, PORT_INSET))
    bot_of = (lambda li: PORT_INSET) if gap_bot is None \
        else (lambda li: gap_bot.get(li, PORT_INSET))
    band = {0: Y_TOP}
    lane_y = {}
    for li in range(n_layers - 1):
        k = lane_counts.get(li, 0)
        flat = lane_counts.get(("flat", li), 0)
        need = max(k + flat, 0)
        top, bottom = top_of(li), bot_of(li)
        height = (top + bottom + 2 * LANE_MARGIN
                  + max(0, need - 1) * CHANNEL_STEP)
        # A label hangs below its own glyph, so a gap also has to be deep
        # enough that it cannot reach into the next layer's nodes. Charged for
        # the lines THIS layer carries, not for the worst case in the drawing.
        # Only the sparse gaps are ever at this floor — a gap carrying real lane
        # traffic is already several times deeper.
        n_lines = (lines or {}).get(li, LABEL_MAX_LINES)
        height = max(height, MIN_GAP,
                     label_block_height(n_lines) + NODE_RADIUS_UNIQUE + 4.0)
        base = band[li] + top + LANE_MARGIN
        for j in range(k):
            lane_y[(li, j)] = round(base + j * CHANNEL_STEP, 1)
        for j in range(flat):
            lane_y[("flat", li, j)] = round(base + (k + j) * CHANNEL_STEP, 1)
        band[li + 1] = round(band[li] + height, 1)
    return band, lane_y


def _run_y(v, end, e, y, down, anchors, incoming, glyphs):
    """Where this hop's vertical run starts at vertex v.

    A side-face port has already left the glyph horizontally by the time the
    run begins, so it starts level with the anchor rather than a port-inset
    above or below the node.
    """
    anchor = anchors.get((e, end))
    if anchor is not None:
        return y[v] + anchor[1]      # side port: level with its own outline point
    inset = port_inset(v, glyphs, incoming)
    return y[v] - inset * (1 if down else -1) if incoming \
        else y[v] + inset * (1 if down else -1)


def _stub_spans(hops, layer, x, y, port_x, lane, lane_y, anchors, glyphs):
    """Every vertical leg the routing will draw, as (gap, x, y0, y1, hop, end)."""
    spans = []
    for e in hops:
        a, b = e
        gap = min(layer[a], layer[b])
        ax = port_x.get(e, {}).get("s", x[a])
        bx = port_x.get(e, {}).get("t", x[b])
        down = layer[b] >= layer[a]
        ay = _run_y(a, "s", e, y, down, anchors, False, glyphs)
        by = _run_y(b, "t", e, y, down, anchors, True, glyphs)
        key = lane[e]
        if key is None:
            # Same two shapes materialise draws: one leg while the ends agree,
            # two once a later pass has pulled them apart.
            if abs(ax - bx) <= X_EPS:
                spans.append((gap, ax, min(ay, by), max(ay, by), e, "s"))
            else:
                my = (ay + by) / 2.0
                spans.append((gap, ax, min(ay, my), max(ay, my), e, "s"))
                spans.append((gap, bx, min(my, by), max(my, by), e, "t"))
            continue
        cy = lane_y[("flat", key[1], key[2])] if key[0] == "flat" else lane_y[(key[0], key[1])]
        spans.append((gap, ax, min(ay, cy), max(ay, cy), e, "s"))
        spans.append((gap, bx, min(cy, by), max(cy, by), e, "t"))
    return spans


MIN_STUB_SEP = 9.0      # target separation between two unrelated vertical legs
MAX_STUB_SHIFT = 8.0    # how far a stub may drift from the port that owns it.
                        # 6.0 was enough while chains still wandered — a crooked
                        # column has its legs spread over the gap already. Now
                        # that straighten_chains pulls them into one x, the
                        # columns pack tighter and a stub needs a little more
                        # room to get clear. Still under one MIN_STUB_SEP, so a
                        # stub can never travel past the leg it is escaping.
DECOLLIDE_PASSES = 6


def _row_limit(row, i, direction, x):
    """How far row[i] can travel before the row runs out of band.

    Counts the room in front of it plus the room its neighbours can yield by
    being pushed along, which is what makes a tightly-packed row movable.
    """
    if direction < 0:
        need = sum(sep(row[k], row[k + 1]) for k in range(i))
        return X_MIN + need
    need = sum(sep(row[k], row[k + 1]) for k in range(i, len(row) - 1))
    return X_MAX - need


def _cascade(row, i, delta, x):
    """Move row[i] by delta, pushing whichever neighbours are in the way."""
    if abs(delta) < 1e-9:
        return
    x[row[i]] = round(x[row[i]] + delta, 1)
    if delta < 0:
        for k in range(i - 1, -1, -1):
            limit = x[row[k + 1]] - sep(row[k], row[k + 1])
            if x[row[k]] <= limit:
                break
            x[row[k]] = round(limit, 1)
    else:
        for k in range(i + 1, len(row)):
            limit = x[row[k - 1]] + sep(row[k - 1], row[k])
            if x[row[k]] >= limit:
                break
            x[row[k]] = round(limit, 1)


def port_range(e, end, v, x, port_x, anchors, glyphs):
    """How far along the boundary this port may travel, and stay attached.

    A side-face port is pinned: its x is what puts the vertical run clear of
    the glyph, and its anchor assumes that distance. A boundary port may slide
    anywhere across the glyph it sits on, and nowhere beyond it.
    """
    if (e, end) in anchors:
        # A side port's anchor is what holds it to the glyph; the vertical run
        # beyond it is free to slide further out, which only lengthens the
        # horizontal leg between them. Pinning the run as well left the one kind
        # of stub decollide_stubs could not separate — so let it travel outward,
        # never inward past its own anchor.
        run_dx = anchors[(e, end)][2]
        pinned = round(x[v] + run_dx, 1)
        far = round(pinned + (SIDE_PORT_RUN_SLACK
                              if run_dx > 0 else -SIDE_PORT_RUN_SLACK), 1)
        return (pinned, far) if run_dx > 0 else (far, pinned)
    half = port_half_width(v, glyphs)
    return x[v] - half, x[v] + half


def decollide_stubs(hops, layer, layers, x, y, port_x, lane, lane_y, anchors,
                    glyphs):
    """Separate vertical legs that run too close together in the same gap.

    Dummy columns guarantee no two edges run down the same x *within a layer*,
    but a gap has two boundaries: a stub dropping from layer i and a stub
    rising into layer i+1 belong to different layers, so nothing kept them
    apart. When their y ranges also overlap, the two edges are drawn on top of
    each other, or close enough that neither can be picked.

    Push conflicting stubs apart symmetrically, capped at MAX_STUB_SHIFT from
    the port that owns each one so the drawing does not distort to satisfy a
    routing detail. Stubs of edges that share an endpoint are the deliberate
    port fan — leave their spacing alone, but still keep them off each other.
    """
    home = {(e, end): px for e, ends in port_x.items() for end, px in ends.items()}
    home_v = {v: x[v] for v in x if is_dummy(v)}
    slot = {}
    for li, row in layers.items():
        for i, v in enumerate(row):
            slot[v] = (row, i)
    moved = 0

    def coincident_count():
        """Legs drawn on top of each other, under the current positions."""
        per = defaultdict(list)
        for gap, sx, y0, y1, e, end in _stub_spans(hops, layer, x, y, port_x,
                                                   lane, lane_y, anchors,
                                                   glyphs):
            per[gap].append((sx, y0, y1, e))
        n = 0
        for items in per.values():
            items.sort()
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    if abs(items[i][0] - items[j][0]) > AXIS_EPS:
                        break
                    if min(items[i][2], items[j][2]) - max(items[i][1], items[j][1]) > AXIS_EPS:
                        n += 1
        return n

    # Separating one clash can create another, so the sweep does not converge
    # monotonically. Keep the best arrangement seen rather than whichever one
    # the last pass happened to leave behind.
    best = (coincident_count(), dict(x), {e: dict(v) for e, v in port_x.items()})

    for _ in range(DECOLLIDE_PASSES):
        spans = _stub_spans(hops, layer, x, y, port_x, lane, lane_y, anchors,
                            glyphs)
        per_gap = defaultdict(list)
        for gap, sx, y0, y1, e, end in spans:
            per_gap[gap].append([sx, y0, y1, e, end])

        # Work pair by pair rather than accumulating a net shift per stub. A
        # dummy wedged between two neighbours at exactly DUMMY_SEP has nowhere
        # to go, and an averaged push just stalls there; asking each side of a
        # clash in turn whether it has room lets the one that does take the
        # whole move.
        clashes = []
        for gap, items in per_gap.items():
            items.sort()
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    ax, ay0, ay1, ae, aend = items[i]
                    bx, by0, by1, be, bend = items[j]
                    dx = abs(ax - bx)
                    if dx >= MIN_STUB_SEP:
                        break          # sorted by x: nothing further is closer
                    if min(ay1, by1) - max(ay0, by0) <= AXIS_EPS:
                        continue       # y ranges do not overlap; x may coincide
                    # A shared endpoint means these two are one node's fan.
                    fan = bool({ae[0], ae[1]} & {be[0], be[1]})
                    want = AXIS_EPS * 4 if fan else MIN_STUB_SEP
                    if dx >= want:
                        continue
                    lo, hi = (i, j) if ax <= bx else (j, i)
                    clashes.append((want - dx, items[lo], items[hi]))

        if not clashes:
            break

        def room(item, direction, budget):
            """How far this stub may move, and the setter that moves it.

            A dummy's two legs ARE its column, so it is addressed by vertex and
            moves whole — kinking it at one layer to fix a local clash would
            zigzag the long edge down the drawing. A real node's leg is a port
            and moves on its own.
            """
            e_w, end_w = item[3], item[4]
            v = e_w[0] if end_w == "s" else e_w[1]
            if is_dummy(v):
                row, i = slot[v]
                # A dummy wedged between two neighbours at exactly DUMMY_SEP
                # has no room of its own, but the row as a whole almost always
                # does — sixteen columns nine units apart in a three-hundred
                # unit band. Let the move push the neighbours along ahead of it
                # and take the room from the end of the row.
                lo_b = _row_limit(row, i, -1, x)
                hi_b = _row_limit(row, i, +1, x)
                cur, base = x[v], home_v[v]

                def setter(nv, _v=v, _row=row, _i=i):
                    _cascade(_row, _i, nv - x[_v], x)
            else:
                lo_b, hi_b = port_range(e_w, end_w, v, x, port_x, anchors,
                                        glyphs)
                cur = port_x.setdefault(e_w, {}).setdefault(end_w, home[(e_w, end_w)])
                base = home[(e_w, end_w)]

                def setter(nv):
                    port_x[e_w][end_w] = nv

            lo_b = max(lo_b, base - budget)
            hi_b = min(hi_b, base + budget)
            avail = (cur - lo_b) if direction < 0 else (hi_b - cur)
            return max(0.0, avail), cur, setter

        progressed = False
        for need, left, right in sorted(clashes, key=lambda c: -c[0]):
            l_room, l_cur, l_set = room(left, -1, MAX_STUB_SHIFT)
            r_room, r_cur, r_set = room(right, +1, MAX_STUB_SHIFT)
            if l_room + r_room <= 0:
                continue
            take_l = min(l_room, need * (l_room / (l_room + r_room)))
            take_r = min(r_room, need - take_l)
            if take_l > 0.05:
                l_set(round(l_cur - take_l, 1))
                moved += 1
                progressed = True
            if take_r > 0.05:
                r_set(round(r_cur + take_r, 1))
                moved += 1
                progressed = True
        if not progressed:
            break
        score = coincident_count()
        if score < best[0]:
            best = (score, dict(x), {e: dict(v) for e, v in port_x.items()})
        if score == 0:
            break

    if best[0] < coincident_count():
        x.clear()
        x.update(best[1])
        port_x.clear()
        port_x.update(best[2])
    return moved


# ── Bend reduction ────────────────────────────────────────────────────────
# Everything above is about keeping edges apart; this is about keeping them
# readable. The two pull in opposite directions, so the moves here are proposed
# one at a time and each is measured against the panel audit before it is kept.
# An arrangement is only accepted when it removes bends AND leaves both the
# coincident-ink count and the crowding count no worse than they were. That
# ordering is deliberate: a reader can follow a bend, but cannot pick apart two
# edges drawn on the same pixels, so straightness never buys separation.


def panel_score(cmp_data, nodes, chains, hops, layer, x, y, port_x, lane,
                lane_y, anchors, glyphs):
    """(coincident, node crossings, crowded pairs, bends) for the drawing.

    Node crossings belong in the score, not just in the gate. A straight line is
    only an improvement if it is still a line the reader can attribute — one
    ruled through the middle of an uninvolved gene's glyph reads as an edge
    touching that gene, which is worse than the four bends it saved.
    """
    routed = materialise(chains, hops, layer, x, y, port_x, lane, lane_y,
                         anchors, glyphs)
    s1 = species_payload(cmp_data["sp1"], nodes, x, y, routed)
    s2 = species_payload(cmp_data["sp2"], nodes, x, y, routed)
    o1 = audit_overlaps(s1["nodes"], s1["edges"])
    o2 = audit_overlaps(s2["nodes"], s2["edges"])
    hits = (len(audit_node_hits(s1["nodes"], s1["edges"]))
            + len(audit_node_hits(s2["nodes"], s2["edges"])))
    return (o1["collinear"] + o2["collinear"], hits,
            o1["open_field"] + o2["open_field"], count_bends(routed))


def count_bends(routed):
    """Corners in the drawing. A k-point polyline turns k-2 times."""
    return sum(max(0, len(bp) - 2) for bp in routed.values())


def simplify_bends(cmp_data, nodes, chains, hops, layer, layers, x, y, port_x,
                   lane, lane_y, anchors, glyphs):
    """Remove bends that the separation passes left behind but do not need.

    Two moves, each guarded by the audit:

    chain snap  decollide_stubs nudges placeholders one layer at a time, so it
                leaves a column wobbling by a few units — invisible as a
                position, but route_symbolic's X_EPS gate turns every one of
                those wobbles into a full four-point jog. Pull the whole column
                onto one x and the jogs disappear with it.

    port snap   a hop whose two ports sit at different x has to jog through a
                horizontal lane to get between them. When the fan can spare it,
                move one port onto the other's x and the hop becomes a straight
                drop — the single biggest win available, because it applies to
                every short edge in the drawing, not just the long ones.

    Returns (moves_kept, before, after) where each score is (collinear,
    node_hits, crowded, bends), so main can report what the pass bought.
    """
    def score():
        return panel_score(cmp_data, nodes, chains, hops, layer, x, y, port_x,
                           lane, lane_y, anchors, glyphs)

    def better(cand, base):
        """A Pareto improvement: nothing worse, something better.

        Keeping the rule this general rather than "fewer bends, separation
        unchanged" costs nothing and occasionally pays: a column pulled straight
        sometimes lifts an edge off another one on its way, and there is no
        reason to refuse that move because the bend count happened to stay put.
        """
        return (all(c <= b for c, b in zip(cand, base))
                and any(c < b for c, b in zip(cand, base)))

    slot = {}                          # vertex -> (layer row, index)
    for _li, row in layers.items():
        for i, v in enumerate(row):
            slot[v] = (row, i)

    # Where each long edge's two ports actually are, so a chain can be offered
    # the option of standing on one of them. Keyed the same way chain_members
    # keys its columns, and read from port_x rather than the node centre because
    # the port is what the run has to line up with.
    chain_endpoints = {}
    for (cs, ct), path in chains.items():
        if len(path) < 3:
            continue                        # no placeholders, nothing to align
        ends = []
        for a, b in ((path[0], path[1]), (path[-1], path[-2])):
            # `a` is the real node, `b` its neighbouring placeholder. The hop is
            # stored in whichever orientation insert_dummies chose, so find it,
            # then take the end that belongs to `a`.
            e = (a, b) if (a, b) in hops else (b, a)
            end = "s" if e[0] == a else "t"
            if end in port_x.get(e, {}):
                ends.append(port_x[e][end])
        chain_endpoints[chain_key(path[1])] = tuple(ends)

    before = current = score()
    kept = 0

    def attempt(apply, revert):
        """Try one move; keep it only if the audit says it is an improvement."""
        nonlocal current, kept
        apply()
        cand = score()
        if better(cand, current):
            current = cand
            kept += 1
            return True
        revert()
        return False

    # Straightening a chain frees room that lets a port snap, and a snapped port
    # can free room for the next chain, so the two moves unlock each other.
    # Run to a fixpoint — it converges in about three rounds and the whole pass
    # costs well under a second on a fifty-node comparison.
    for _ in range(SIMPLIFY_ROUNDS):
        round_kept = kept

        # Longest chains first: they carry the most bends and are the hardest
        # to follow, so they get first call on whatever room the drawing has.
        for _key, members in sorted(chain_members(x).items(),
                                    key=lambda kv: (-len(kv[1]), kv[0])):
            if len(members) < 2:
                continue
            xs = sorted(x[v] for v in members)
            if xs[-1] - xs[0] < 0.05:
                continue                    # already one column
            saved = {v: x[v] for v in members}

            # Try every x the column already occupies, not just the median.
            # Which one is reachable depends on what else is in those gaps, and
            # the median is often the one blocked: a chain whose placeholders
            # sit at 297/298.5x4/303.5 straightens cleanly at 303.5 and not at
            # all at 298.5.
            candidates = {round(v, 1) for v in xs}
            # Its endpoints are worth a look too — a column standing on one of
            # its own ports turns that end into a straight run.
            for v in chain_endpoints.get(_key, ()):
                candidates.add(round(v, 1))
            # ...and, when the chain is weaving around nodes, none of its own
            # positions is straight. Offer it the clear columns too, taking the
            # middle of each so it stands as far from both flanks as it can.
            lo, hi = X_MIN, X_MAX
            for v in members:
                row, i = slot[v]
                lo = max(lo, _row_limit(row, i, -1, x))
                hi = min(hi, _row_limit(row, i, +1, x))
            if lo <= hi:
                for a, b in free_columns(members, slot, x, (lo, hi)):
                    candidates.add(round((a + b) / 2.0, 1))

            best_target, best_score = None, current
            for target in sorted(candidates):
                for v in members:
                    x[v] = target
                cand = score()
                if better(cand, best_score):
                    best_target, best_score = target, cand
                x.update(saved)
            if best_target is not None:
                for v in members:
                    x[v] = best_target
                current = best_score
                kept += 1
                continue

            # No single column works — some placeholder has nowhere to go. That
            # should not condemn the rest of the chain to stay crooked, so walk
            # it and take whichever members can move toward the median alone.
            target = round(xs[len(xs) // 2], 1)
            for v in sorted(members, key=lambda v: (abs(x[v] - target), v)):
                if abs(x[v] - target) < 0.05:
                    continue
                attempt(lambda _v=v, _t=target: x.__setitem__(_v, _t),
                        lambda _v=v, _o=x[v]: x.__setitem__(_v, _o))

        # Then the ports. Sorted for determinism — these are coordinates.
        for e in sorted(hops):
            ends = port_x.get(e)
            if not ends:
                continue
            for end in ("s", "t"):
                cur = ends.get(end)
                if cur is None:
                    continue
                other = "t" if end == "s" else "s"
                target = ends.get(other, x[e[1] if end == "s" else e[0]])
                # Straightness never buys detachment: a port may only move to
                # somewhere still on its own glyph. Clamping rather than
                # skipping means a hop whose partner is out of reach still gets
                # as straight as the boundary allows.
                lo, hi = port_range(e, end, e[0] if end == "s" else e[1],
                                    x, port_x, anchors, glyphs)
                target = max(lo, min(target, hi))
                if abs(cur - target) < 0.05:
                    continue                # already as aligned as it may get
                attempt(
                    lambda _e=ends, _k=end, _t=target: _e.__setitem__(_k, round(_t, 1)),
                    lambda _e=ends, _k=end, _o=cur: _e.__setitem__(_k, _o))

        if kept == round_kept:
            break                           # a full round changed nothing

    return kept, before, current


def reattach_ports(hops, layer, x, port_x, anchors, glyphs):
    """Pull every boundary port back onto the glyph it belongs to.

    Ports are absolute x, but the node they sit on can still move after they
    are placed: decollide_stubs cascades a row to make room for a placeholder,
    and any real node in that row travels with it while its ports stay put. The
    drift is small each time and silent, and it ends with an edge that visibly
    starts beside its gene instead of on it.

    Clamping is the last word on attachment, so it runs before the bend pass
    rather than after — whatever straightness it costs, simplify_bends is then
    free to win back by other means.
    """
    moved = 0
    groups = defaultdict(list)
    for e in sorted(hops):
        for end in ("s", "t"):
            if end not in port_x.get(e, {}):
                continue
            v = e[0] if end == "s" else e[1]
            if is_dummy(v):
                continue
            lo, hi = port_range(e, end, v, x, port_x, anchors, glyphs)
            if (e, end) in anchors and lo <= port_x[e][end] <= hi:
                continue                # already somewhere legal on its face
            clamped = round(max(lo, min(port_x[e][end], hi)), 1)
            if abs(clamped - port_x[e][end]) > 0.05:
                port_x[e][end] = clamped
                moved += 1
            if (e, end) not in anchors:
                a, b = e
                side = ("bot" if layer[b] >= layer[a] else "top") if end == "s" \
                    else ("top" if layer[a] < layer[b] else "bot")
                groups[(v, side)].append((e, end))

    # Clamping is per port, so several hops that all wanted to be somewhere off
    # to the right land on the identical bound — and two stubs on one x is the
    # coincident ink the whole routing exists to avoid. Where that has happened,
    # respread the boundary; everywhere else leave the arrangement alone, since
    # it is the one decollide_stubs worked out.
    for (v, _side), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        members.sort(key=lambda m: (port_x[m[0]][m[1]], m))
        xs = [port_x[e][end] for e, end in members]
        if all(b - a >= PORT_STEP_MIN - 0.05 for a, b in zip(xs, xs[1:])):
            continue
        step = min(PORT_STEP_MAX,
                   2 * port_half_width(v, glyphs) / (len(members) - 1))
        step = max(step, PORT_STEP_MIN)
        for i, (e, end) in enumerate(members):
            want = round(x[v] + (i - (len(members) - 1) / 2.0) * step, 1)
            if abs(want - port_x[e][end]) > 0.05:
                port_x[e][end] = want
                moved += 1
    return moved


def free_columns(members, slot, x, feasible):
    """x-intervals where this chain could stand as one column, node-free.

    simplify_bends used to try only the x values the chain already occupied,
    which is no help when every one of them is blocked — a chain forced to weave
    around two nodes has no straight position among its own bends. What it needs
    is somewhere else to stand, and the only positions worth testing are the
    ones clear of a real node on *every* layer it crosses.
    """
    lo, hi = feasible
    blocked = []
    for v in members:
        row, _i = slot[v]
        for other in row:
            if is_dummy(other):
                continue                    # placeholders can be pushed aside
            blocked.append((x[other] - REAL_DUMMY_SEP, x[other] + REAL_DUMMY_SEP))
    free, cursor = [], lo
    for b_lo, b_hi in sorted(blocked):
        if b_lo > cursor:
            free.append((cursor, min(b_lo, hi)))
        cursor = max(cursor, b_hi)
        if cursor >= hi:
            break
    if cursor < hi:
        free.append((cursor, hi))
    return [(a, b) for a, b in free if b - a > 0.5]


def materialise(chains, hops, layer, x, y, port_x, lane, lane_y, anchors, glyphs):
    """Stitch each chain's hops into one polyline and collapse collinear runs."""
    routed = {}
    for (s, t), path in chains.items():
        pts = []
        # `path` already runs source → target, feedback edges included, so it
        # is walked as-is. The per-hop port side is decided from the layers of
        # that hop's own endpoints, which is what makes an upward edge leave
        # its source's top and arrive at its target's bottom.
        walk = list(zip(path, path[1:]))
        for a, b in walk:
            e = (a, b) if (a, b) in hops else (b, a)
            a_end = "s" if e[0] == a else "t"
            b_end = "t" if e[1] == b else "s"
            ax = port_x.get(e, {}).get(a_end, x[a])
            bx = port_x.get(e, {}).get(b_end, x[b])
            down = layer[b] >= layer[a]
            ay = _run_y(a, a_end, e, y, down, anchors, False, glyphs)
            by = _run_y(b, b_end, e, y, down, anchors, True, glyphs)
            # A side-face port starts on the outline and reaches its vertical
            # run horizontally, so the polyline gains a leg at each end that
            # uses one.
            head = ([[round(x[a] + anchors[(e, a_end)][0], 1), ay]]
                    if (e, a_end) in anchors else [])
            tail = ([[round(x[b] + anchors[(e, b_end)][0], 1), by]]
                    if (e, b_end) in anchors else [])
            key = lane[e]
            if key is None and abs(ax - bx) <= X_EPS:
                # A straight drop. Both ends share an x by construction, so one
                # of them stands for both.
                pts.extend(head + [[ax, ay], [ax, by]] + tail)
            elif key is None:
                # ...except the hop was only granted a lane-free drop because
                # its ends agreed at routing time, and the bend passes can move
                # a placeholder column afterwards. Drawing [ax, by] regardless
                # is how an edge ends up perfectly straight and attached to
                # nothing — it silently adopts the column's x as its target's.
                # Jog through the midpoint instead: it costs two bends, which
                # is exactly the signal simplify_bends needs to stop doing this.
                my = round((ay + by) / 2.0, 1)
                pts.extend(head + [[ax, ay], [ax, my], [bx, my], [bx, by]] + tail)
            elif key[0] == "flat":
                cy = lane_y[("flat", key[1], key[2])]
                pts.extend(head + [[ax, ay], [ax, cy], [bx, cy], [bx, by]] + tail)
            else:
                cy = lane_y[(key[0], key[1])]
                pts.extend(head + [[ax, ay], [ax, cy], [bx, cy], [bx, by]] + tail)
        pts = _collapse(pts)
        routed[(s, t)] = pts
    return routed


def _collapse(pts):
    """Drop duplicate points and merge consecutive collinear legs.

    A straightened dummy chain arrives here as a run of short verticals sharing
    one x; without this the polyline carries a waypoint per crossed layer and
    the arrowhead angle is computed from a zero-length leg.
    """
    out = []
    for p in pts:
        q = [round(p[0], 1), round(p[1], 1)]
        if out and abs(out[-1][0] - q[0]) < 1e-6 and abs(out[-1][1] - q[1]) < 1e-6:
            continue
        out.append(q)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        same_v = abs(a[0] - b[0]) < 1e-6 and abs(b[0] - c[0]) < 1e-6
        same_h = abs(a[1] - b[1]) < 1e-6 and abs(b[1] - c[1]) < 1e-6
        if same_v or same_h:
            del out[i]
            i = max(1, i - 1)
        else:
            i += 1
    return out


# ── Overlap audit ─────────────────────────────────────────────────────────
# One definition of "these two edges overlap", called both by this script (so
# every run reports the number) and by comparison_guard.py (so a regression
# fails the gate). Keep the two callers on this function rather than letting
# each grow its own notion of overlap.

def _segments(edges):
    """Axis-aligned legs of every polyline, as (orient, perp, lo, hi, edge_index)."""
    segs = []
    for ei, e in enumerate(edges):
        bp = e.get("bp") or []
        for a, b in zip(bp, bp[1:]):
            dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
            if dx <= AXIS_EPS and dy > AXIS_EPS:
                segs.append(("V", a[0], min(a[1], b[1]), max(a[1], b[1]), ei))
            elif dy <= AXIS_EPS and dx > AXIS_EPS:
                segs.append(("H", a[1], min(a[0], b[0]), max(a[0], b[0]), ei))
    return segs


def audit_node_hits(nodes, edges):
    """Edge legs that run across a node glyph they have nothing to do with.

    Defined here rather than in the guard for the same reason as
    audit_overlaps: simplify_bends has to consult it before it keeps a move,
    and a bend-removal pass working to a different notion of "crosses a node"
    than the gate would happily draw a line through a label and pass.

    Returns the set of (source, target, crossed node) triples, so the caller
    can count them and name a few.
    """
    hits = set()
    for e in edges:
        bp = e.get("bp") or []
        for a, b in zip(bp, bp[1:]):
            dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
            x0, x1 = sorted((a[0], b[0]))
            y0, y1 = sorted((a[1], b[1]))
            for n in nodes:
                if n["id"] in (e["s"], e["t"]):
                    continue
                if dx <= AXIS_EPS and abs(n["x"] - a[0]) < NODE_CLEARANCE \
                        and y0 < n["y"] < y1:
                    hits.add((e["s"], e["t"], n["id"]))
                elif dy <= AXIS_EPS and abs(n["y"] - a[1]) < NODE_CLEARANCE \
                        and x0 < n["x"] < x1:
                    hits.add((e["s"], e["t"], n["id"]))
    return hits


def audit_label_overlaps(nodes):
    """Node names drawn on top of each other in one panel.

    The layout reserves for this in sep(), but reservations are made on the
    UNION row and every pass afterwards is free to move a node, so the drawing
    that ships is what has to be measured. Two labels overlap when their boxes
    intersect in both axes — same band and overlapping text width.
    """
    boxes = []
    for n in nodes:
        half = LABEL_HALF.get(n["id"])
        if half is None:
            _lines, half = label_metrics(n["id"], LABEL_SIZE)
        top = n["y"] + LABEL_GLYPH_GAP
        boxes.append((n["id"], n["x"] - half, n["x"] + half,
                      top, top + label_block_height()))
    hits = []
    for i, (ia, l1, r1, t1, b1) in enumerate(boxes):
        for ib, l2, r2, t2, b2 in boxes[i + 1:]:
            if min(r1, r2) - max(l1, l2) > 1.0 and min(b1, b2) - max(t1, t2) > 1.0:
                hits.append(f"{ia} / {ib}")
    return sorted(hits)


def fit_scale_estimate(nodes_xy, edges, panel_h=PANEL_CANVAS_H):
    """The zoom the viewer will settle on, so the threshold below is honest.

    Mirrors unionBounds() + fitScale() in comparison_template.html. Without
    this the audit would measure against a fixed 7 world units, which stops
    being the pick threshold the moment the drawing changes size.
    """
    xs = [p[0] for p in nodes_xy] + [p[0] for e in edges for p in (e.get("bp") or [])]
    ys = [p[1] for p in nodes_xy] + [p[1] for e in edges for p in (e.get("bp") or [])]
    if not xs or not ys:
        return 1.0
    # Labels hang below their nodes and the renderer's unionBounds() reserves
    # for them, so the estimate has to as well or it reads high.
    if nodes_xy:
        ys.append(max(p[1] for p in nodes_xy) + label_block_height())
    if panel_h == PANEL_CANVAS_H:
        return panel_fit(max(xs) - min(xs), max(ys) - min(ys))
    w = (max(xs) - min(xs)) + 2 * FIT_MARGIN
    h = (max(ys) - min(ys)) + 2 * FIT_MARGIN
    avail_w = PANEL_CANVAS_W - 2 - 2 * FIT_PAD
    avail_h = panel_h - 2 * FIT_PAD
    return min(avail_w / max(w, 1.0), avail_h / max(h, 1.0))


def audit_overlaps(nodes, edges, panel_h=PANEL_CANVAS_H):
    """Overlapping / indistinguishable edge-segment pairs in one panel.

    A pair counts only when the two legs share an orientation, belong to
    different edges, and their parallel spans overlap by more than
    MIN_OVERLAP_LEN — legs that merely touch at a corner are not overlapping.

      collinear  perpendicular separation <= AXIS_EPS. Coincident ink; no
                 amount of zooming separates these. Must be zero.
      near       separation below the pick threshold. Split into `near_node`
                 (within NEAR_NODE_RADIUS of an endpoint node — the port fan,
                 which geometry cannot fix and the renderer handles) and
                 `open_field` (anywhere else — a routing bug).
    """
    xy = {n["id"]: (n["x"], n["y"]) for n in nodes}
    scale = fit_scale_estimate(list(xy.values()), edges, panel_h)
    thresh = PICK_THRESHOLD_PX / max(scale, 1e-6)

    segs = _segments(edges)
    collinear = near_node = open_field = 0
    worst = []
    for i, (o1, p1, l1, h1, e1) in enumerate(segs):
        for o2, p2, l2, h2, e2 in segs[i + 1:]:
            if o1 != o2 or e1 == e2:
                continue
            if min(h1, h2) - max(l1, l2) <= MIN_OVERLAP_LEN:
                continue
            dp = abs(p1 - p2)
            if dp >= thresh:
                continue
            mid = (max(l1, l2) + min(h1, h2)) / 2.0
            px, py = (p1, mid) if o1 == "V" else (mid, p1)
            # Fan or routing bug? Decide structurally, not by distance. Two
            # edges sharing an endpoint are converging on it, and the stubs
            # they converge with can run a long way before arriving — a
            # distance test calls those a routing bug, which they are not.
            a, b = edges[e1], edges[e2]
            shares_endpoint = bool({a["s"], a["t"]} & {b["s"], b["t"]})
            near_glyph = any(
                nid in xy and abs(px - xy[nid][0]) < NEAR_NODE_RADIUS
                and abs(py - xy[nid][1]) < NEAR_NODE_RADIUS
                for ei in (e1, e2) for nid in (edges[ei]["s"], edges[ei]["t"]))
            if shares_endpoint or near_glyph:
                near_node += 1
            else:
                open_field += 1
            if dp <= AXIS_EPS:
                collinear += 1
                if len(worst) < 8:
                    worst.append(f"{a['s']}→{a['t']} vs {b['s']}→{b['t']} "
                                 f"{o1} @({px:.0f},{py:.0f}) Δ={dp:.2f}")
    return {
        "segments": len(segs),
        "collinear": collinear,
        "near_node": near_node,
        "open_field": open_field,
        "threshold_world": round(thresh, 2),
        "fit_scale_estimate": round(scale, 3),
        "worst": worst,
    }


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
            # The wrap the layout reserved room for. Emitted rather than
            # recomputed in the renderer, so the drawing cannot break a name
            # somewhere other than where sep() measured it.
            "lb": LABEL_LINES.get(n["id"], [n["id"]]),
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

    # Long edges become chains of per-layer placeholders before ordering, so
    # they take part in crossing reduction and get columns reserved for them.
    vertices, hops, chains = insert_dummies(nodes, edges, layer)
    layers, n_layers, preds, succs = order_layers(vertices, hops, vertices)
    glyphs = build_glyphs(cmp_data, nodes)

    def place(band_width):
        """x, ports and lane geometry for one candidate band width.

        Everything here is cheap and re-runnable — the expensive stub and bend
        passes only start once the band and the label size have settled.
        """
        width = set_x_band(band_width)
        plan_row_seps(layers, n_layers)
        overflow = {}
        x = assign_x(layers, n_layers, preds, succs, overflow)
        # Final straightening, on the coordinates the drawing will actually use.
        settle_chains(layers, x)
        # Lanes first as indices, then size each gap to the demand.
        port_x, anchors = assign_port_offsets(hops, vertices, x, glyphs)
        lane, lane_counts = route_symbolic(hops, vertices, x, port_x)
        # What each gap has to clear, measured from the hops that cross it
        # rather than from the layers wholesale: a gap only needs room for the
        # ends that actually land in it.
        gap_top = defaultdict(lambda: PORT_INSET)
        gap_bot = defaultdict(lambda: PORT_INSET)
        for (a, b) in hops:
            la, lb = vertices[a], vertices[b]
            if la == lb:
                continue
            gi = min(la, lb)
            upper, lower = (a, b) if la < lb else (b, a)
            gap_top[gi] = max(gap_top[gi], port_inset(upper, glyphs, upper is b))
            gap_bot[gi] = max(gap_bot[gi], port_inset(lower, glyphs, lower is b))
        lines = layer_label_lines(layers, n_layers)
        band, lane_y = size_bands(lane_counts, n_layers, gap_top, gap_bot, lines)
        return {
            "x": x, "overflow": overflow, "port_x": port_x, "anchors": anchors,
            "lane": lane, "lane_counts": lane_counts, "band": band,
            "lane_y": lane_y, "width": width,
            # The bottom row's label hangs below its band, and the reader has
            # to be able to read it, so it is part of what must fit.
            "height": (band[n_layers - 1] - Y_TOP
                       + label_block_height(lines[n_layers - 1])),
        }

    def solve_width(height):
        """How wide to draw, for a drawing of this height.

        Two demands, and the band takes whichever is larger. `want` is what the
        widest row needs with nothing compressed — below it, rows get squeezed
        past their own minimum separations, which is what `_fit_row` used to
        spend most of its time doing. `affordable` is the width at which the
        panel stops being height-limited; below THAT, width costs no zoom at
        all, and the router measurably spends it on straighter chains and fewer
        near-coincident runs. A short drawing has little affordable width and is
        governed by `want`; a tall one has room going spare and should take it.
        """
        want = natural_band_width(layers, n_layers) * X_BAND_SLACK
        # Capped at what the rows can actually use. Taking the whole affordable
        # width unconditionally inflated a sparse drawing's band to nearly three
        # times its demand — the rows stay centred and simply do not expand into
        # it, so the only effect was a band figure in the audit that no part of
        # the drawing occupied. Dense graphs, where `want` is the larger term,
        # still get everything affordable allows.
        return max(X_BAND_MIN, min(want, affordable_width(height)))

    # Band width and label size are solved together, because each sets the
    # other: wider labels need a wider band, the band and the height fix the
    # fit, and the fit is what says how large a label must be in world units to
    # reach the reader legible. Both settle in two or three rounds.
    plan_labels(nodes, LABEL_WORLD_MIN)
    geo, rounds = None, 0
    for rounds in range(1, 8):
        geo = place(solve_width(geo["height"] if geo else Y_BOTTOM_MAX))
        fit = max(panel_fit(geo["width"], geo["height"]), 0.01)
        size = max(LABEL_WORLD_MIN, min(LABEL_WORLD_MAX, LABEL_PX_TARGET / fit))
        was_step = CHANNEL_STEP
        step = solve_channel_step(fit)
        if (abs(size - LABEL_SIZE) < 0.2
                and abs(step - was_step) < 0.2
                and abs(solve_width(geo["height"]) - geo["width"]) < 8.0):
            break
        plan_labels(nodes, size)
    else:
        # Not converged. Place once more, so the geometry that ships is the one
        # sep() reserved room for rather than the round before it.
        geo = place(solve_width(geo["height"]))

    x, overflow = geo["x"], geo["overflow"]
    port_x, anchors = geo["port_x"], geo["anchors"]
    lane, lane_counts = geo["lane"], geo["lane_counts"]
    band, lane_y = geo["band"], geo["lane_y"]
    y = {v: band[vertices[v]] for v in vertices}
    nudged = decollide_stubs(hops, vertices, layers, x, y, port_x, lane,
                             lane_y, anchors, glyphs)
    # Separation is settled; now take back the bends it cost, one guarded move
    # at a time, so nothing here can undo what decollide_stubs just achieved.
    reattached = reattach_ports(hops, vertices, x, port_x, anchors, glyphs)
    # Reattachment can put a pinned side-face run back where a routing column
    # already is, and a pinned run is exactly what decollide_stubs has no room
    # to move. Give it one more go at the arrangement reattachment produced,
    # and keep the result only if the drawing actually came out better — an
    # unguarded second pass wanders as often as it converges.
    def snapshot():
        return dict(x), {e: dict(v) for e, v in port_x.items()}

    def restore(sx, sp):
        x.clear(); x.update(sx)
        port_x.clear(); port_x.update(sp)

    def measure():
        return panel_score(cmp_data, nodes, chains, hops, vertices, x, y,
                           port_x, lane, lane_y, anchors, glyphs)

    before_repair, saved = measure(), snapshot()
    if before_repair[0]:
        nudged += decollide_stubs(hops, vertices, layers, x, y, port_x, lane,
                                  lane_y, anchors, glyphs)
        reattached += reattach_ports(hops, vertices, x, port_x, anchors, glyphs)
        after_repair = measure()
        # Strictly fewer coincidences, nothing else worse. Accepting an equal
        # score just reshuffles which panel carries the problem.
        if not (after_repair[0] < before_repair[0]
                and all(c <= b for c, b in zip(after_repair[1:],
                                               before_repair[1:]))):
            restore(*saved)

    straightened, bends_before, bends_after = simplify_bends(
        cmp_data, nodes, chains, hops, vertices, layers, x, y, port_x, lane,
        lane_y, anchors, glyphs)
    routed = materialise(chains, hops, vertices, x, y, port_x, lane, lane_y,
                         anchors, glyphs)

    sp1 = species_payload(cmp_data["sp1"], nodes, x, y, routed)
    sp2 = species_payload(cmp_data["sp2"], nodes, x, y, routed)
    label_style = {
        "size": LABEL_SIZE,
        "lineGap": LABEL_LINE_GAP,
        "glyphGap": LABEL_GLYPH_GAP,
        "block": round(label_block_height(), 2),
    }

    lines = [
        "// Generated by Agent/comparison/hierarchical_layout.py — do not hand-edit,",
        "// and never copy coordinates from an existing comparison report.",
        "// Layout computed once on the union graph so both panels are registered:",
        "// a conserved node or edge sits at the identical position in each canvas.",
        "// LABEL_STYLE is solved with the layout, not chosen by the renderer:",
        "// sep() reserved each row's width for exactly this size and wrap.",
        f"const LABEL_STYLE = {json.dumps(label_style, separators=(',', ':'))};",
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

    ov1 = audit_overlaps(sp1["nodes"], sp1["edges"])
    ov2 = audit_overlaps(sp2["nodes"], sp2["edges"])
    hits = sorted(audit_node_hits(sp1["nodes"], sp1["edges"])
                  | audit_node_hits(sp2["nodes"], sp2["edges"]))
    xs = [v for v in x.values()]
    ys = [v for v in y.values()]
    audit = {
        "n_layers": n_layers,
        # Both the band width and the label size are solved per run, so the
        # numbers a drawing was actually built to are recorded rather than
        # inferred from the constants at the top of this file.
        "x_band": {
            "width": round(X_MAX - X_MIN, 1),
            "natural_demand": round(natural_band_width(layers, n_layers), 1),
            "affordable": round(affordable_width(geo["height"]), 1),
            "solver_rounds": rounds,
        },
        "label": {
            "world_size": LABEL_SIZE,
            "rendered_px": round(LABEL_SIZE * panel_fit(geo["width"],
                                                        geo["height"]), 2),
            "wrapped": sum(1 for v in LABEL_LINES.values() if len(v) > 1),
            # Measured on the drawing that ships, not on the reservation.
            "overlaps": sorted(set(audit_label_overlaps(sp1["nodes"]))
                               | set(audit_label_overlaps(sp2["nodes"]))),
        },
        "layer_bands": {str(li): band[li] for li in range(n_layers)},
        "layers": {str(li): layers[li] for li in range(n_layers)},
        "reversed_edges": sorted(f"{s}||{t}" for s, t in back),
        "union_nodes": len(nodes),
        "union_edges": len(edges),
        "dummy_vertices": sum(1 for v in vertices if is_dummy(v)),
        "stub_nudges": nudged,
        "straightened": straightened,
        "bounds": {"x": [round(min(xs), 1), round(max(xs), 1)],
                   "y": [round(min(ys), 1), round(max(ys), 1)]},
        "lane_counts": {str(k): v for k, v in sorted(lane_counts.items(), key=str)},
        "layer_overflow": {str(k): v for k, v in sorted(overflow.items())},
        "waypoint_histogram": {
            str(k): sum(1 for bp in routed.values() if len(bp) == k)
            for k in sorted({len(bp) for bp in routed.values()})
        },
        # How jagged the drawing is. Overlap is the hard gate; this is the
        # readability one, and it moves in the opposite direction, so it is
        # recorded every run rather than left to be noticed by eye.
        "bends": {
            "total": count_bends(routed),
            "mean": round(count_bends(routed) / max(1, len(routed)), 2),
            "max": max((len(bp) - 2 for bp in routed.values()), default=0),
            "straight_edges": sum(1 for bp in routed.values() if len(bp) <= 2),
            "removed_by_simplify": bends_before[-1] - bends_after[-1],
        },
        # Overlap is audited per panel, not on the union: the union carries
        # edges that never co-exist in one drawing, so auditing it over-reports.
        "overlap": {"sp1": ov1, "sp2": ov2},
        # Whether two adjacent routing lanes can actually be clicked apart at
        # the fit this drawing settles on. CHANNEL_STEP is a world constant and
        # the pick radius is not, so this is a property of the run.
        "lane_pickable": {
            "channel_step": CHANNEL_STEP,
            "threshold_world": max(ov1["threshold_world"], ov2["threshold_world"]),
            "ok": CHANNEL_STEP >= max(ov1["threshold_world"],
                                      ov2["threshold_world"]),
        },
        "node_hits": [f"{s}→{t} over {n}" for s, t, n in hits],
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
    bd = audit["bends"]
    print(f"  bends: {bd['total']} total, {bd['mean']} mean, {bd['max']} worst; "
          f"{bd['straight_edges']} edge(s) straight "
          f"({straightened} move(s) kept, {bd['removed_by_simplify']} bends removed)")
    print(f"  {len(hits)} edge segment(s) cross an unrelated node glyph")
    print(f"  {audit['dummy_vertices']} routing columns; "
          f"bounds x{audit['bounds']['x']} y{audit['bounds']['y']}")
    xb, lb = audit["x_band"], audit["label"]
    print(f"  x band: {xb['width']} wide (wanted {xb['natural_demand']}, "
          f"affordable {xb['affordable']}) in {xb['solver_rounds']} round(s)")
    print(f"  labels: {lb['world_size']} world units -> {lb['rendered_px']} px "
          f"at the panel fit; {lb['wrapped']} wrapped to two lines; "
          f"{len(lb['overlaps'])} overlapping")
    for nm, ov in (("SP1", ov1), ("SP2", ov2)):
        print(f"  {nm} overlap: coincident={ov['collinear']} "
              f"open-field={ov['open_field']} at-node={ov['near_node']} "
              f"(threshold {ov['threshold_world']} units, fit {ov['fit_scale_estimate']})")
    if overflow:
        print(f"  WARNING: {len(overflow)} layer(s) overflowed the x band: {overflow}")
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
