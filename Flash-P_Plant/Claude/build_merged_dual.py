#!/usr/bin/env python3
"""Merge Days_To_Flowering_Pea + Node_Of_Flowering_Initiation_RFR_PAR
into networks/Pea_Flowering_Dual  (dual-phenotype pea flowering network).

Unlike build_merged_v2.py (which merged two networks that shared an identical
upstream core), these two sources were built independently, with different
node vocabularies and partly different topologies. This script therefore does
a real normalisation + union merge and, on purpose, keeps the two traits'
readout arms SEPARATE so that differential (trait-specific) regulation is
representable rather than collapsed into one cascade.

DIFFERENTIAL ARCHITECTURE
-------------------------
    shared literature core (light / circadian / FT / sugar / GA)
                 |
        +--------+---------------------------+
        |                                    |
  meristem identity  ---> Floral_Transition --> Node_Of_Flowering_Initiation
  (VEG1/PIM/UNI/LF)      (NOFI arm, from NOFI net)          (-1)
        |
        +--> DTF  <-- Gibberellin (+1)          (DTF arm, from DTF net)
             ^
             |
      Node_Appearance_Rate (-1)   <-- Photosynthesis (+1)   [NEW, see below]

Truong & Duthion 1993 (10.1006/anbo.1993.1091) decompose pea flowering as
    time to flowering  ~  node of first flower  /  leaf appearance rate,
and show photoperiod+temperature set the node of first flower while the leaf
appearance rate is set independently (temperature). That decomposition is the
canonical dissociation between exactly these two traits, so the merged model
gets a Node_Appearance_Rate process node that feeds DAYS ONLY: assimilate
supply speeds up organ initiation at the apex (10.7554/eLife.17023), which
shortens the time taken to reach a given flowering node without moving the
node itself. Every other edge in the merged net comes from one of the two
source networks.

NORMALISATION
-------------
The DTF net encodes environment as discrete high/low nodes; the NOFI net uses
one continuous node per variable. The continuous form wins (it is monotone and
it is what both perturbation sets actually test), so DTF's "Low*" edges and
tests are translated by sign/direction flip.
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
DTF_DIR = ROOT / "networks" / "Days_To_Flowering_Pea"
NOFI_DIR = ROOT / "networks" / "Node_Of_Flowering_Initiation_RFR_PAR"
DST = ROOT / "networks" / "Pea_Flowering_Dual"

DTF_ID = "DTF"
NOFI_ID = "Node_Of_Flowering_Initiation"
NAR = "Node_Appearance_Rate"
CREATED = "2026-07-31"
VERSION = {"flash_p_version": "light-1.0-debiasing", "build_variant": "debiasing"}
MERGED_PHENOTYPE = "Pea flowering, dual trait (Days To Flowering + Node Of Flowering Initiation)"

# --- node normalisation -----------------------------------------------------
# DTF node id -> merged id.  Nodes not listed keep their id.
DTF_RENAME = {
    "LongDay": "Long_Day_Photoperiod",
    "LowRFR": "R_FR_Ratio",
    "HighRFR": "R_FR_Ratio",
    "LowPAR": "PAR_Irradiance",
    "HighPAR": "PAR_Irradiance",
    "EC": "EVENING_COMPLEX",
    "GA": "Gibberellin",
}
# DTF ids whose edges/tests describe the LOW end of a now-continuous variable:
# every edge sign flips, every "treatment" becomes a knock-down of the variable.
DTF_INVERTED = {"LowRFR", "LowPAR"}

# NOFI node id -> merged id.  NOFI models cryptochrome as one composite node;
# the DTF net resolves CRY1 and CRY2 with opposite effects on FTB2, so the
# finer resolution wins and NOFI's composite edges are assigned to CRY1
# (the photoperiod / COP1 / FKF1-associated cryptochrome).
NOFI_RENAME = {"CRY": "CRY1"}

# --- edges dropped on merge -------------------------------------------------
# The two sources wire the LATE3 (CDK) / LATE4 (cyclin) module in opposite
# directions off the same paper. Keeping both makes a mutually-activating
# 2-cycle, i.e. PIPELINE_REFERENCE trap 1 (runaway positive feedback). The
# cyclin activates the kinase, so NOFI's LATE4 -> LATE3 is kept and DTF's
# LATE3 -> LATE4 is dropped.
#
# NOFI's PIM -| LF is the same edge as DTF's PIM -| DET once the LF/DET
# (TFL1a/TFL1c) naming is resolved: NOFI annotates its single TFL1 node as
# TFL1c, which IS DTF's DET, and both edges cite the same paper
# (10.1105/tpc.015701). Keeping both wires PIM into two TFL1 nodes at once and
# turns the PIM -| TFL1 -| FAC -> PIM antagonism into a runaway positive loop
# (PIM -> ~47x WT, both phenotype leaves pinned at their bounds). The DTF
# resolution is kept.
DROP_EDGES = {("LATE3", "LATE4"), ("PIM", "LF")}

# --- merged node order (phenotype leaves last; DTF last for RWR's loader) ---
NODE_ORDER = [
    # environment
    "Long_Day_Photoperiod", "R_FR_Ratio", "PAR_Irradiance",
    # light perception / signalling
    "PHYA", "PHYB", "CRY1", "CRY2", "FHY3", "FHY1", "PIF", "HFR1", "COP1", "BBX",
    # circadian clock / photoperiod
    "LHY", "TOC1", "LATE1", "HR", "PPD", "DNE", "SN", "EVENING_COMPLEX",
    "FKF1", "LATE2", "COLA",
    # florigen module
    "LATE3", "LATE4", "FTB2", "FTA1", "FTA2", "FTC", "VEG2", "FAC",
    # meristem identity
    "SOC1A", "VEG1", "PIM", "UNI", "LF", "DET",
    # assimilate / age pathway
    "Photosynthesis", "Sucrose", "TPS1", "T6P", "SNRK1", "IDD8",
    "miR156", "SPL", "miR172", "AP2L",
    # gibberellin
    "GA20OX", "GA3OX", "GA2OX", "Gibberellin", "DELLA",
    # processes + phenotype leaves
    "Floral_Transition", NAR, NOFI_ID, DTF_ID,
]

# --- differential (trait-specific) edges added by the merge ------------------
DIFFERENTIAL_EDGES = [
    # Photosynthate supply drives organ-initiation rate at the apex.
    {"s": "Photosynthesis", "t": NAR, "x": 1, "d": "10.7554/eLife.17023"},
    # days-to-flower = flowering node / node appearance rate: a faster
    # plastochron reaches the same flowering node in fewer days.
    {"s": NAR, "t": DTF_ID, "x": -1, "d": "10.1006/anbo.1993.1091"},
]
NAR_NODE = {
    "id": NAR, "ty": "PR",
    "fn": "Node (leaf) appearance rate / inverse plastochron",
    "src": False,
}
NAR_ANN = {
    "n": NAR, "fn": "Node (leaf) appearance rate / inverse plastochron", "ty": "PR",
    "desc": ("Rate at which successive vegetative nodes are initiated and expand. "
             "Sets how many DAYS are needed to reach a given flowering node, and so "
             "acts on Days_To_Flowering only - the node of first flower is set "
             "independently by the photoperiod/florigen pathway "
             "(Truong & Duthion 1993, 10.1006/anbo.1993.1091)."),
    "src": False,
}

# --- perturbation-encoding harmonisation ------------------------------------
# DTF T015 encoded the ppd single mutant as modifier 0.997 (a magnitude hack to
# force "unchanged"); NOFI T018 encodes the same genotype as a clean knockout.
# A merged model must represent one genotype one way -> use the literal KO and
# let the two readout arms differ. (DTF T015 already failed in the source run.)
HARMONISE = {("DTF", "T015"): {"m": {"PPD": 0.0}}}


def load(p):
    with open(p) as f:
        return json.load(f)


def dump(obj, p):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def meta(extra=None, **kw):
    m = dict(VERSION)
    m.update({"phenotype": MERGED_PHENOTYPE, "species": "Pisum sativum", "created": CREATED})
    m.update(kw)
    if extra:
        m.update(extra)
    return m


# ============================================================================
# 1. load sources
# ============================================================================
dtf_net = load(DTF_DIR / "network" / "network.json")
nofi_net = load(NOFI_DIR / "network" / "network.json")
dtf_ann = load(DTF_DIR / "network" / "node_annotations.json")
nofi_ann = load(NOFI_DIR / "network" / "node_annotations.json")
dtf_pert = load(DTF_DIR / "data" / "reconciled_perturbation_dataset.json")
nofi_pert = load(NOFI_DIR / "data" / "reconciled_perturbation_dataset.json")

dtf_map = {n: DTF_RENAME.get(n, n) for n in (x["id"] for x in dtf_net["nodes"])}
nofi_map = {n: NOFI_RENAME.get(n, n) for n in (x["id"] for x in nofi_net["nodes"])}

# ============================================================================
# 2. nodes
# ============================================================================
nodes = {}
node_sources = {}


def add_node(raw, src_net, rename):
    nid = rename[raw["id"]]
    node_sources.setdefault(nid, []).append(src_net)
    if nid in nodes:
        return
    n = dict(raw)
    n["id"] = nid
    nodes[nid] = n


for n in nofi_net["nodes"]:          # NOFI first: its ids/annotations are canonical
    add_node(n, "NOFI", nofi_map)
for n in dtf_net["nodes"]:
    add_node(n, "DTF", dtf_map)
nodes[NAR] = dict(NAR_NODE)
node_sources[NAR] = ["merge"]

# NOFI mislabels LF as TFL1c; the DTF net resolves LF (TFL1a) and DET (TFL1c)
# as separate genes and LF's edges match TFL1a in both. Use the DTF full name.
nodes["LF"]["fn"] = "LATE FLOWERING (TFL1a)"
# NOFI's composite CRY collapsed onto CRY1.
nodes["CRY1"]["fn"] = "Cryptochrome 1 (CRY1; carries NOFI's composite CRY edges)"

assert set(nodes) == set(NODE_ORDER), (set(nodes) ^ set(NODE_ORDER))
merged_nodes = [nodes[n] for n in NODE_ORDER]

# ============================================================================
# 3. edges  (translate -> union -> conflict check)
# ============================================================================
def translate(edges, rename, inverted, tag):
    out = []
    for e in edges:
        s, t = e["s"], e["t"]
        x = int(e["x"])
        if s in inverted:
            x = -x
        if t in inverted:                      # (no such edge exists, kept for safety)
            x = -x
        out.append({"s": rename[s], "t": rename[t], "x": x, "d": e["d"], "_src": tag})
    return out


translated = translate(nofi_net["edges"], nofi_map, set(), "NOFI") + \
             translate(dtf_net["edges"], dtf_map, DTF_INVERTED, "DTF")

edges = {}
sign_conflicts = []
shared_edges = []
dropped = []
for e in translated:
    key = (e["s"], e["t"])
    if key[0] == key[1]:
        continue
    if key in DROP_EDGES:
        dropped.append(f"{key[0]}->{key[1]} ({e['x']:+d}) [{e['_src']}]")
        continue
    if key not in edges:
        edges[key] = e
        continue
    prev = edges[key]
    if prev["x"] != e["x"]:
        sign_conflicts.append({
            "edge": f"{key[0]}->{key[1]}",
            "NOFI_sign": prev["x"] if prev["_src"] == "NOFI" else e["x"],
            "DTF_sign": prev["x"] if prev["_src"] == "DTF" else e["x"],
            "resolution": "kept NOFI sign (listed first); equal DOI count",
        })
    else:
        if prev["_src"] != e["_src"]:
            shared_edges.append(f"{key[0]}->{key[1]}")
        if prev["d"] != e["d"]:
            prev["d_alt"] = e["d"]

for e in DIFFERENTIAL_EDGES:
    edges[(e["s"], e["t"])] = {**e, "_src": "merge"}

# direction conflicts: the same pair of nodes wired both ways by the two sources
direction_conflicts = []
for (s, t) in list(edges):
    if (t, s) in edges and edges[(s, t)]["_src"] != edges[(t, s)]["_src"]:
        pair = tuple(sorted((s, t)))
        if pair not in [d["pair"] for d in direction_conflicts]:
            direction_conflicts.append({
                "pair": pair,
                "DTF_edge": None, "NOFI_edge": None,
            })
for d in direction_conflicts:
    a, b = d["pair"]
    for (s, t) in ((a, b), (b, a)):
        e = edges[(s, t)]
        d[f"{e['_src']}_edge"] = f"{s}->{t} ({e['x']:+d})"
    d["pair"] = f"{a} / {b}"
    d["resolution"] = "both directions kept (mutually stabilising module)"

direction_conflicts.append({
    "pair": "LATE3 / LATE4",
    "DTF_edge": "LATE3->LATE4 (+1)  [10.1104/pp.19.01173]",
    "NOFI_edge": "LATE4->LATE3 (+1)  [10.1104/pp.19.01173]",
    "resolution": "kept LATE4 -> LATE3 (cyclin activates the CDK); dropped LATE3 -> LATE4. "
                  "Keeping both would create a mutually-activating 2-cycle "
                  "(PIPELINE_REFERENCE trap 1, runaway positive feedback).",
})

# order edges by NODE_ORDER of the target, then source, and assign fresh eids
rank = {n: i for i, n in enumerate(NODE_ORDER)}
merged_edges = []
for i, key in enumerate(sorted(edges, key=lambda k: (rank[k[1]], rank[k[0]])), start=1):
    e = edges[key]
    rec = {"s": e["s"], "t": e["t"], "x": e["x"], "eid": f"E{i:03d}", "d": e["d"]}
    merged_edges.append(rec)

incoming = {n: {"a": [], "inh": []} for n in NODE_ORDER}
for e in merged_edges:
    incoming[e["t"]]["a" if e["x"] > 0 else "inh"].append(e["s"])
for n in merged_nodes:
    deg = incoming[n["id"]]
    n["src"] = not (deg["a"] or deg["inh"])

orphans = [n for n in NODE_ORDER
           if not incoming[n]["a"] and not incoming[n]["inh"]
           and not any(e["s"] == n for e in merged_edges)]
assert not orphans, orphans

dump({
    "metadata": meta(phenotype_node=DTF_ID,
                     phenotype_nodes=[DTF_ID, NOFI_ID],
                     total_nodes=len(merged_nodes), total_edges=len(merged_edges),
                     source_nodes=sum(1 for n in merged_nodes if n["src"])),
    "nodes": merged_nodes,
    "edges": merged_edges,
}, DST / "network" / "network.json")

# ============================================================================
# 4. equations (rebuilt from the merged topology, canonical Light formulas)
# ============================================================================
def algebraic(node):
    nid, ty = node["id"], node["ty"]
    a, inh = incoming[nid]["a"], incoming[nid]["inh"]
    if not a and not inh:
        f = f"{nid} = gene_modifier + exogenous_supply"
    else:
        if a:
            terms = " * ".join(f"max({x}, 0.01)" for x in a)
            act = f"({terms})^(1/{len(a)})" if len(a) > 1 else terms
        else:
            act = "1.0"
        part = [act]
        if inh:
            part.append(f"min(1/max({' * '.join(inh)}, 0.1), 10.0)")
        part.append("gene_modifier")
        f = f"{nid} = " + " * ".join(part) + " + exogenous_supply"
    return {"n": nid, "ty": ty, "src": node["src"], "a": a, "inh": inh, "f": f}


def ode(node):
    nid = node["id"]
    a, inh = incoming[nid]["a"], incoming[nid]["inh"]
    if not a and not inh:
        f = f"{nid} = 1.0 * 1.0 * gene_modifier + exogenous"
    else:
        act = f"prod(f({', '.join(a)}))" if a else "1.0"
        ihb = f"prod(g({', '.join(inh)}))" if inh else "1.0"
        f = f"{nid} = {act} * {ihb} * gene_modifier + exogenous"
    return {"node": nid, "activators": a, "inhibitors": inh, "formula": f}


dump({
    "metadata": meta(phenotype_node=DTF_ID, total_equations=len(merged_nodes)),
    "parameters": {"epsilon": 0.1, "K": 10.0, "activator_floor": 0.01, "damping": 0.7,
                   "direction_threshold": 0.05, "max_iterations": 100,
                   "convergence_tolerance": 0.0001},
    "equations": [algebraic(n) for n in merged_nodes],
}, DST / "network" / "algebraic_equations.json")

dump({
    "metadata": {"method": "ODE_Hill", "K": 1.0, "n": 2,
                 "hill_activation_formula": "f(x) = x^2 * (1.0^2 + 1) / (1.0^2 + x^2)",
                 "hill_inhibition_formula": "g(x) = (1.0^2 + 1) / (1.0^2 + x^2)",
                 "ode_dynamics": "dx/dt = production - x; at steady state x = production",
                 "dt": 0.1, "max_time": 50.0, "convergence_tolerance": 0.0001,
                 "direction_threshold": 0.05},
    "equations": [ode(n) for n in merged_nodes],
}, DST / "network" / "ode_equations.json")

# ============================================================================
# 5. node annotations
# ============================================================================
ann = {a["n"]: a for a in nofi_ann["annotations"]}
ann = {nofi_map[k]: {**v, "n": nofi_map[k]} for k, v in ann.items()}
for a in dtf_ann["annotations"]:
    nid = dtf_map[a["n"]]
    if nid not in ann:
        ann[nid] = {**a, "n": nid}
ann[NAR] = dict(NAR_ANN)
ann["LF"]["fn"] = nodes["LF"]["fn"]
ann["CRY1"]["fn"] = nodes["CRY1"]["fn"]
for nid in NODE_ORDER:
    ann[nid]["src"] = nodes[nid]["src"]
    ann[nid]["ty"] = nodes[nid]["ty"]
dump({"metadata": meta(total_nodes=len(NODE_ORDER)),
      "annotations": [ann[n] for n in NODE_ORDER]},
     DST / "network" / "node_annotations.json")

# ============================================================================
# 6. accumulated perturbation tests (each test keeps its own phenotype leaf)
# ============================================================================
def remap_test(t, rename, inverted, prefix, phenotype):
    t = dict(t)
    t["id"] = f"{prefix}_{t['id']}"
    m, exo, ng = dict(t.get("m") or {}), dict(t.get("exo") or {}), list(t.get("ng") or [])
    new_m, new_exo, new_ng = {}, {}, []
    for k, v in m.items():
        # a knock-down of a "Low*" node means MORE of the continuous variable
        new_m[rename[k]] = (2.0 if v == 0.5 else 0.0 if v == 0.0 else v) if k in inverted else v
    for k, v in exo.items():
        if k in inverted:
            new_m[rename[k]] = 0.5          # "low R:FR / low PAR treatment" = variable down
        else:
            new_exo[rename[k]] = v
    for g in ng:
        if rename[g] not in new_ng:
            new_ng.append(rename[g])
    t["m"], t["exo"], t["ng"] = new_m, new_exo, new_ng
    t["phenotype_node"] = phenotype
    patch = HARMONISE.get((prefix, t["id"].split("_", 1)[1]))
    if patch:
        t.update(patch)
    return t


merged_tests = [remap_test(t, dtf_map, DTF_INVERTED, "DTF", DTF_ID)
                for t in dtf_pert["perturbations"]]
merged_tests += [remap_test(t, nofi_map, set(), "NOFI", NOFI_ID)
                 for t in nofi_pert["perturbations"]]

for t in merged_tests:                                  # every node must exist
    for k in list(t["m"]) + list(t["exo"]) + t["ng"]:
        assert k in nodes, (t["id"], k)

dump({
    "metadata": meta(phenotype_node=DTF_ID, phenotype_nodes=[DTF_ID, NOFI_ID],
                     total_tested=len(merged_tests),
                     total_found=len(dtf_pert["perturbations"]) + nofi_pert["metadata"]["total_found"],
                     note="Each test carries its own phenotype_node; DTF_* score the "
                          "Days_To_Flowering leaf, NOFI_* the Node_Of_Flowering_Initiation leaf."),
    "perturbations": merged_tests,
}, DST / "data" / "reconciled_perturbation_dataset.json")

# ============================================================================
# 7. pleiotropic / differential test set
# ============================================================================
def sig(t):
    """genotype signature: which nodes are modified, and how"""
    return (tuple(sorted(t["m"].items())), tuple(sorted(t["exo"].items())), t.get("cb", "WT"))


dtf_by_sig, nofi_by_sig = {}, {}
for t in merged_tests:
    (dtf_by_sig if t["id"].startswith("DTF_") else nofi_by_sig).setdefault(sig(t), t)

pleio, differential = [], []
n = 0
for s, d in dtf_by_sig.items():
    o = nofi_by_sig.get(s)
    if not o:
        continue
    n += 1
    same = d["ed"] == o["ed"]
    rec = {
        "test_id": f"PLEIO_{n:03d}",
        "gene": d["g"],
        "perturbation_type": d["pt"],
        "gene_modifiers": d["m"],
        "exogenous_supply": d["exo"],
        "comparison_baseline": d.get("cb", "WT"),
        "expected_outcomes": [
            {"phenotype_node": DTF_ID, "expected_direction": d["ed"], "source_test": d["id"]},
            {"phenotype_node": NOFI_ID, "expected_direction": o["ed"], "source_test": o["id"]},
        ],
        "concordant": same,
        "source_network": "both",
    }
    pleio.append(rec)
    if not same:
        differential.append(rec)

# genotypes tested against one trait only == the merge's differential coverage gaps
dtf_only = [t["id"] for s, t in dtf_by_sig.items() if s not in nofi_by_sig]
nofi_only = [t["id"] for s, t in nofi_by_sig.items() if s not in dtf_by_sig]

dump({
    "metadata": meta(network_type="merged_pleiotropic",
                     description="Genotypes for which BOTH pea flowering traits have a "
                                 "literature-reported direction. 'concordant': the two "
                                 "traits move the same way (both later / both earlier); "
                                 "discordant entries are candidate differential regulators.",
                     total_pleiotropic_tests=len(pleio),
                     total_outcome_pairs=2 * len(pleio),
                     discordant=len(differential)),
    "pleiotropic_tests": pleio,
    "single_trait_only": {"DTF_only": dtf_only, "NOFI_only": nofi_only},
}, DST / "data" / "pleiotropic_perturbation_dataset.json")

# ============================================================================
# 8. merge log
# ============================================================================
shared = sorted(n for n, s in node_sources.items() if len(set(s)) > 1)
dtf_only_nodes = sorted(n for n, s in node_sources.items() if set(s) == {"DTF"})
nofi_only_nodes = sorted(n for n, s in node_sources.items() if set(s) == {"NOFI"})

dump({
    "metadata": meta(),
    "source_networks": [
        {"name": "Days_To_Flowering_Pea", "phenotype_node": DTF_ID,
         "nodes": len(dtf_net["nodes"]), "edges": len(dtf_net["edges"]),
         "tests": len(dtf_pert["perturbations"])},
        {"name": "Node_Of_Flowering_Initiation_RFR_PAR", "phenotype_node": NOFI_ID,
         "nodes": len(nofi_net["nodes"]), "edges": len(nofi_net["edges"]),
         "tests": len(nofi_pert["perturbations"])},
    ],
    "normalization_map": {
        **{f"DTF:{k}": v for k, v in DTF_RENAME.items()},
        **{f"NOFI:{k}": v for k, v in NOFI_RENAME.items()},
    },
    "normalization_notes": {
        "environment": "DTF's discrete high/low environment nodes were folded onto NOFI's "
                       "continuous variables (Long_Day_Photoperiod, R_FR_Ratio, "
                       "PAR_Irradiance). Every edge out of LowRFR/LowPAR had its sign "
                       "flipped; every 'low' treatment test became a knock-down (0.5) of "
                       "the continuous node - the encoding the NOFI test set already used.",
        "CRY": "NOFI's composite CRY node was assigned to CRY1. The DTF net resolves CRY1 "
               "and CRY2 with OPPOSITE effects on FTB2, so the finer resolution wins.",
        "LF": "NOFI annotated LF as TFL1c; its edges are TFL1a's and the DTF net carries "
              "TFL1c separately as DET. Full name corrected to LATE FLOWERING (TFL1a).",
        "EC": "DTF's EC == NOFI's EVENING_COMPLEX (same members, same targets).",
        "GA": "DTF's GA == NOFI's Gibberellin.",
    },
    "merged_stats": {
        "total_nodes": len(merged_nodes), "total_edges": len(merged_edges),
        "shared_nodes": len(shared), "shared_edges": len(set(shared_edges)),
        "edges_added_by_merge": len(DIFFERENTIAL_EDGES),
    },
    "shared_nodes": {n: ["Days_To_Flowering_Pea", "Node_Of_Flowering_Initiation_RFR_PAR"]
                     for n in shared},
    "unique_nodes": {"Days_To_Flowering_Pea": dtf_only_nodes,
                     "Node_Of_Flowering_Initiation_RFR_PAR": nofi_only_nodes},
    "edge_conflicts": {
        "sign_conflicts": sign_conflicts,
        "direction_conflicts": direction_conflicts,
        "dropped_edges": dropped,
        "dropped_edge_rationale": {
            "LATE3->LATE4": "duplicate of NOFI's LATE4 -> LATE3 with the direction reversed "
                            "(same DOI). The cyclin (LATE4) activates the CDK (LATE3), so "
                            "NOFI's direction is kept; holding both would make a "
                            "mutually-activating 2-cycle.",
            "PIM->LF": "duplicate of DTF's PIM -| DET once TFL1a/TFL1c is resolved: NOFI "
                       "annotates its single TFL1 node as TFL1c, which is DTF's DET, and "
                       "both edges cite 10.1105/tpc.015701. Holding both wires PIM into two "
                       "TFL1 nodes and turns PIM -| TFL1 -| FAC -> PIM into a runaway "
                       "positive loop (PIM reaches ~47x WT and both leaves pin at their "
                       "bounds). Accuracy is identical with it dropped.",
        },
    },
    "differential_architecture": {
        "shared_hub": "Floral_Transition (VEG1, PIM, UNI, DELLA; inhibited by LF)",
        "NOFI_arm": f"Floral_Transition -| {NOFI_ID}",
        "DTF_arm": f"PIM/VEG1/UNI/VEG2 -| {DTF_ID}; LF, Gibberellin -> {DTF_ID}; "
                   f"{NAR} -| {DTF_ID}",
        "added_nodes": [NAR],
        "added_edges": [f"{e['s']} -> {e['t']} ({e['x']:+d}) [{e['d']}]"
                        for e in DIFFERENTIAL_EDGES],
        "rationale": "Truong & Duthion 1993 (10.1006/anbo.1993.1091): time of flowering in "
                     "pea is node-of-first-flower divided by leaf appearance rate, and the "
                     "two are set by different inputs. The merged model therefore keeps two "
                     "independent readout arms instead of making one trait a function of the "
                     "other, and gives DAYS - but not NODE - a node-appearance-rate input "
                     "fed by assimilate supply (10.7554/eLife.17023).",
        "deliberate_deviations": [
            "check_network_structure.py check-5 (exactly one PHENOTYPE node) fails by "
            "design: this is a dual-phenotype network.",
            "metadata.phenotype_node = DTF for single-phenotype tooling; every test in "
            "reconciled_perturbation_dataset.json carries its own phenotype_node.",
        ],
    },
    "test_harmonisation": [
        {"test": "DTF_T015 (ppd single mutant)",
         "was": "gene_modifiers {PPD: 0.997} (magnitude hack to force 'unchanged')",
         "now": "gene_modifiers {PPD: 0.0}",
         "why": "NOFI_T018 encodes the same genotype as a clean knockout; a merged model "
                "must represent one genotype one way, and 0.997 encodes the expected "
                "ANSWER (no change) rather than the genotype. Cost: DTF_T015 passes in the "
                "source network and fails in the merged one - the ppd mutant is a real "
                "days/node dissociation the shared evening-complex core cannot yet "
                "produce. See validation/failure_analysis.json."},
    ],
    "cross_trait_test_conflicts": [
        {"genotype": d["gene_modifiers"], "gene": d["gene"],
         "DTF_expected": d["expected_outcomes"][0]["expected_direction"],
         "NOFI_expected": d["expected_outcomes"][1]["expected_direction"],
         "tests": [o["source_test"] for o in d["expected_outcomes"]]}
        for d in differential
    ],
}, DST / "data" / "merge_log.json")

print(f"merged network -> {DST}")
print(f"  nodes {len(merged_nodes)}  edges {len(merged_edges)}  "
      f"(shared nodes {len(shared)}, shared edges {len(set(shared_edges))})")
print(f"  DTF-only nodes : {dtf_only_nodes}")
print(f"  NOFI-only nodes: {nofi_only_nodes}")
print(f"  sign conflicts : {sign_conflicts}")
print(f"  dir  conflicts : {direction_conflicts}")
print(f"  tests {len(merged_tests)}  pleiotropic {len(pleio)}  discordant {len(differential)}")
for d in differential:
    print("   DISCORDANT", d["gene"], d["gene_modifiers"], d["exogenous_supply"],
          [(o['phenotype_node'], o['expected_direction']) for o in d['expected_outcomes']])
