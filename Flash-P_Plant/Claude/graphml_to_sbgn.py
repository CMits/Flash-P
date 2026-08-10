#!/usr/bin/env python3
"""Convert a Flash-P network.graphml into SBGN-ML (Activity Flow) for Newt.

Newt (https://web.newteditor.org/) reads SBGN-ML. A signed regulatory network
(nodes = genes/hormones/metabolites/phenotypes, edges = activation/inhibition)
maps naturally onto the SBGN *Activity Flow* language:
  - every node        -> <glyph class="biological activity">
  - positive edge     -> <arc class="positive influence">
  - negative edge     -> <arc class="negative influence">

The node biological type (GENE, HORMONE, PHENOTYPE, ...) is attached as a
`unit of information` auxiliary glyph so it survives the round-trip and shows
on the activity. A simple longest-path layered layout is computed so the file
opens with a sensible left-to-right cascade (Newt can re-layout at will).
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.dom import minidom

GNS = "http://graphml.graphdrawing.org/xmlns"
SBGN_NS = "http://sbgn.org/libsbgn/0.3"

NODE_W, NODE_H = 130.0, 60.0
COL_GAP, ROW_GAP = 260.0, 110.0


def parse_graphml(path: Path):
    tree = ET.parse(path)
    root = tree.getroot()
    g = root.find(f"{{{GNS}}}graph")
    nodes = {}
    for n in g.findall(f"{{{GNS}}}node"):
        nid = n.get("id")
        data = {d.get("key"): (d.text or "") for d in n.findall(f"{{{GNS}}}data")}
        nodes[nid] = {
            "label": data.get("node_label", nid),
            "type": data.get("node_type", "GENE"),
        }
    edges = []
    for e in g.findall(f"{{{GNS}}}edge"):
        data = {d.get("key"): (d.text or "") for d in e.findall(f"{{{GNS}}}data")}
        edges.append({
            "id": e.get("id"),
            "source": e.get("source"),
            "target": e.get("target"),
            "sign": data.get("edge_sign", "positive").strip().lower(),
        })
    return nodes, edges


def layered_layout(nodes, edges):
    """Longest-path layering from source nodes -> assign (x, y)."""
    succ = {n: [] for n in nodes}
    indeg = {n: 0 for n in nodes}
    for e in edges:
        if e["source"] in nodes and e["target"] in nodes:
            succ[e["source"]].append(e["target"])
            indeg[e["target"]] += 1
    # longest-path layer via Kahn-style relaxation (graph has cycles broken
    # by the builder, but guard anyway with a visited cap)
    layer = {n: 0 for n in nodes}
    from collections import deque
    q = deque([n for n in nodes if indeg[n] == 0])
    seen = {n: 0 for n in nodes}
    order = list(q)
    remaining = dict(indeg)
    while q:
        u = q.popleft()
        for v in succ[u]:
            if layer[u] + 1 > layer[v]:
                layer[v] = layer[u] + 1
            remaining[v] -= 1
            seen[v] += 1
            if remaining[v] <= 0 or seen[v] > len(nodes):
                if v not in order:
                    order.append(v)
                    q.append(v)
    # any node never reached (part of a cycle) -> place after its max predecessor
    for _ in range(len(nodes)):
        for e in edges:
            s, t = e["source"], e["target"]
            if s in layer and t in layer and layer[t] <= layer[s]:
                layer[t] = layer[s] + 1
    # group by layer, assign coordinates
    cols = {}
    for n, l in layer.items():
        cols.setdefault(l, []).append(n)
    pos = {}
    for l, members in cols.items():
        members.sort()
        for i, n in enumerate(members):
            pos[n] = (100.0 + l * COL_GAP, 80.0 + i * ROW_GAP)
    return pos


def sid(nid: str) -> str:
    return "g_" + nid


def build_sbgn(nodes, edges, pos) -> ET.Element:
    ET.register_namespace("", SBGN_NS)
    sbgn = ET.Element(f"{{{SBGN_NS}}}sbgn")
    smap = ET.SubElement(sbgn, f"{{{SBGN_NS}}}map",
                         {"id": "pea_flowering_combined", "language": "activity flow"})
    for nid, info in nodes.items():
        x, y = pos[nid]
        glyph = ET.SubElement(smap, f"{{{SBGN_NS}}}glyph",
                              {"id": sid(nid), "class": "biological activity"})
        label = ET.SubElement(glyph, f"{{{SBGN_NS}}}label")
        label.set("text", info["label"])
        ET.SubElement(glyph, f"{{{SBGN_NS}}}bbox",
                      {"x": f"{x:.1f}", "y": f"{y:.1f}",
                       "w": f"{NODE_W:.1f}", "h": f"{NODE_H:.1f}"})
        # node type as a unit-of-information auxiliary glyph
        uoi = ET.SubElement(glyph, f"{{{SBGN_NS}}}glyph",
                            {"id": sid(nid) + "_uoi", "class": "unit of information"})
        ulabel = ET.SubElement(uoi, f"{{{SBGN_NS}}}label")
        ulabel.set("text", info["type"])
        ET.SubElement(uoi, f"{{{SBGN_NS}}}bbox",
                      {"x": f"{x + 6:.1f}", "y": f"{y - 10:.1f}",
                       "w": f"{NODE_W - 12:.1f}", "h": "18.0"})
    for e in edges:
        s, t = e["source"], e["target"]
        if s not in nodes or t not in nodes:
            continue
        cls = "negative influence" if e["sign"] == "negative" else "positive influence"
        sx, sy = pos[s]
        tx, ty = pos[t]
        arc = ET.SubElement(smap, f"{{{SBGN_NS}}}arc",
                            {"id": "a_" + e["id"], "class": cls,
                             "source": sid(s), "target": sid(t)})
        ET.SubElement(arc, f"{{{SBGN_NS}}}start",
                      {"x": f"{sx + NODE_W:.1f}", "y": f"{sy + NODE_H/2:.1f}"})
        ET.SubElement(arc, f"{{{SBGN_NS}}}end",
                      {"x": f"{tx:.1f}", "y": f"{ty + NODE_H/2:.1f}"})
    return sbgn


def main():
    net_dir = Path(sys.argv[1])
    graphml = net_dir / "network" / "cytoscape" / "network.graphml"
    out = net_dir / "network" / "cytoscape" / "network.sbgn"
    nodes, edges = parse_graphml(graphml)
    pos = layered_layout(nodes, edges)
    sbgn = build_sbgn(nodes, edges, pos)
    raw = ET.tostring(sbgn, encoding="unicode")
    pretty = minidom.parseString(raw).toprettyxml(indent="  ")
    out.write_text(pretty, encoding="utf-8")
    npos = sum(1 for _ in nodes)
    nneg = sum(1 for e in edges if e["sign"] == "negative")
    print(f"Wrote {out}")
    print(f"  glyphs: {npos}  arcs: {len(edges)} (positive {len(edges)-nneg}, negative {nneg})")


if __name__ == "__main__":
    main()
