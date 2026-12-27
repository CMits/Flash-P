"""KEGG grounding, task 1: the ``database`` verification status counts as grounded
everywhere grounded is counted (evidence summary, the BUILDER's ``v`` flag, the
evidence join's ranking, structure check 6, export counts, atlas rows)."""

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

import check_network_structure as cns
import evidence_join
import export_supplementary as ex
import light_io
import verify_evidence as ve
from provenance.resolve import CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED
from schemas.evidence import EdgeEvidence, EvidenceSummary


def test_database_constant():
    assert DATABASE == "database"


def test_summarise_counts_database():
    rows = [{"verification": "co-mentioned"}, {"verification": "database"},
            {"verification": "database"}, {"verification": "ungrounded"},
            {"verification": "substituted"}]
    assert ve.summarise(rows) == {"co-mentioned": 1, "substituted": 1, "database": 2,
                                  "ungrounded": 1}
    # the key is always present, so readers can index it on a network with none
    assert ve.summarise([])["database"] == 0


def test_apply_flags_clears_v_for_database(tmp_path):
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    cur = net / "data" / "curated_edges.json"
    cur.write_text(json.dumps({
        "metadata": {"phenotype": "X", "species": "Arabidopsis thaliana"},
        "nodes": {"CHS": "G", "Naringenin_Chalcone": "M"},
        "edges": [{"eid": "E1", "s": "CHS", "t": "Naringenin_Chalcone", "x": 1,
                   "d": "10.1111/cited", "v": "q"}]}))
    rows = [{"eid": "E1", "s": "CHS", "t": "Naringenin_Chalcone", "x": 1,
             "doi": "10.1111/cited", "verification": DATABASE}]
    assert ve.apply_flags(str(net), rows, []) == 0
    edge = light_io.load(str(cur))["edges"][0]
    assert not edge.get("verification")
    assert edge["doi"] == "10.1111/cited"


def test_evidence_schema_accepts_database():
    rec = EdgeEvidence.model_validate({"s": "A", "t": "B", "x": 1, "verification": "database"})
    assert rec.verification == "database"
    summary = EvidenceSummary.model_validate(
        {"edges": {"co-mentioned": 1, "database": 2, "ungrounded": 0}, "perturbations": {}})
    assert summary.edges.database == 2


def test_join_prefers_comentioned_over_database_over_ungrounded():
    assert evidence_join._STATUS_RANK == {CO_MENTIONED: 0, SUBSTITUTED: 1, DATABASE: 2,
                                          UNGROUNDED: 3}
    u = {"doi": "10.1/u", "verification": "ungrounded"}
    d = {"doi": "10.1/d", "verification": "database"}
    s = {"doi": "10.1/s", "verification": "substituted"}
    c = {"doi": "10.1/c", "verification": "co-mentioned"}
    assert evidence_join.pick_record([u, d, c], "") is c
    assert evidence_join.pick_record([u, d], "") is d
    assert evidence_join.pick_record([d, s], "") is s
    assert evidence_join.status_of(d) == DATABASE


# --------------------------------------------------------------------------- check 6
def _write_net(root: Path, nodes, edges, evidence) -> Path:
    net = root / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"phenotype": "test", "species": "synthetic", "phenotype_node": "Ph"}
    (net / "network" / "network.json").write_text(
        json.dumps({"metadata": meta, "nodes": nodes, "edges": edges}), encoding="utf-8")
    (net / "data" / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    return net


def test_check6_database_edge_not_blocking(tmp_path):
    nodes = [{"id": "CHS", "ty": "G", "src": True},
             {"id": "Naringenin_Chalcone", "ty": "M", "src": False},
             {"id": "Ph", "ty": "P", "src": False}]
    edges = [{"s": "CHS", "t": "Naringenin_Chalcone", "x": 1, "d": "10.1111/a"},
             {"s": "Naringenin_Chalcone", "t": "Ph", "x": 1, "d": "10.1111/b"}]
    ev = {"metadata": {}, "summary": {"papers": 0, "papers_with_fulltext": 0}, "papers": {},
          "edges": [{"s": "CHS", "t": "Naringenin_Chalcone", "x": 1, "doi": "10.1111/a",
                     "verification": "database", "verification_reason": "KEGG R01613"},
                    {"s": "Naringenin_Chalcone", "t": "Ph", "x": 1, "doi": "10.1111/b",
                     "verification": "co-mentioned"}],
          "perturbations": [{"id": "T1", "g": "CHS", "pt": "KO", "ed": "down",
                             "doi": "10.1111/c", "verification": "database"}]}
    net = _write_net(tmp_path, nodes, edges, ev)
    c6 = cns.audit_network(net / "network" / "network.json")["check_6_evidence"]
    assert c6["blocking"] == [] and c6["passed"]
    assert c6["counts"] == {CO_MENTIONED: 1, SUBSTITUTED: 0, DATABASE: 1, UNGROUNDED: 0}
    assert c6["grounded"] == 2 and c6["grounded_pct"] == 100.0
    assert c6["ungrounded"] == []
    assert c6["pert_counts"][DATABASE] == 1 and c6["pert_grounded"] == 1
    text = cns.render_report(cns.audit_network(net / "network" / "network.json"))
    assert "EDGES: 2/2 grounded" in text and "database 1" in text
    # the BUILDER cites the reaction from this listing (it never reads evidence.json)
    assert c6["database"] == [{"source": "CHS", "target": "Naringenin_Chalcone",
                               "reason": "KEGG R01613"}]
    assert "1 edge(s) grounded by KEGG reactions" in text
    assert "CHS -> Naringenin_Chalcone: KEGG R01613" in text


# --------------------------------------------------------------------------- export
def _rows(path: Path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def test_export_counts_database(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    edge = cur["edges"][0]
    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    row = next(r for r in ev["edges"] if r.get("eid") == edge["edge_id"])
    row["verification"] = "database"
    ev_path.write_text(json.dumps(ev), encoding="utf-8")

    assert "evidence_database" in ex.FIT_COLUMNS
    fit = ex.fit_columns(net)
    n_db = sum(1 for r in ev["edges"] + ev["perturbations"] if r.get("verification") == "database")
    assert fit["evidence_database"] == n_db >= 1

    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net))
    assert r.returncode == 0 and "Traceback" not in r.stderr, r.stderr
    s1 = _rows(net / "supplementary" / "Table_S1_edges.csv")
    assert any(x["source"] == edge["source"] and x["target"] == edge["target"]
               and x["verification"] == "database" for x in s1)
    summary = _rows(net / "supplementary" / "Fig_Data" / "network_summary.csv")
    assert summary[0]["evidence_database"] == str(n_db)


def test_studio_console_counts_database(net_copy):
    import network_to_studio
    net = net_copy("Bud_Outgrowth_In_Pea")
    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    for r in ev["edges"]:
        r["verification"] = "database"
    ev_path.write_text(json.dumps(ev), encoding="utf-8")
    counts = network_to_studio.network_edge_status_counts(net)
    assert counts[DATABASE] >= 1 and counts[UNGROUNDED] == 0


def test_atlas_exports_database_as_verified(tmp_path):
    from provenance.atlas_out import export_atlas
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    ev = {
        "metadata": {"phenotype": "Anthocyanin", "species": "Arabidopsis thaliana"},
        "summary": {"papers": 1},
        "papers": {"10.1111/a": {"title": "A", "year": 2001, "journal": "J",
                                 "abstract": "x", "oa_status": ""}},
        "edges": [
            {"eid": "E1", "s": "CHS", "t": "Naringenin_Chalcone", "x": 1, "doi": "10.1111/a",
             "verification": "database", "verification_reason": "KEGG R01613"},
            {"eid": "E2", "s": "CHI", "t": "Naringenin", "x": 1, "doi": "10.1111/b",
             "verification": "ungrounded"},
        ],
        "perturbations": [
            {"id": "T1", "g": "CHS", "pt": "knockout", "ed": "decreased",
             "doi": "10.1111/a", "verification": "database"},
        ],
    }
    (net / "data" / "evidence.json").write_text(json.dumps(ev))
    out = export_atlas(str(net), out_dir=str(tmp_path / "atlas"))
    rows = [json.loads(line) for line in
            (tmp_path / "atlas" / "rows.jsonl").read_text().splitlines()]
    edge_rows = {r["source"]: r for r in rows if r["_table"] == "edge"}
    pert = next(r for r in rows if r["_table"] == "perturbation")
    assert set(edge_rows) == {"CHS"}                         # ungrounded CHI not exported
    assert out["excluded"] == {"edges": 1, "perturbations": 0}
    assert edge_rows["CHS"]["verification"] == "database"
    assert edge_rows["CHS"]["cited_doi"] == "10.1111/a"
    # atlas.db keeps its legacy vocabulary; FLASH-P's own column says database
    assert edge_rows["CHS"]["verification_status"] == "verified"
    assert pert["verified"] == 1
    assert pert["verification_status"] == "verified"
    assert pert["verification"] == "database"


# --------------------------------------------------------------------------- Studio page
def test_studio_embed_keeps_database_and_counts_it(tmp_path):
    import network_to_studio as studio
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    (net / "data" / "evidence.json").write_text(json.dumps({
        "summary": {"edges": {"co-mentioned": 1, "database": 2, "ungrounded": 1},
                    "perturbations": {"database": 1}},
        "papers": {},
        "edges": [{"s": "A", "t": "B", "x": 1, "verification": "database"},
                  {"s": "A", "t": "C", "x": 1, "verification": "co-mentioned"}],
        "perturbations": [{"id": "T1", "g": "A", "verification": "database"}]}))
    ev = studio._evidence_inputs(Path(net), {}, {}, with_fulltext=False)
    assert [r["verification"] for r in ev["edges"]] == ["database", "verified"]
    assert [r["verification"] for r in ev["perts"]] == ["database"]
    assert ev["summary"]["edges"] == {"verified": 1, "database": 2, "quarantine": 1}
    assert ev["summary"]["perturbations"] == {"database": 1}


def test_studio_template_labels_and_grounds_database(shared_dir):
    html = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    assert ".evbadge.database" in html                       # own badge style
    assert "database: 'database'" in html                    # label + export name
    assert "['all', 'verified', 'database', 'repaired', 'quarantine']" in html   # filter pill
    assert "evBadge('database')" in html                     # tally chip
    # the grounded tally counts database alongside co-mentioned
    assert "(e.verified || 0) + (p.verified || 0) + (e.database || 0) + (p.database || 0)" in html
