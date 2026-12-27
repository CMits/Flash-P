"""Task 9: check_network_structure.py — --fix output (N1), evidence join (N2),
check 6 exit rule, check 7 raw-dataset checksum, naming/casing, dead fix_mode line."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import check_network_structure as cns
import evidence_join
import light_io

PH = {"id": "Ph", "ty": "P", "src": False}


def _write_net(root: Path, nodes, edges, evidence=None, raw_text=None) -> Path:
    """Minimal <NET>/network/network.json (+ data/) in the short-key Light form."""
    net = root / "Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"phenotype": "test", "species": "synthetic", "phenotype_node": "Ph"}
    (net / "network" / "network.json").write_text(
        json.dumps({"metadata": meta, "nodes": nodes, "edges": edges}), encoding="utf-8")
    if evidence is not None:
        (net / "data" / "evidence.json").write_text(json.dumps(evidence), encoding="utf-8")
    if raw_text is not None:
        (net / "data" / "perturbation_dataset.json").write_text(raw_text, encoding="utf-8")
    return net


def _evidence(edge_records, pert_records=(), metadata=None):
    return {"metadata": metadata or {}, "summary": {"papers": 0, "papers_with_fulltext": 0},
            "papers": {}, "edges": list(edge_records), "perturbations": list(pert_records)}


def _rec(s, t, status, doi="10.1111/x", x=1):
    return {"s": s, "t": t, "x": x, "doi": doi, "verification": status,
            "verification_reason": "" if status in ("co-mentioned", "verified") else "not co-mentioned"}


def _audit(net: Path):
    return cns.audit_network(net / "network" / "network.json")


# --------------------------------------------------------------------------- N1
def test_fix_writes_short_key_json_and_warns(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    p = net / "network" / "network.json"
    raw = light_io.read_raw(str(p), "network")
    raw["nodes"].append({"id": "Orphan_Gene", "ty": "G", "fn": "", "src": True})  # floating
    p.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    # --baseline: the fixture has refinement/, so the default audit is its best
    # iteration's snapshot, which --fix refuses to edit (Plan 3 Task 6).
    r = subprocess.run([sys.executable, str(shared_dir / "check_network_structure.py"),
                        str(net), "--fix", "--baseline"], capture_output=True, text=True,
                       cwd=str(net))
    assert "Traceback" not in r.stderr, r.stderr
    assert "regenerate" in r.stdout

    out = json.loads(p.read_text(encoding="utf-8"))
    assert out["edges"] and all({"s", "t", "x"} <= set(e) for e in out["edges"])
    assert not any(k in e for e in out["edges"] for k in ("source", "target", "effect", "evidence"))
    assert all("ty" in n and "type" not in n for n in out["nodes"])
    assert "Orphan_Gene" not in {n["id"] for n in out["nodes"]}
    assert out["metadata"]["phenotype_node"] == raw["metadata"]["phenotype_node"]
    assert light_io.load(str(p))["edges"], "rewritten file must still load"


def test_dry_run_is_default_and_never_writes(tmp_path, monkeypatch, shared_dir):
    src = (shared_dir / "check_network_structure.py").read_text(encoding="utf-8")
    assert "fix_mode = args.fix and not args.dry_run" not in src
    net = _write_net(tmp_path,
                     [{"id": "A", "ty": "G", "src": True}, {"id": "Lonely", "ty": "G", "src": True}, PH],
                     [{"s": "A", "t": "Ph", "x": 1, "d": "10.1111/a"}],
                     _evidence([_rec("A", "Ph", "co-mentioned", "10.1111/a")]))
    p = net / "network" / "network.json"
    before = p.read_bytes()
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(net), "--dry-run"])
    assert cns.main() == 1                     # Lonely is floating
    assert p.read_bytes() == before


# --------------------------------------------------------------------------- N2
def test_evidence_join_prefers_matching_doi(tmp_path):
    nodes = [{"id": "A", "ty": "G", "src": True}, {"id": "B", "ty": "G", "src": False}, PH]
    records = [_rec("A", "B", "co-mentioned", "10.1111/other"),
               _rec("A", "B", "ungrounded", "10.1111/match"),
               _rec("B", "Ph", "co-mentioned", "10.1111/bp")]
    edges = [{"s": "A", "t": "B", "x": 1, "d": "10.1111/match"},
             {"s": "B", "t": "Ph", "x": 1, "d": "10.1111/bp"}]
    c6 = _audit(_write_net(tmp_path / "doi", nodes, edges, _evidence(records)))["check_6_evidence"]
    assert c6["counts"]["ungrounded"] == 1          # DOI match beats the better status
    assert [(e["source"], e["target"]) for e in c6["blocking"]] == [("A", "B")]

    edges[0]["d"] = "10.1111/neither"
    c6 = _audit(_write_net(tmp_path / "best", nodes, edges, _evidence(records)))["check_6_evidence"]
    assert c6["counts"]["co-mentioned"] == 2        # no DOI match -> best status
    assert c6["blocking"] == [] and c6["passed"]


def test_pick_record_is_stable_and_accepts_legacy_statuses():
    a = {"doi": "10.1/a", "verification": "quarantine"}
    b = {"doi": "10.1/b", "verification": "repaired"}
    c = {"doi": "10.1/c", "verification": "repaired"}
    assert evidence_join.pick_record([a, b, c], "") is b
    assert evidence_join.pick_record([a, b, c], "10.1/A") is a     # case-insensitive DOI
    assert evidence_join.pick_record([], "10.1/a") is None


# --------------------------------------------------------------------------- check 6
@pytest.mark.parametrize("src_ty,tgt_ty,status,blocks", [
    ("G", "G", "ungrounded", True),
    ("H", "M", "quarantine", True),      # legacy name normalises to ungrounded
    ("PC", "G", "ungrounded", True),
    ("G", "PR", "ungrounded", False),    # touches a PROCESS node -> reported
    ("E", "G", "ungrounded", False),     # touches an ENVIRONMENT node -> reported
    ("G", "G", "substituted", False),
    ("G", "G", "repaired", False),       # legacy substituted
    ("G", "G", "co-mentioned", False),
])
def test_check6_blocks_only_concrete_ungrounded(tmp_path, src_ty, tgt_ty, status, blocks):
    nodes = [{"id": "X", "ty": src_ty, "src": True}, {"id": "Y", "ty": tgt_ty, "src": False}, PH]
    edges = [{"s": "X", "t": "Y", "x": 1, "d": "10.1111/xy"},
             {"s": "Y", "t": "Ph", "x": 1, "d": "10.1111/yp"}]
    ev = _evidence([_rec("X", "Y", status, "10.1111/xy"), _rec("Y", "Ph", "co-mentioned", "10.1111/yp")])
    c6 = _audit(_write_net(tmp_path, nodes, edges, ev))["check_6_evidence"]
    assert c6["passed"] is (not blocks)
    assert bool(c6["blocking"]) is blocks


def test_check6_blocks_edge_without_record_and_ignores_test_status(tmp_path):
    nodes = [{"id": "X", "ty": "G", "src": True}, {"id": "Y", "ty": "PR", "src": False}, PH]
    edges = [{"s": "X", "t": "Y", "x": 1, "d": "10.1111/xy"},
             {"s": "Y", "t": "Ph", "x": 1, "d": "10.1111/yp"}]
    tests = [{"id": "T1", "g": "X", "pt": "ko", "ed": "up", "doi": "10.1111/t", "verification": "ungrounded"}]
    c6 = _audit(_write_net(tmp_path / "a", nodes, edges,
                           _evidence([_rec("Y", "Ph", "co-mentioned", "10.1111/yp")], tests)))["check_6_evidence"]
    assert not c6["passed"] and len(c6["unchecked"]) == 1

    c6 = _audit(_write_net(tmp_path / "b", nodes, edges,
                           _evidence([_rec("X", "Y", "co-mentioned", "10.1111/xy"),
                                      _rec("Y", "Ph", "co-mentioned", "10.1111/yp")], tests)))["check_6_evidence"]
    assert c6["passed"] and len(c6["pert_ungrounded"]) == 1


def test_check6_never_lists_a_held_back_test(tmp_path):
    """BUILDER and JUDGE run the structure check: a held-back test is counted, never listed."""
    nodes = [{"id": "X", "ty": "G", "src": True}, PH]
    edges = [{"s": "X", "t": "Ph", "x": 1, "d": "10.1111/xp"}]
    tests = [{"id": t, "g": "X", "pt": "ko", "ed": "up", "doi": "10.1111/t", "verification": "ungrounded"}
             for t in ("T1", "T2")]
    net = _write_net(tmp_path, nodes, edges, _evidence([_rec("X", "Ph", "co-mentioned", "10.1111/xp")], tests))
    (net / "data" / "holdout.json").write_text(json.dumps({"held_out": ["T2"]}), encoding="utf-8")
    c6 = _audit(net)["check_6_evidence"]
    assert [p["id"] for p in c6["pert_ungrounded"]] == ["T1"] and c6["pert_total"] == 2


def test_main_exit_codes_follow_check6_rule(tmp_path, monkeypatch):
    def run(sub, ty, status):
        nodes = [{"id": "X", "ty": "G", "src": True}, {"id": "Y", "ty": ty, "src": False}, PH]
        edges = [{"s": "X", "t": "Y", "x": 1, "d": "10.1111/xy"},
                 {"s": "Y", "t": "Ph", "x": 1, "d": "10.1111/yp"}]
        ev = _evidence([_rec("X", "Y", status, "10.1111/xy"), _rec("Y", "Ph", "co-mentioned", "10.1111/yp")])
        net = _write_net(tmp_path / sub, nodes, edges, ev)
        monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(net)])
        return cns.main()

    assert run("blocking", "G", "ungrounded") == 1
    assert run("reported", "PR", "ungrounded") == 0
    assert run("substituted", "G", "substituted") == 0


# --------------------------------------------------------------------------- check 7
def test_check7_raw_checksum(tmp_path, monkeypatch):
    nodes = [{"id": "X", "ty": "G", "src": True}, PH]
    edges = [{"s": "X", "t": "Ph", "x": 1, "d": "10.1111/xp"}]
    raw = "#meta {}\nperturbations[1]{id,g}:\nT1\tX\n"
    net = _write_net(tmp_path, nodes, edges, None, raw)
    sha = light_io.sha256_file(str(net / "data" / "perturbation_dataset.json"))
    ev_path = net / "data" / "evidence.json"
    recs = [_rec("X", "Ph", "co-mentioned", "10.1111/xp")]

    ev_path.write_text(json.dumps(_evidence(recs)), encoding="utf-8")
    c7 = _audit(net)["check_7_raw_checksum"]
    assert c7["checked"] is False and c7["passed"] is True        # key absent -> skipped

    ev_path.write_text(json.dumps(_evidence(recs, metadata={"perturbation_dataset_sha256": sha})),
                       encoding="utf-8")
    c7 = _audit(net)["check_7_raw_checksum"]
    assert c7["checked"] and c7["passed"]

    (net / "data" / "perturbation_dataset.json").write_text(raw.replace("T1", "T9"), encoding="utf-8")
    c7 = _audit(net)["check_7_raw_checksum"]
    assert c7["checked"] and not c7["passed"]
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(net)])
    assert cns.main() == 1


# --------------------------------------------------------------------------- naming
def test_gene_naming_regex_and_casing_consistency(tmp_path):
    ids = ["SlGLK2", "Os.MADS1", "BRC1", "Brc1", "9XYZ"]
    nodes = [{"id": i, "ty": "G", "src": True} for i in ids] + [{"id": "At-FT1", "ty": "PC", "src": True}, PH]
    edges = [{"s": i, "t": "Ph", "x": 1, "d": "10.1111/n"} for i in ids + ["At-FT1"]]
    c3 = _audit(_write_net(tmp_path, nodes, edges))["check_3_naming"]
    assert [v["node_id"] for v in c3["violations"]] == ["9XYZ"]
    assert c3["casing_conflicts"] == [["BRC1", "Brc1"]]
    assert not c3["passed"]


# --------------------------------------------------------------------------- whole-module
def test_self_test_passes():
    cns._self_test()


def test_fixture_audit_reports_new_structure(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    report = _audit(net)
    c6 = report["check_6_evidence"]
    assert {"co-mentioned", "substituted", "ungrounded"} <= set(c6["counts"])
    assert all(e["source_type"] in cns.CONCRETE_TYPES and e["target_type"] in cns.CONCRETE_TYPES
               for e in c6["blocking"])
    assert c6["passed"] is (not c6["blocking"] and not c6["unchecked"])
    assert report["check_7_raw_checksum"]["checked"] is False
    assert set(cns.CHECK_KEYS) <= set(report)


# --------------------------------------------------------------------------- Plan 3 Task 5: composite nodes
def _curated(net: Path, pairs):
    """data/curated_edges.json naming each (s, t) pair (only s/t matter to the members rule)."""
    (net / "data" / "curated_edges.json").write_text(json.dumps(
        {"metadata": {}, "nodes": {},
         "edges": [{"eid": f"E{i:03d}", "s": s, "t": t, "x": 1, "d": "10.1111/c"}
                   for i, (s, t) in enumerate(pairs, 1)]}), encoding="utf-8")


def _composite_net(root: Path, member_records, members=("SMXL6", "SMXL7", "SMXL8")):
    """SMXL678 (composite) -| BRC1 -| Ph; the composite edge has no direct evidence record."""
    nodes = [{"id": "SMXL678", "ty": "PC", "src": True, "mb": list(members)},
             {"id": "BRC1", "ty": "G", "src": False}, PH]
    edges = [{"s": "SMXL678", "t": "BRC1", "x": -1, "d": "10.1111/sb"},
             {"s": "BRC1", "t": "Ph", "x": -1, "d": "10.1111/bp"}]
    ev = _evidence(list(member_records) + [_rec("BRC1", "Ph", "co-mentioned", "10.1111/bp", x=-1)])
    return _write_net(root, nodes, edges, ev)


def test_match_edge_detail_resolves_composite_through_best_member():
    by_key = evidence_join.index_edges(_evidence([
        _rec("SMXL6", "BRC1", "ungrounded", "10.1111/a", x=-1),
        _rec("SMXL7", "BRC1", "co-mentioned", "10.1111/b", x=-1),
        _rec("SMXL8", "BRC1", "substituted", "10.1111/c", x=-1),
        _rec("SMXL6", "BRC1", "co-mentioned", "10.1111/wrong-sign", x=1)]))
    members = {"SMXL678": ["SMXL6", "SMXL7", "SMXL8"]}
    edge = {"s": "SMXL678", "t": "BRC1", "x": -1, "d": "10.1111/sb"}
    rec, via = evidence_join.match_edge_detail(edge, by_key, members)
    assert rec["doi"] == "10.1111/b" and via == ("SMXL7", "BRC1")
    assert evidence_join.match_edge(edge, by_key, members) is rec
    assert evidence_join.match_edge(edge, by_key) is None             # no members -> no record
    # a direct record wins and reports no substitution
    direct = _rec("SMXL678", "BRC1", "ungrounded", "10.1111/sb", x=-1)
    by_key[evidence_join.edge_key("SMXL678", "BRC1", -1)] = [direct]
    assert evidence_join.match_edge_detail(edge, by_key, members) == (direct, None)


def test_match_edge_detail_substitutes_both_endpoints_and_is_stable():
    by_key = evidence_join.index_edges(_evidence([
        _rec("A1", "B2", "substituted", "10.1111/x"),
        _rec("A2", "B1", "substituted", "10.1111/y")]))
    members = {"A": ["A1", "A2"], "B": ["B1", "B2"]}
    rec, via = evidence_join.match_edge_detail({"source": "A", "target": "B", "sign": 1},
                                               by_key, members)
    assert via == ("A1", "B2") and rec["doi"] == "10.1111/x"      # tie -> first in member order


def test_members_of_reads_short_and_long_keys():
    nodes = [{"id": "SMXL678", "ty": "PC", "mb": ["SMXL6", "SMXL7"]},
             {"id": "CKX", "type": "GENE", "members": ["CKX1", "CKX2"]},
             {"id": "BRC1", "ty": "G"}, {"id": "E", "ty": "G", "mb": []}]
    assert evidence_join.members_of(nodes) == {"SMXL678": ["SMXL6", "SMXL7"],
                                               "CKX": ["CKX1", "CKX2"]}


def test_check6_grounds_composite_edge_through_one_member(tmp_path):
    net = _composite_net(tmp_path, [_rec("SMXL7", "BRC1", "co-mentioned", "10.1111/m7", x=-1)])
    _curated(net, [("SMXL6", "BRC1"), ("SMXL7", "BRC1"), ("BRC1", "SMXL8")])
    c6 = _audit(net)["check_6_evidence"]
    assert c6["passed"], c6
    assert c6["counts"]["co-mentioned"] == 2 and c6["unchecked"] == []
    assert c6["composite_matches"] == [{"source": "SMXL678", "target": "BRC1",
                                        "via_source": "SMXL7", "via_target": "BRC1",
                                        "status": "co-mentioned"}]
    assert c6["members_not_curated"] == []


def test_check6_blocks_composite_edge_when_no_member_has_a_record(tmp_path):
    net = _composite_net(tmp_path, [])
    _curated(net, [("SMXL6", "BRC1"), ("SMXL7", "BRC1"), ("SMXL8", "BRC1")])
    c6 = _audit(net)["check_6_evidence"]
    assert not c6["passed"]
    assert [(e["source"], e["target"]) for e in c6["unchecked"]] == [("SMXL678", "BRC1")]
    assert c6["composite_matches"] == []


def test_check6_blocks_ungrounded_composite_between_concrete_nodes(tmp_path):
    net = _composite_net(tmp_path, [_rec("SMXL6", "BRC1", "ungrounded", "10.1111/m6", x=-1)])
    _curated(net, [("SMXL6", "BRC1"), ("SMXL7", "BRC1"), ("SMXL8", "BRC1")])
    c6 = _audit(net)["check_6_evidence"]
    assert not c6["passed"]
    assert [(e["source"], e["target"]) for e in c6["blocking"]] == [("SMXL678", "BRC1")]
    assert c6["composite_matches"][0]["status"] == "ungrounded"


def test_check6_blocks_member_missing_from_curated_edges(tmp_path, monkeypatch):
    net = _composite_net(tmp_path, [_rec("SMXL7", "BRC1", "co-mentioned", "10.1111/m7", x=-1)])
    _curated(net, [("smxl6", "BRC1"), ("SMXL7", "BRC1")])            # member match is case-insensitive
    c6 = _audit(net)["check_6_evidence"]
    assert not c6["passed"]
    assert c6["members_not_curated"] == [{"node": "SMXL678", "member": "SMXL8"}]
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", str(net), "--dry-run"])
    assert cns.main() == 1


def test_members_rule_skipped_without_curated_edges(tmp_path):
    net = _composite_net(tmp_path, [_rec("SMXL7", "BRC1", "co-mentioned", "10.1111/m7", x=-1)])
    c6 = _audit(net)["check_6_evidence"]
    assert c6["passed"] and c6["members_checked"] is False
    assert "curated_edges.json" in c6["members_message"]


def test_render_names_the_member_that_grounded_a_composite(tmp_path):
    net = _composite_net(tmp_path, [_rec("SMXL7", "BRC1", "co-mentioned", "10.1111/m7", x=-1)])
    _curated(net, [("SMXL6", "BRC1"), ("SMXL7", "BRC1")])
    text = cns.render_report(_audit(net))
    assert "SMXL678 -> BRC1 via SMXL7 -> BRC1 (co-mentioned)" in text
    assert "SMXL678: SMXL8" in text                                  # the uncurated member


# --------------------------------------------------------------------------- Plan 3 Task 6: audited model
import best_model
import snapshot_iteration

CLEAN_NODES = [{"id": "A", "ty": "G", "src": True}, {"id": "B", "ty": "G", "src": False}, PH]
CLEAN_EDGES = [{"s": "A", "t": "B", "x": 1, "d": "10.1111/ab"},
               {"s": "B", "t": "Ph", "x": 1, "d": "10.1111/bp"}]
CLEAN_EV = _evidence([_rec("A", "B", "co-mentioned", "10.1111/ab"),
                      _rec("B", "Ph", "co-mentioned", "10.1111/bp")])


def _add_iteration(net: Path, n: int = 1, network=None, tests=None, fixes=None,
                   best: bool = True) -> Path:
    """refinement/iteration_n in the Plan 3 layout: network snapshot (default: a copy of
    network/network.json), one results file so the resolver can rank it, optional tests
    snapshot and fixes; refinement_report.json names it best when ``best``."""
    it = net / "refinement" / f"iteration_{n}"
    it.mkdir(parents=True)
    snap = network if network is not None else json.loads(
        (net / "network" / "network.json").read_text(encoding="utf-8"))
    (it / best_model.NETWORK_SNAPSHOT).write_text(json.dumps(snap), encoding="utf-8")
    (it / "algebraic_validation_results.json").write_text(
        json.dumps({"metrics": {"overall_accuracy": 0.5}}), encoding="utf-8")
    if tests is not None:
        (it / best_model.TESTS_SNAPSHOT).write_text(json.dumps(tests), encoding="utf-8")
    if fixes is not None:
        (it / "fixes_applied.json").write_text(json.dumps({"iteration": n, "fixes": fixes}),
                                               encoding="utf-8")
    if best:
        (net / "refinement" / "refinement_report.json").write_text(
            json.dumps({"metadata": {"best_iteration": n}}), encoding="utf-8")
    return it


def _main(monkeypatch, capsys, *argv):
    monkeypatch.setattr(sys, "argv", ["check_network_structure.py", *map(str, argv)])
    code = cns.main()
    out = capsys.readouterr()
    return code, out.out, out.err


def test_default_audits_best_iteration_and_flags_select_the_model(tmp_path, monkeypatch, capsys):
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    snap = {"metadata": {"phenotype_node": "Ph"}, "nodes": CLEAN_NODES + [{"id": "C", "ty": "G", "src": True}],
            "edges": CLEAN_EDGES + [{"s": "C", "t": "B", "x": 1, "d": "10.1111/cb"}]}
    _add_iteration(net, 1, network=snap)

    code, out, _ = _main(monkeypatch, capsys, net, "--dry-run")
    assert "Audited: iteration_1" in out
    assert code == 1                              # C -> B has no evidence record (check 6)
    code, out, _ = _main(monkeypatch, capsys, net, "--baseline")
    assert "Audited: baseline" in out and code == 0
    code, out, _ = _main(monkeypatch, capsys, net, "--iteration", 1)
    assert "Audited: iteration_1" in out and code == 1

    code, _, err = _main(monkeypatch, capsys, net, "--iteration", 4)
    assert code == 2 and "iteration_4" in err and best_model.NETWORK_SNAPSHOT in err
    with pytest.raises(SystemExit) as exc:
        _main(monkeypatch, capsys, net, "--iteration", 1, "--baseline")
    assert exc.value.code == 2


def test_audit_of_a_snapshot_reads_data_from_the_run_folder(tmp_path):
    """check_evidence takes net_dir: a snapshot's parent.parent is refinement/, not <NET>."""
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 1)
    paths = best_model.best_model(net)
    report = cns.audit_network(paths.network, net, paths)
    assert report["audited"] == "iteration_1"
    assert report["check_6_evidence"]["present"] and report["check_6_evidence"]["passed"]
    # a bare snapshot path is recognised as that iteration
    assert cns.audit_network(paths.network)["audited"] == "iteration_1"
    assert cns.check_evidence(net, [], [])["present"]


def test_fix_refuses_a_refinement_snapshot(tmp_path, monkeypatch, capsys):
    nodes = CLEAN_NODES + [{"id": "Lonely", "ty": "G", "src": True}]
    net = _write_net(tmp_path, nodes, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 1)
    p = net / "network" / "network.json"
    before = p.read_bytes()
    code, _, err = _main(monkeypatch, capsys, net, "--fix")
    assert code == 2 and "--fix edits network/network.json only" in err
    assert p.read_bytes() == before
    code, out, _ = _main(monkeypatch, capsys, net, "--fix", "--baseline")
    assert "Audited: baseline" in out and "Lonely" not in p.read_text(encoding="utf-8")


def test_missing_audited_network_exits_2(tmp_path, monkeypatch, capsys):
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    (net / "network" / "network.json").unlink()
    code, _, err = _main(monkeypatch, capsys, net)
    assert code == 2 and "network.json" in err


# ---- check 5: phenotype orientation (addendum P5)
def _raw_with_phenotype(node: str) -> str:
    return json.dumps({"metadata": {"phenotype_node": node, "phenotype_up": "up = more"},
                       "perturbations": []})


def test_check5_blocks_phenotype_differing_from_step1(tmp_path, monkeypatch, capsys):
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV, _raw_with_phenotype("Plant_Height"))
    c5 = _audit(net)["check_5_phenotype"]
    assert not c5["passed"] and c5["step1_phenotype_node"] == "Plant_Height"
    assert "phenotype node 'Ph' differs from Step 1 phenotype_node 'Plant_Height'" in c5["issues"]
    code, _, _ = _main(monkeypatch, capsys, net)
    assert code == 1

    ok = _write_net(tmp_path / "ok", CLEAN_NODES, CLEAN_EDGES, CLEAN_EV, _raw_with_phenotype("Ph"))
    assert _audit(ok)["check_5_phenotype"]["passed"]


def test_check5_skips_step1_comparison_when_not_recorded(tmp_path):
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV,
                     json.dumps({"metadata": {"phenotype": "x"}, "perturbations": []}))
    c5 = _audit(net)["check_5_phenotype"]
    assert c5["passed"] and c5["step1_phenotype_node"] == ""


@pytest.mark.parametrize("name,bad", [("Reduced_Plant_Height", True), ("non_Shattering", True),
                                      ("Delayed_Senescence", True), ("No_Tillers", True),
                                      ("Loss_of_Dormancy", True), ("Stay_Green", False),
                                      ("Nodule_Number", False), ("Plant_Height", False)])
def test_check5_blocks_negated_or_directional_names(tmp_path, name, bad):
    nodes = [{"id": "A", "ty": "G", "src": True}, {"id": name, "ty": "P", "src": False}]
    edges = [{"s": "A", "t": name, "x": 1, "d": "10.1111/ap"}]
    net = _write_net(tmp_path, nodes, edges, _evidence([_rec("A", name, "co-mentioned", "10.1111/ap")]))
    raw = json.loads((net / "network" / "network.json").read_text(encoding="utf-8"))
    raw["metadata"]["phenotype_node"] = name
    (net / "network" / "network.json").write_text(json.dumps(raw), encoding="utf-8")
    c5 = _audit(net)["check_5_phenotype"]
    msg = (f"phenotype node '{name}' is a negated or directional name; name the quantity "
           f"(see PIPELINE_REFERENCE Node naming)")
    assert (msg in c5["issues"]) is bad and c5["passed"] is (not bad)


# ---- advisory lines (never affect the exit code)
def test_advisory_in_degree_source_share_and_flags(tmp_path, monkeypatch, capsys):
    genes = [f"G{i}" for i in range(6)]
    nodes = [{"id": g, "ty": "G", "src": True} for g in genes] + [PH]
    edges = [{"s": g, "t": "Ph", "x": 1, "d": f"10.1111/{g}"} for g in genes]
    ev = _evidence([_rec(g, "Ph", "co-mentioned", f"10.1111/{g}") for g in genes])
    net = _write_net(tmp_path, nodes, edges, ev)
    (net / "data" / "reconciled_perturbation_dataset.json").write_text(json.dumps(
        {"metadata": {}, "perturbations": [
            {"id": "T1", "g": "G0", "pt": "ko", "ed": "up",
             "fl": ["opposite_class", "twin:T2", "n_papers:2"]},
            {"id": "T2", "g": "G0", "pt": "oe", "ed": "dn", "fl": ["twin:T1", "polarity_suspect"]},
            {"id": "T3", "g": "G1", "pt": "ko", "ed": "up", "fl": ["duplicate_of:T1", "inv", "odd"]},
            {"id": "T4", "g": "G2", "pt": "ko", "ed": "up"}]}), encoding="utf-8")
    report = _audit(net)
    adv = report["advisory"]
    assert adv["phenotype_in_degree"] == 6
    assert adv["source_share"] == round(100 * 6 / 7, 1)
    assert adv["encoding_flags"] == {"opposite_class": 1, "twin": 2, "duplicate_of": 1,
                                     "n_papers": 1, "baseline_suspect": 0, "inv": 1, "polarity_suspect": 1,
                                     "paralog_suspect": 0, "condition_unencoded": 0, "reference_line": 0, "reference_checked": 0, "shape_wording": 0,
                                     "environment_zero": 0,
                                     "other": 1}
    assert adv["modified_after_refinement"] == "not recorded"
    assert any("guidance: at most 5" in n for n in adv["notes"])
    assert any("60% ceiling" in n for n in adv["notes"])
    code, out, _ = _main(monkeypatch, capsys, net)
    assert code == 0 and "Advisory" in out           # advisory notes never block


def test_advisory_reports_files_changed_after_refinement(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    shutil.rmtree(net / "refinement")
    snapshot_iteration.init_iteration0(net)
    assert _audit(net)["advisory"]["modified_after_refinement"] == []
    p = net / "data" / "reconciled_perturbation_dataset.json"
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    adv = _audit(net)["advisory"]
    assert adv["modified_after_refinement"] == ["data/reconciled_perturbation_dataset.json"]
    assert any("changed after refinement started" in n for n in adv["notes"])


def test_legacy_fixtures_audit_their_best_iteration(net_copy, monkeypatch, capsys):
    for name in ("Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"):
        net = net_copy(name)
        code, out, err = _main(monkeypatch, capsys, net, "--dry-run")
        assert "Audited: iteration_1" in out, (name, err)
        assert code in (0, 1)


# --------------------------------------------------------------------------- Plan 3 Task 7: check 8
def _tests(*rows):
    return {"metadata": {"phenotype_node": "Ph"}, "perturbations": [
        {"id": tid, "g": "A", "pt": "ko", "ed": ed, "ng": ["A"], "m": {"A": 0.0},
         "exo": {}, "cb": "WT", "rt": "em", "d": "10.1111/t", **({"ed0": ed0} if ed0 else {})}
        for tid, ed, ed0 in rows]}


def _relabel_fix(test_id="T2", doi="10.1111/q", quote="Loss of A increased Ph markedly.",
                 iteration=1, action="test_relabel"):
    return {"iteration": iteration, "action": action, "test_id": test_id, "doi": doi,
            "quote": quote, "description": f"{test_id} relabelled", "reason": "paper says so"}


def _refined_net(root: Path, tests, fixes, **kw) -> Path:
    net = _write_net(root, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 1, tests=tests, fixes=fixes, **kw)
    return net


def _c8(net: Path, **kw):
    paths = best_model.best_model(net)
    return cns.audit_network(paths.network, net, paths, **kw)["check_8_relabels"]


def test_eight_checks_and_check8_skipped_without_refinement(tmp_path, monkeypatch, capsys):
    assert len(cns.CHECK_KEYS) == 9 and cns.CHECK_KEYS[7] == "check_8_relabels"
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    c8 = _audit(net)["check_8_relabels"]
    assert c8["passed"] and c8["skipped"] == "refinement did not run"
    code, out, _ = _main(monkeypatch, capsys, net)
    assert code == 0 and "[8/9]" in out and "ALL 9 CHECKS PASSED" in out


def test_relabel_without_quote_blocks_and_with_quote_passes(tmp_path, monkeypatch, capsys):
    tests = _tests(("T1", "up", ""), ("T2", "up", "dn"))
    net = _refined_net(tmp_path / "bare", tests, [_relabel_fix(quote="  ")])
    c8 = _c8(net)
    assert not c8["passed"] and c8["unquoted_relabels"] == [{"id": "T2", "ed0": "dn", "ed": "up"}]
    assert (c8["relabels"], c8["gated"]) == (1, 0)
    code, out, _ = _main(monkeypatch, capsys, net)
    assert code == 1 and "T2: dn -> up" in out

    net = _refined_net(tmp_path / "quoted", tests, [_relabel_fix()])
    c8 = _c8(net)
    assert c8["passed"] and (c8["relabels"], c8["gated"]) == (1, 1)
    assert c8["quote_checks"] == "not run (pass --check-quotes)"
    code, _, _ = _main(monkeypatch, capsys, net)
    assert code == 0


def test_relabel_fix_may_come_from_an_earlier_iteration_only(tmp_path):
    tests = _tests(("T2", "up", "dn"))
    net = _refined_net(tmp_path, tests, [], best=False)
    _add_iteration(net, 2, tests=tests, fixes=[])
    (net / "refinement" / "iteration_1" / "fixes_applied.json").write_text(
        json.dumps({"iteration": 1, "fixes": [_relabel_fix()]}), encoding="utf-8")
    assert cns.check_relabels(net, best_model.iteration_paths(net, 2))["passed"]
    # a fix recorded in a later iteration does not cover an earlier one
    (net / "refinement" / "iteration_1" / "fixes_applied.json").write_text(
        json.dumps({"iteration": 1, "fixes": []}), encoding="utf-8")
    (net / "refinement" / "iteration_2" / "fixes_applied.json").write_text(
        json.dumps({"iteration": 2, "fixes": [_relabel_fix(iteration=2)]}), encoding="utf-8")
    assert not cns.check_relabels(net, best_model.iteration_paths(net, 1))["passed"]


def test_relabel_matched_by_test_id_not_by_description(tmp_path):
    net = _refined_net(tmp_path, _tests(("T2", "up", "dn")),
                       [_relabel_fix(test_id="T3"), _relabel_fix(test_id="")])
    assert _c8(net)["unquoted_relabels"] == [{"id": "T2", "ed0": "dn", "ed": "up"}]


def test_same_label_under_other_spelling_is_not_a_relabel(tmp_path):
    net = _refined_net(tmp_path, _tests(("T2", "up", "increased")), [])
    c8 = _c8(net)
    assert c8["passed"] and c8["relabels"] == 0


@pytest.mark.parametrize("fix,blocks", [
    ({"iteration": 1, "action": "test_exclusion", "test_id": "T5", "description": "x",
      "reason": "no sentence in the paper states the direction"}, False),
    ({"iteration": 1, "action": "test_exclusion", "test_id": "T5", "description": "x",
      "reason": " "}, True),
    ({"iteration": 1, "action": "test_exclusion", "test_id": "", "description": "x",
      "reason": "unsupported"}, True),
])
def test_exclusion_needs_a_reason_and_a_test_id(tmp_path, fix, blocks):
    net = _refined_net(tmp_path, _tests(("T1", "up", "")), [fix])
    c8 = _c8(net)
    assert c8["passed"] is (not blocks) and c8["excluded"] == 1
    assert bool(c8["exclusions_without_reason"]) is blocks
    if blocks:
        assert c8["exclusions_without_reason"] == [{"iteration": 1, "test_id": fix["test_id"]}]


def test_relabel_without_ed0_is_found_against_iteration_0(tmp_path):
    """Legacy ruling: a label changed without ed0 (as the sorghum fixture's refinement did)
    is still a relabel; the original is the same test's label in iteration_0."""
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 0, tests=_tests(("T1", "up", ""), ("T2", "dn", "")), best=False)
    _add_iteration(net, 1, tests=_tests(("T1", "up", ""), ("T2", "up", "")), fixes=[])
    c8 = _c8(net)
    assert not c8["passed"] and c8["unquoted_relabels"] == [{"id": "T2", "ed0": "dn", "ed": "up"}]
    assert c8["relabels_without_ed0"] == ["T2"]


def test_check_quotes_reports_lookups_without_blocking(tmp_path, monkeypatch, capsys):
    seen = []

    def fake_lookup(items):
        seen.extend(items)
        return [{"id": i["id"], "doi": i["doi"], "outcome": "absent", "direction_ok": None}
                for i in items]
    monkeypatch.setattr(cns, "lookup_quotes", fake_lookup)
    net = _refined_net(tmp_path, _tests(("T2", "dn", "up"), ("T3", "nc", "up")),
                       [_relabel_fix(), _relabel_fix(test_id="T3")])
    c8 = _c8(net, check_quotes=True)
    assert c8["passed"]                                    # information only (addendum P3)
    assert [(i["id"], i["sign"]) for i in seen] == [("T2", -1), ("T3", 0)]
    assert c8["quote_checks"][0] == {"id": "T2", "doi": "10.1111/q", "outcome": "absent",
                                     "direction_ok": None}
    code, out, _ = _main(monkeypatch, capsys, net, "--check-quotes")
    assert code == 0 and "T2 10.1111/q: absent" in out
    seen.clear()
    _main(monkeypatch, capsys, net)                        # no flag -> no lookup at all
    assert seen == []


def test_committed_fixtures_under_check8(net_copy):
    """Legacy ruling on the committed fixtures (default audit = their best iteration)."""
    pea = net_copy("Bud_Outgrowth_In_Pea")                 # encoding fixes only, no label change
    c8 = _c8(pea)
    assert c8["passed"] and c8["relabels"] == 0
    sorghum = net_copy("Stay_Green_In_Sorghum")            # T101-T103 relabelled, no quote fields
    c8 = _c8(sorghum)
    assert not c8["passed"]
    assert [r["id"] for r in c8["unquoted_relabels"]] == ["T101", "T102", "T103"]
    assert c8["relabels_without_ed0"] == ["T101", "T102", "T103"]


def test_lookup_quotes_reads_the_paper_cache(tmp_path, monkeypatch):
    """The --check-quotes plumbing, offline: a cached abstract holding the quote -> found."""
    import verify_evidence
    from provenance import store as store_mod
    db = str(tmp_path / "papers.db")
    with store_mod.Store(db) as st:
        rec = store_mod.PaperRecord.empty("10.1111/q")
        rec.update({"title": "t", "abstract": "Loss of A increased Ph markedly in every line."})
        st.put(rec)
    monkeypatch.setattr(store_mod, "default_path", lambda start=".": db)
    monkeypatch.setattr(verify_evidence, "prefetch_papers", lambda *a, **k: 0)
    out = cns.lookup_quotes([{"id": "T2", "doi": "10.1111/q", "sign": 1,
                              "quote": "Loss of A increased Ph markedly"},
                             {"id": "T3", "doi": "10.1111/none", "sign": -1,
                              "quote": "A sentence that was never cached anywhere"}])
    assert out[0] == {"id": "T2", "doi": "10.1111/q", "outcome": "found", "direction_ok": True}
    assert out[1]["outcome"] == "unverifiable"


# --------------------------------------------------------------------------- Plan 3 Task 7 fix round
def test_silently_removed_test_blocks_and_a_reasoned_exclusion_clears_it(tmp_path):
    """Dropping an inconvenient test between iteration_0 and iteration_1 without excluding
    it is another way to inflate fit; check 8 must catch it even though nothing was relabelled."""
    net = _write_net(tmp_path / "silent", CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 0, tests=_tests(("T1", "up", ""), ("T2", "dn", "")), best=False)
    _add_iteration(net, 1, tests=_tests(("T1", "up", "")), fixes=[])   # T2 silently dropped
    c8 = _c8(net)
    assert not c8["passed"] and c8["removed_without_exclusion"] == [{"id": "T2"}]
    assert c8["relabels"] == 0                       # nothing relabelled; this is a removal

    exclusion_fix = {"iteration": 1, "action": "test_exclusion", "test_id": "T2",
                     "description": "x", "reason": "no direction stated in the paper"}
    net2 = _write_net(tmp_path / "excluded", CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net2, 0, tests=_tests(("T1", "up", ""), ("T2", "dn", "")), best=False)
    _add_iteration(net2, 1, tests=_tests(("T1", "up", "")), fixes=[exclusion_fix])
    c8b = _c8(net2)
    assert c8b["passed"] and c8b["removed_without_exclusion"] == []


def test_ed0_matching_current_label_does_not_hide_a_relabel_from_iteration_0(tmp_path):
    """A relabel fix that sets ed0 equal to the NEW label (instead of the true original)
    must still be caught: iteration_0's own label proves the direction moved."""
    net = _write_net(tmp_path, CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    _add_iteration(net, 0, tests=_tests(("T2", "dn", "")), best=False)
    # iteration_1: dn -> up, but ed0 was (wrongly) set to "up" too, hiding the change
    _add_iteration(net, 1, tests=_tests(("T2", "up", "up")), fixes=[])
    c8 = _c8(net)
    assert not c8["passed"]
    assert c8["unquoted_relabels"] == [{"id": "T2", "ed0": "dn", "ed": "up"}]
    assert c8["relabels_without_ed0"] == []           # ed0 WAS kept (just wrong)


def test_check_quotes_never_crashes_when_the_lookup_machinery_fails(tmp_path, monkeypatch):
    """A broken Store (or any other failure in the lookup machinery) must not lose check 8's
    exit code to a traceback; every item gets an 'unverifiable' row instead."""
    import provenance

    def boom(*a, **k):
        raise RuntimeError("db locked")
    monkeypatch.setattr(provenance, "Store", boom)

    out = cns.lookup_quotes([{"id": "T1", "doi": "10.1111/q", "sign": 1, "quote": "x"}])
    assert out == [{"id": "T1", "doi": "10.1111/q", "outcome": "unverifiable",
                    "direction_ok": None, "note": "RuntimeError: db locked"}]

    net = _refined_net(tmp_path, _tests(("T2", "up", "dn")), [_relabel_fix()])
    c8 = _c8(net, check_quotes=True)
    assert c8["passed"]                                    # information only; a crash never blocks
    assert c8["quote_checks"] == [{"id": "T2", "doi": "10.1111/q", "outcome": "unverifiable",
                                   "direction_ok": None, "note": "RuntimeError: db locked"}]


def test_missing_iteration0_reports_message_and_skipped_result_is_uniform(tmp_path, monkeypatch, capsys):
    net0 = _write_net(tmp_path / "none", CLEAN_NODES, CLEAN_EDGES, CLEAN_EV)
    c8_skipped = _audit(net0)["check_8_relabels"]
    assert c8_skipped["skipped"] and c8_skipped["message"] == ""

    net = _refined_net(tmp_path / "no_iter0", _tests(("T1", "up", "")), [])
    c8 = _c8(net)
    assert c8["passed"]
    assert c8["message"] == ("no iteration_0 snapshot: relabels without ed0 and silent "
                             "removals cannot be detected")
    code, out, _ = _main(monkeypatch, capsys, net)
    assert code == 0 and "no iteration_0 snapshot" in out
