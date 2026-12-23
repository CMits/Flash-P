"""One gene, one node: aliases (``al``) on a network node (BUILDER_AGENT.md §9.1).

Motivation: analysis/ortholog_redundancy — 189 nodes in 60 of 84 paper networks were a second node
for a gene already in the network (pea RMS1 beside Arabidopsis MAX4 and maize ZmCCD8). An alias is
the node itself: its curated edges ground the node's edges (as members ground a composite), and a
test on it maps to the node at the full modifier, not the composite paralog modifier.
"""
import json
from pathlib import Path

import pytest

import builder_tests as bt
import check_network_structure as cns
import evidence_join
import light_io
from schemas.network import NetworkNode

PH = {"id": "Ph", "ty": "P", "src": False}


def _write_net(root: Path, nodes, edges, evidence, curated_pairs, annotations=None) -> Path:
    net = root / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"phenotype": "test", "species": "Pisum sativum", "phenotype_node": "Ph"}
    (net / "network" / "network.json").write_text(
        json.dumps({"metadata": meta, "nodes": nodes, "edges": edges}), encoding="utf-8")
    (net / "data" / "evidence.json").write_text(json.dumps(
        {"metadata": {}, "summary": {"papers": 0, "papers_with_fulltext": 0}, "papers": {},
         "edges": evidence, "perturbations": []}), encoding="utf-8")
    (net / "data" / "curated_edges.json").write_text(json.dumps(
        {"metadata": {}, "nodes": {},
         "edges": [{"eid": f"E{i:03d}", "s": s, "t": t, "x": 1, "d": "10.1111/c"}
                   for i, (s, t) in enumerate(curated_pairs, 1)]}), encoding="utf-8")
    if annotations is not None:
        (net / "network" / "node_annotations.json").write_text(
            json.dumps({"metadata": {}, "annotations": annotations}), encoding="utf-8")
    return net


def _rec(s, t, status, doi="10.1111/x", x=1):
    return {"s": s, "t": t, "x": x, "doi": doi, "verification": status,
            "verification_reason": "" if status == "co-mentioned" else "not co-mentioned"}


def _pea(root, aliases=("MAX4", "ZmCCD8"), curated=None, annotations=None):
    """RMS1 -> SL -> Ph; RMS1 -> SL has no record of its own, only MAX4 -> SL."""
    nodes = [{"id": "RMS1", "ty": "G", "src": True, **({"al": list(aliases)} if aliases else {})},
             {"id": "SL", "ty": "H", "src": False}, PH]
    edges = [{"s": "RMS1", "t": "SL", "x": 1, "d": "10.1111/max4"},
             {"s": "SL", "t": "Ph", "x": -1, "d": "10.1111/sl"}]
    ev = [_rec("MAX4", "SL", "co-mentioned", "10.1111/max4"),
          _rec("SL", "Ph", "co-mentioned", "10.1111/sl", x=-1)]
    pairs = curated if curated is not None else [("RMS1", "Carlactone"), ("MAX4", "SL"),
                                                 ("ZmCCD8", "SL"), ("SL", "Ph")]
    return _write_net(root, nodes, edges, ev, pairs, annotations)


# --------------------------------------------------------------------------- schema and keys
def test_schema_accepts_aliases_and_round_trips_the_short_key():
    n = NetworkNode.model_validate({"id": "RMS1", "ty": "G", "al": ["MAX4", " ZmCCD8 "]})
    assert n.aliases == ["MAX4", "ZmCCD8"]
    assert NetworkNode.model_validate({"id": "RMS1", "ty": "G"}).aliases == []
    assert light_io._NODE["al"] == "aliases"


@pytest.mark.parametrize("bad", [["RMS1"], ["MAX4", "max4"], [""]])
def test_schema_rejects_own_id_duplicates_and_blanks(bad):
    with pytest.raises(ValueError):
        NetworkNode.model_validate({"id": "RMS1", "ty": "G", "al": bad})


def test_schema_rejects_a_name_that_is_both_member_and_alias():
    with pytest.raises(ValueError):
        NetworkNode.model_validate({"id": "SMXL678", "ty": "PC", "mb": ["SMXL6", "SMXL7"], "al": ["smxl6"]})


def test_grounding_sets_put_the_node_first_and_keep_composites():
    nodes = [{"id": "RMS1", "ty": "G", "al": ["MAX4"]},
             {"id": "SMXL678", "ty": "PC", "mb": ["SMXL6", "SMXL7"]},
             {"id": "RMS4", "type": "GENE", "aliases": ["MAX2", "D3"]}]
    assert evidence_join.aliases_of(nodes) == {"RMS1": ["MAX4"], "RMS4": ["MAX2", "D3"]}
    assert evidence_join.grounding_sets(nodes) == {"SMXL678": ["SMXL6", "SMXL7"],
                                                   "RMS1": ["RMS1", "MAX4"], "RMS4": ["RMS4", "MAX2", "D3"]}


# --------------------------------------------------------------------------- structure check 6
def test_check6_grounds_a_node_edge_through_its_alias(tmp_path):
    net = _pea(tmp_path)
    c6 = cns.audit_network(net / "network" / "network.json")["check_6_evidence"]
    assert c6["passed"], c6
    assert c6["composite_matches"] == [{"source": "RMS1", "target": "SL", "via_source": "MAX4",
                                        "via_target": "SL", "status": "co-mentioned"}]


def test_check6_grounds_through_the_alias_even_when_the_direct_record_is_ungrounded(tmp_path):
    """The trim3 bug this guards against: RMS1 -> SL has its own evidence record, but it is
    ungrounded; the same edge is also grounded through the alias MAX4 -> SL, same paper. The
    grounded record must win — match_edge_detail must not stop at the first key it tries."""
    nodes = [{"id": "RMS1", "ty": "G", "src": True, "al": ["MAX4"]},
             {"id": "SL", "ty": "H", "src": False}, PH]
    edges = [{"s": "RMS1", "t": "SL", "x": 1, "d": "10.1111/max4"},
             {"s": "SL", "t": "Ph", "x": -1, "d": "10.1111/sl"}]
    ev = [_rec("RMS1", "SL", "ungrounded", "10.1111/max4"),
          _rec("MAX4", "SL", "co-mentioned", "10.1111/max4"),
          _rec("SL", "Ph", "co-mentioned", "10.1111/sl", x=-1)]
    pairs = [("RMS1", "SL"), ("MAX4", "SL"), ("SL", "Ph")]
    net = _write_net(tmp_path, nodes, edges, ev, pairs)
    c6 = cns.audit_network(net / "network" / "network.json")["check_6_evidence"]
    assert c6["passed"], c6
    assert c6["composite_matches"] == [{"source": "RMS1", "target": "SL", "via_source": "MAX4",
                                        "via_target": "SL", "status": "co-mentioned"}]


def test_check6_without_the_alias_leaves_the_edge_unchecked(tmp_path):
    net = _pea(tmp_path, aliases=())
    c6 = cns.audit_network(net / "network" / "network.json")["check_6_evidence"]
    assert not c6["passed"]
    assert [(e["source"], e["target"]) for e in c6["unchecked"]] == [("RMS1", "SL")]


def test_check6_blocks_an_alias_missing_from_curated_edges(tmp_path):
    net = _pea(tmp_path, curated=[("RMS1", "Carlactone"), ("MAX4", "SL"), ("SL", "Ph")])
    c6 = cns.audit_network(net / "network" / "network.json")["check_6_evidence"]
    assert not c6["passed"]
    assert c6["members_not_curated"] == [{"node": "RMS1", "member": "ZmCCD8"}]


# --------------------------------------------------------------------------- advisory
def test_advisory_lists_an_ortholog_note_naming_another_node_and_shared_full_names(tmp_path):
    nodes = [{"id": "RMS5", "ty": "G", "fn": "RAMOSUS5, carotenoid cleavage dioxygenase 7"},
             {"id": "CCD7", "ty": "G", "fn": "carotenoid cleavage dioxygenase 7"},
             {"id": "SlCCD7", "ty": "G", "fn": "carotenoid cleavage dioxygenase 7"},
             {"id": "OsPME29", "ty": "G", "fn": "pectin methylesterase 29"},
             {"id": "Cellulose", "ty": "M", "fn": "Cellulose"}, PH]
    ann = [{"n": "CCD7", "desc": "ortholog_of: rice ortholog of pea RMS5. carotenoid cleavage dioxygenase 7."},
           {"n": "OsPME29", "desc": "ortholog_of: rice OsPME29; acts: -> Cellulose"}]
    net = _write_net(tmp_path, nodes, [], [], [], ann)
    found = cns.possible_redundant_nodes(nodes, net)
    pairs = {frozenset((f["node"], f["other"])) for f in found}
    assert pairs == {frozenset(("CCD7", "RMS5")), frozenset(("CCD7", "SlCCD7"))}
    assert "same full name" in next(f["why"] for f in found if {"CCD7", "SlCCD7"} == {f["node"], f["other"]})


def test_advisory_ignores_non_gene_nodes_and_gives_nothing_without_annotations(tmp_path):
    nodes = [{"id": "GA", "ty": "H", "fn": "gibberellin"}, {"id": "GA4", "ty": "M", "fn": "gibberellin"}, PH]
    net = _write_net(tmp_path, nodes, [], [], [])
    assert cns.possible_redundant_nodes(nodes, net) == []


def test_advisory_compares_full_names_with_evidenced_species_prefixes(tmp_path):
    nodes = [{"id": "BRC1", "ty": "G", "fn": "BRANCHED1"},
             {"id": "PsBRC1", "ty": "G", "fn": "Pisum sativum BRANCHED1"},
             {"id": "RhBRC1", "ty": "G", "fn": "Rosa hybrida BRANCHED1"},
             {"id": "PsBRC2", "ty": "G", "fn": "Pisum sativum BRANCHED2"},
             {"id": "OsBRC1", "ty": "G", "fn": "Oryza sativa BRANCHED1"}, PH]
    evidence = [{**_rec("PsBRC1", "Ph", "co-mentioned"), "species": "Pisum sativum"},
                {**_rec("RhBRC1", "Ph", "co-mentioned"), "reader": {"species": "Rosa hybrida"}}]
    net = _write_net(tmp_path, nodes, [], evidence, [])
    found = cns.possible_redundant_nodes(nodes, net)
    pairs = {frozenset((row["node"], row["other"])) for row in found}
    assert pairs == {frozenset(("BRC1", "PsBRC1")), frozenset(("BRC1", "RhBRC1"))}


# --------------------------------------------------------------------------- builder_tests mapping
def test_a_test_on_an_alias_is_a_test_on_the_node_at_the_full_modifier():
    net = {"nodes": [{"id": "RMS1", "ty": "G", "al": ["MAX4", "ZmCCD8"]},
                     {"id": "SMXL678", "ty": "PC", "mb": ["SMXL6", "SMXL7", "SMXL8"]},
                     {"id": "Ph", "ty": "P"}]}
    k2n, comp, genes = bt.node_keys(net)
    enc = lambda g, pt: bt.encode({"g": g, "pt": pt}, k2n, comp, genes)[0]   # noqa: E731
    assert enc("max4", "knockout")["m"] == {"RMS1": 0.0}             # not the paralog modifier
    assert enc("zmccd8", "knockout")["m"] == {"RMS1": 0.0}
    assert enc("MAX4 oe", "overexpression")["m"] == {"RMS1": 2.0}
    assert enc("smxl6", "knockout")["m"] == {"SMXL678": 0.997}       # composites unchanged
    assert enc("RMS1", "knockout")["m"] == {"RMS1": 0.0}


def test_a_node_s_own_name_wins_over_another_node_s_alias():
    net = {"nodes": [{"id": "D3", "ty": "G"}, {"id": "RMS4", "ty": "G", "al": ["D3"]}]}
    k2n, _, _ = bt.node_keys(net)
    assert k2n["d3"] == "D3"
