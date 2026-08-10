#!/usr/bin/env python3
"""One-off: assemble the dual-phenotype merged pea flowering network.

Base = Days_To_Flowering (already validated 100% algebraic/RWR). We add
Node_Of_Flowering_Initiation as a second PHENOTYPE leaf hanging off
Floral_Transition via the same -1 inversion edge. Both phenotypes are
structurally identical downstream leaves, so all upstream biology is shared.
"""
import json
from pathlib import Path

ROOT = Path(__file__).parent
SRC = ROOT / "networks" / "Days_To_Flowering"
DST = ROOT / "networks" / "Pea_Flowering_Combined"

NOFI = "Node_Of_Flowering_Initiation"
DTF = "Days_To_Flowering"
FT = "Floral_Transition"
DOI_LEAF = "10.1093/jxb/erp120"

MERGED_PHENO = "Pea Flowering (Days to Flowering + Node of Flowering Initiation)"


def load(p):
    with open(p) as f:
        return json.load(f)


def dump(obj, p):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def patch_meta(meta):
    meta["phenotype"] = MERGED_PHENO
    meta["phenotype_node"] = DTF  # primary readout for standard validators
    meta["phenotype_nodes"] = [DTF, NOFI]
    meta["merge_note"] = (
        "Dual-phenotype network: two PHENOTYPE leaves (Days_To_Flowering, "
        "Node_Of_Flowering_Initiation) share all 25 upstream nodes and both "
        "read out from Floral_Transition via a -1 inversion. Both leaves are "
        "structurally identical, so per-method accuracy is identical for each. "
        "check_network_structure.py check-5 (exactly one PHENOTYPE node) fails "
        "by design; this is the documented deviation for a dual-phenotype net."
    )
    return meta


# ---- network.json ----
net = load(SRC / "network" / "network.json")
patch_meta(net["metadata"])
net["metadata"]["total_nodes"] = 27
net["metadata"]["total_edges"] = 55
net["nodes"].append(
    {"id": NOFI, "ty": "P",
     "fn": "Node of flowering initiation (stem node bearing the first flower)"}
)
net["edges"].append(
    {"s": FT, "t": NOFI, "x": -1, "eid": "E056", "d": DOI_LEAF}
)
dump(net, DST / "network" / "network.json")

# ---- algebraic_equations.json ----
alg = load(SRC / "network" / "algebraic_equations.json")
patch_meta(alg["metadata"])
alg["metadata"]["total_equations"] = 27
alg["equations"].append(
    {"n": NOFI, "ty": "P", "src": False, "a": [], "inh": [FT],
     "f": f"{NOFI} = min(1/max({FT}, 0.1), 10.0)"}
)
dump(alg, DST / "network" / "algebraic_equations.json")

# ---- ode_equations.json ----
ode = load(SRC / "network" / "ode_equations.json")
patch_meta(ode["metadata"])
# keep K/n from the base sweep; validator --sensitivity will re-sweep anyway
ode["equations"].append(
    {"node": NOFI, "activators": [], "inhibitors": [FT],
     "formula": f"{NOFI} = 1.0 * prod(g({FT})) * gene_modifier + exogenous"}
)
dump(ode, DST / "network" / "ode_equations.json")

# ---- node_annotations.json ----
ann = load(SRC / "network" / "node_annotations.json")
patch_meta(ann["metadata"])
ann["metadata"]["total_nodes"] = 27
ann["annotations"].append(
    {"n": NOFI, "fn": "Node of flowering initiation", "ty": "P",
     "desc": "Phenotype: stem node at which the first flower is initiated. "
             "Inversely related to the floral transition rate; lower node = "
             "earlier flowering. Tightly correlated with Days_To_Flowering."}
)
dump(ann, DST / "network" / "node_annotations.json")

print("Wrote merged network:", DST)
print("nodes:", len(net["nodes"]), "edges:", len(net["edges"]))
print("phenotype leaves:", [n["id"] for n in net["nodes"] if n["ty"] == "P"])
