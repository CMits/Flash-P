#!/usr/bin/env python3
"""Re-merge Days_To_Flowering + Node_Of_Flowering_Initiation into Pea_Flowering_Combined.

Supersedes build_merged.py (2026-07-09), which bolted NOFI onto DTF as a
trivial inverse leaf (NOFI = 1/Floral_Transition) before NOFI had its own
literature-built network. NOFI has since been fully built and refined
(2026-07-30, refinement/refined_network.json, 97.87% algebraic accuracy).

Comparison of the two current source networks shows:
  - 26 shared upstream nodes, IDENTICAL type/edges/signs/DOIs in both
    (54 shared edges, zero sign conflicts, zero DOI conflicts).
  - DTF-only: FULA (source gene, activates Floral_Transition) + the
    Days_To_Flowering leaf itself.
  - NOFI-only: FKF1, SOC1A (new upstream genes feeding LATE2/PIM/UNI) +
    the Node_Of_Flowering_Initiation leaf itself.
So this is a true additive union merge, not a lossy bolt-on: every real
edge from both source networks is preserved.

Equation style: NOFI's equations (built 2026-07-30) use the current
canonical form (clamped max(x,0.01) terms + gene_modifier + exogenous
suffix); DTF's algebraic equations (built 2026-07-03) predate that
convention. Shared-node equations use NOFI's style; Floral_Transition is
rebuilt to include FULA (present in DTF, absent from NOFI) in that style.
ODE equations already used the same convention in both sources.

RWR's phenotype-node loader picks the LAST node in network.json whose
type is PHENOTYPE (no metadata field to pin it), while the algebraic/ODE
loaders read metadata.phenotype_node explicitly. To keep all three
methods scoring the same primary phenotype (Days_To_Flowering, matching
the established Pea_Flowering_Combined convention), Days_To_Flowering
must be the last node in the merged node list.
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
DTF = ROOT / "networks" / "Days_To_Flowering"
NOFI = ROOT / "networks" / "Node_Of_Flowering_Initiation"
DST = ROOT / "networks" / "Pea_Flowering_Combined"

DTF_ID = "Days_To_Flowering"
NOFI_ID = "Node_Of_Flowering_Initiation"
FT = "Floral_Transition"

MERGED_PHENOTYPE = "Pea Flowering (Days to Flowering + Node of Flowering Initiation)"
MERGE_NOTE = (
    "Dual-phenotype network: two PHENOTYPE leaves (Days_To_Flowering, "
    "Node_Of_Flowering_Initiation) share 26 upstream nodes/54 edges from "
    "independently literature-built networks (no sign or DOI conflicts). "
    "Days_To_Flowering also carries FULA (source gene); "
    "Node_Of_Flowering_Initiation also carries FKF1 and SOC1A (source-adjacent "
    "genes feeding LATE2/PIM/UNI). Both leaves read out from Floral_Transition "
    "via a -1 inversion edge. check_network_structure.py check-5 (exactly one "
    "PHENOTYPE node) fails by design; this is the documented deviation for a "
    "dual-phenotype net. Days_To_Flowering is the primary phenotype_node for "
    "standard (single-phenotype) validators; Node_Of_Flowering_Initiation is "
    "validated separately (see validation/nofi_leaf/)."
)


def load(p):
    with open(p) as f:
        return json.load(f)


def dump(obj, p):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def patch_meta(meta, total_nodes=None, total_edges=None, total_equations=None):
    meta["phenotype"] = MERGED_PHENOTYPE
    meta["phenotype_node"] = DTF_ID
    meta["phenotype_nodes"] = [DTF_ID, NOFI_ID]
    meta["created"] = "2026-07-30"
    meta["merge_note"] = MERGE_NOTE
    if total_nodes is not None:
        meta["total_nodes"] = total_nodes
    if total_edges is not None:
        meta["total_edges"] = total_edges
    if total_equations is not None:
        meta["total_equations"] = total_equations
    meta.pop("source_nodes", None)
    meta.pop("source_percentage", None)
    return meta


# ============================================================================
# Load sources
# ============================================================================
dtf_net = load(DTF / "network" / "network.json")
nofi_net = load(NOFI / "refinement" / "refined_network.json")
dtf_alg = load(DTF / "network" / "algebraic_equations.json")
nofi_alg = load(NOFI / "refinement" / "refined_equations.json")
dtf_ode = load(DTF / "network" / "ode_equations.json")
nofi_ode = load(NOFI / "network" / "ode_equations.json")
dtf_ann = load(DTF / "network" / "node_annotations.json")
nofi_ann = load(NOFI / "network" / "node_annotations.json")
dtf_pert = load(DTF / "data" / "reconciled_perturbation_dataset.json")

dtf_nodes = {n["id"]: n for n in dtf_net["nodes"]}
nofi_nodes = {n["id"]: n for n in nofi_net["nodes"]}
NEW_NOFI_NODE_IDS = ["FKF1", "SOC1A"]

# ============================================================================
# network.json
# ============================================================================
# Node order matters for rwr_validator.py (picks the LAST PHENOTYPE-type
# node as its phenotype_node). Order: shared core (DTF order, minus the two
# DTF-only nodes) -> NOFI-only genes -> NOFI leaf -> FULA -> DTF leaf (last).
shared_ids = [nid for nid in dtf_nodes if nid not in (DTF_ID, "FULA")]
ordered_ids = shared_ids + NEW_NOFI_NODE_IDS + [NOFI_ID, "FULA", DTF_ID]
assert set(ordered_ids) == set(dtf_nodes) | set(nofi_nodes)
assert ordered_ids[-1] == DTF_ID

merged_nodes = []
for nid in ordered_ids:
    if nid in NEW_NOFI_NODE_IDS or nid == NOFI_ID:
        node = dict(nofi_nodes[nid])
    else:
        node = dict(dtf_nodes[nid])
        if nid == "LATE2":
            node.pop("src", None)  # gains FKF1 inhibitor in the merged net
    merged_nodes.append(node)

dtf_edges = {(e["s"], e["t"]): e for e in dtf_net["edges"]}
nofi_edges = {(e["s"], e["t"]): e for e in nofi_net["edges"]}
nofi_only_keys = [k for k in nofi_edges if k not in dtf_edges]

used_eids = {e["eid"] for e in dtf_net["edges"]}
next_eid_num = max(int(e[1:]) for e in used_eids) + 1
eid_remap = {}
merged_edges = [dict(e) for e in dtf_net["edges"]]
for key in nofi_only_keys:
    e = dict(nofi_edges[key])
    old_eid = e["eid"]
    new_eid = f"E{next_eid_num:03d}"
    next_eid_num += 1
    eid_remap[f"{key[0]}->{key[1]} (was {old_eid})"] = new_eid
    e["eid"] = new_eid
    merged_edges.append(e)

net = {
    "metadata": patch_meta(
        dict(dtf_net["metadata"]),
        total_nodes=len(merged_nodes),
        total_edges=len(merged_edges),
    ),
    "nodes": merged_nodes,
    "edges": merged_edges,
}
dump(net, DST / "network" / "network.json")

# ============================================================================
# algebraic_equations.json  (NOFI style is canonical; add FULA + DTF leaf)
# ============================================================================
dtf_alg_eq = {e["n"]: e for e in dtf_alg["equations"]}
nofi_alg_eq = {e["n"]: e for e in nofi_alg["equations"]}

merged_alg_eq = []
for nid in ordered_ids:
    if nid == FT:
        eq = {
            "n": FT, "ty": "PR", "a": ["VEG1", "PIM", "UNI", "FULA"],
            "inh": ["LF", "Gibberellin"],
            "f": (
                "Floral_Transition = (max(VEG1, 0.01) * max(PIM, 0.01) * "
                "max(UNI, 0.01) * max(FULA, 0.01))^(1/4) * "
                "min(1/max(LF * Gibberellin, 0.1), 10.0) * gene_modifier + exogenous_supply"
            ),
        }
    elif nid in NEW_NOFI_NODE_IDS or nid == NOFI_ID:
        eq = dict(nofi_alg_eq[nid])
    elif nid in ("LATE2", "PIM", "UNI"):
        eq = dict(nofi_alg_eq[nid])  # NOFI carries the superset of inputs
    else:
        eq = dict(nofi_alg_eq.get(nid) or dtf_alg_eq[nid])
    merged_alg_eq.append(eq)

alg = {
    "metadata": patch_meta(dict(dtf_alg["metadata"]), total_equations=len(merged_alg_eq)),
    "equations": merged_alg_eq,
}
dump(alg, DST / "network" / "algebraic_equations.json")

# ============================================================================
# ode_equations.json
# ============================================================================
dtf_ode_eq = {e["node"]: e for e in dtf_ode["equations"]}
nofi_ode_eq = {e["node"]: e for e in nofi_ode["equations"]}

merged_ode_eq = []
for nid in ordered_ids:
    if nid in NEW_NOFI_NODE_IDS or nid == NOFI_ID:
        eq = dict(nofi_ode_eq[nid])
    elif nid in ("LATE2", "PIM", "UNI"):
        eq = dict(nofi_ode_eq[nid])  # NOFI carries the superset of inputs
    elif nid == FT:
        eq = dict(dtf_ode_eq[nid])  # DTF's already includes FULA as activator
    else:
        eq = dict(dtf_ode_eq[nid])
    merged_ode_eq.append(eq)

ode = {
    "metadata": patch_meta(dict(dtf_ode["metadata"])),
    "equations": merged_ode_eq,
}
dump(ode, DST / "network" / "ode_equations.json")

# ============================================================================
# node_annotations.json
# ============================================================================
dtf_ann_map = {a["n"]: a for a in dtf_ann["annotations"]}
nofi_ann_map = {a["n"]: a for a in nofi_ann["annotations"]}

merged_ann = []
for nid in ordered_ids:
    if nid in NEW_NOFI_NODE_IDS or nid == NOFI_ID:
        ann = dict(nofi_ann_map[nid])
    else:
        ann = dict(dtf_ann_map[nid])
        if nid == "LATE2":
            ann.pop("src", None)
    merged_ann.append(ann)

ann_file = {
    "metadata": patch_meta(dict(dtf_ann["metadata"]), total_nodes=len(merged_ann)),
    "annotations": merged_ann,
}
dump(ann_file, DST / "network" / "node_annotations.json")

# ============================================================================
# data/reconciled_perturbation_dataset.json (union; content-identical across
# sources apart from one duplicate test id T050/T052 for the same LATE2 gof
# perturbation -- kept once, as T050, matching the higher-accuracy DTF run)
# ============================================================================
pert = {
    "metadata": patch_meta(dict(dtf_pert["metadata"])),
    "perturbations": dtf_pert["perturbations"],
}
pert["metadata"]["total_tested"] = len(pert["perturbations"])
pert["metadata"]["total_found"] = 52  # union across both source literature reviews
dump(pert, DST / "data" / "reconciled_perturbation_dataset.json")

# ============================================================================
# data/merge_log.json
# ============================================================================
merge_log = {
    "metadata": {
        "flash_p_version": "light-1.0-debiasing",
        "build_variant": "debiasing",
        "phenotype": MERGED_PHENOTYPE,
        "species": "Pisum sativum",
        "created": "2026-07-30",
    },
    "source_networks": [
        {
            "name": "Days_To_Flowering", "phenotype_node": DTF_ID,
            "built": "2026-07-03",
            "nodes": len(dtf_net["nodes"]), "edges": len(dtf_net["edges"]),
            "tests": len(dtf_pert["perturbations"]),
        },
        {
            "name": "Node_Of_Flowering_Initiation", "phenotype_node": NOFI_ID,
            "built": "2026-07-30 (refinement iteration 1)",
            "nodes": len(nofi_net["nodes"]), "edges": len(nofi_net["edges"]),
            "tests": 46,
        },
    ],
    "normalization_map": {},
    "merged_stats": {
        "total_nodes": len(merged_nodes),
        "total_edges": len(merged_edges),
        "shared_nodes": len(shared_ids) - 0,
    },
    "shared_nodes": {
        nid: ["Days_To_Flowering", "Node_Of_Flowering_Initiation"]
        for nid in shared_ids if nid != FT
    } | {FT: ["Days_To_Flowering", "Node_Of_Flowering_Initiation"]},
    "unique_nodes": {
        "Days_To_Flowering": ["FULA", DTF_ID],
        "Node_Of_Flowering_Initiation": NEW_NOFI_NODE_IDS + [NOFI_ID],
    },
    "edge_conflicts": {
        "sign_conflicts": [],
        "doi_conflicts": [],
        "note": "0 conflicts across 54 shared edges (identical sign + DOI in both sources).",
    },
    "eid_remapping": eid_remap,
    "equation_reconciliation": {
        "Floral_Transition": "activators extended to [VEG1, PIM, UNI, FULA] (FULA from DTF); NOFI equation style.",
        "LATE2": "inhibitor FKF1 added (from NOFI); no longer a source node.",
        "PIM": "activators extended to include SOC1A, UNI (from NOFI).",
        "UNI": "activators extended to include SOC1A (from NOFI).",
        "note": "All other shared-node equations restated in NOFI's equation style (clamped terms + gene_modifier + exogenous_supply); no structural change.",
    },
}
dump(merge_log, DST / "data" / "merge_log.json")

print("Wrote merged network:", DST)
print("nodes:", len(merged_nodes), "edges:", len(merged_edges))
print("phenotype leaves:", [n["id"] for n in merged_nodes if n["ty"] == "P"])
print("last node (must be primary phenotype for RWR):", merged_nodes[-1]["id"])
print("eid remap:", json.dumps(eid_remap, indent=2))
