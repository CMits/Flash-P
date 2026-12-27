"""check_network_structure check 5 on a merged network with several trait nodes."""
import json
import subprocess
import sys
from pathlib import Path

import merge_networks as mg
from merge_fixture import make_net

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "Agent" / "shared" / "check_network_structure.py"
P = lambda t: {"id": t, "ty": "P"}
G = lambda i: {"id": i, "ty": "G"}


def _merged(tmp_path):
    def test(g):
        return {"id": "T001", "g": g, "pt": "ko", "ed": "dn", "ng": [g], "m": {g: 0.0},
                "exo": {}, "cb": "WT", "rt": "em", "d": "10.1/x", "sp": "Oryza sativa"}
    edge = lambda t: {"eid": "E1", "s": "A", "t": t, "x": 1, "d": "10.1/a"}
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [edge("Tiller_Number")], [test("A")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("A"), P("Plant_Height")],
                  [edge("Plant_Height")], [test("A")])
    merged = tmp_path / "merged"
    (merged / "data").mkdir(parents=True)
    (merged / "data" / "name_map.json").write_text(json.dumps(
        {"networks": {"TN": "TN_run", "PH": "PH_run"}, "rename": {"TN": {}, "PH": {}},
         "decisions": []}))
    mg.merge(merged, [tn, ph])
    return merged


def _check5(merged):
    # --json is not offered; read the rendered report via the module instead of the CLI text
    sys.path.insert(0, str(ROOT / "Agent" / "shared"))
    import check_network_structure as cns
    return cns.audit_network(merged / "network" / "network.json", merged)["check_5_phenotype"]


def test_structure_check_multi_trait(tmp_path):
    merged = _merged(tmp_path)
    c5 = _check5(merged)
    assert c5["passed"], c5
    # and through the CLI: check 5 is not reported as failing
    out = subprocess.run([sys.executable, str(CHECK), str(merged), "--dry-run"],
                         capture_output=True, text=True, cwd=ROOT).stdout
    assert "Multiple PHENOTYPE-typed nodes" not in out


def test_structure_check_unlisted_third_trait_fails(tmp_path):
    merged = _merged(tmp_path)
    path = merged / "network" / "network.json"
    net = json.loads(path.read_text())
    net["nodes"].append({"id": "Grain_Weight", "ty": "P", "fn": "Grain_Weight", "src": False})
    path.write_text(json.dumps(net))
    c5 = _check5(merged)
    assert not c5["passed"]
    assert any("Grain_Weight" in i for i in c5["issues"])


def test_single_trait_network_with_two_traits_still_fails(tmp_path):
    """Without a phenotype_nodes list, two PHENOTYPE nodes remain an error."""
    merged = _merged(tmp_path)
    path = merged / "network" / "network.json"
    net = json.loads(path.read_text())
    del net["metadata"]["phenotype_nodes"]
    path.write_text(json.dumps(net))
    c5 = _check5(merged)
    assert not c5["passed"] and "Multiple" in c5["issues"][0]


def _report(merged):
    sys.path.insert(0, str(ROOT / "Agent" / "shared"))
    import check_network_structure as cns
    return cns.audit_network(merged / "network" / "network.json", merged)


def _add(merged, nodes=(), edges=()):
    path = merged / "network" / "network.json"
    net = json.loads(path.read_text())
    net["nodes"] += list(nodes)
    net["edges"] += list(edges)
    path.write_text(json.dumps(net))


def test_connectivity_counts_every_trait(tmp_path):
    merged = _merged(tmp_path)
    # B feeds only the second trait, Plant_Height
    _add(merged, [{"id": "B", "ty": "G", "fn": "B", "src": True}],
         [{"eid": "M9", "s": "B", "t": "Plant_Height", "x": 1, "d": "10.1/a"}])
    r = _report(merged)
    assert r["check_1_connectivity"]["passed"], r["check_1_connectivity"]
    assert r["check_1_connectivity"]["floating_edges"] == []
    assert r["check_9_direct_edges"]["passed"]


def test_listed_trait_absent_fails_check_5_without_crash(tmp_path):
    merged = _merged(tmp_path)
    path = merged / "network" / "network.json"
    net = json.loads(path.read_text())
    net["metadata"]["phenotype_nodes"] = ["Tiller_Number", "Grain_Weight"]
    path.write_text(json.dumps(net))
    r = _report(merged)
    assert not r["check_5_phenotype"]["passed"]
    assert any("Grain_Weight" in i for i in r["check_5_phenotype"]["issues"])
    assert r["phenotype_id"] == "Tiller_Number"


def test_direct_edge_checked_per_trait(tmp_path):
    merged = _merged(tmp_path)
    # A -> M -> Plant_Height plus the direct A -> Plant_Height already there: redundant
    _add(merged, [{"id": "M", "ty": "G", "fn": "M", "src": False}],
         [{"eid": "M8", "s": "A", "t": "M", "x": 1, "d": "10.1/a"},
          {"eid": "M9", "s": "M", "t": "Plant_Height", "x": 1, "d": "10.1/a"}])
    r = _report(merged)
    assert [x["source"] for x in r["check_9_direct_edges"]["redundant"]] == ["A"]
