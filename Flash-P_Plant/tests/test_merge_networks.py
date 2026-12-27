"""Pure merge of single-trait networks (merge_networks)."""
import json
from pathlib import Path

import pytest

import merge_networks as mg
from merge_fixture import make_net

P = lambda t: {"id": t, "ty": "P"}
G = lambda i: {"id": i, "ty": "G"}


def _test(tid, gene, **kw):
    return {"id": tid, "g": gene, "pt": "ko", "ed": "dn", "ng": [gene], "m": {gene: 0.0},
            "exo": {}, "cb": "WT", "rt": "em", "d": "10.1/x", "sp": "Oryza sativa", **kw}


def _edge(eid, s, t, x=1, d="10.1/a"):
    return {"eid": eid, "s": s, "t": t, "x": x, "d": d}


def _write_map(merged, nets, rename=None):
    """A name map for runs [(abbr, run_dir)]; the merge only reads networks and rename."""
    (merged / "data").mkdir(parents=True, exist_ok=True)
    (merged / "data" / "name_map.json").write_text(json.dumps(
        {"networks": {a: d.name for a, d in nets}, "rename": rename or {a: {} for a, _ in nets},
         "decisions": []}))


def _two(tmp_path, tn_edges, ph_edges, judgements_tn=None, judgements_ph=None,
         tn_nodes=("A", "B"), ph_nodes=("A", "B"), **kw):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number",
                  [*map(G, tn_nodes), P("Tiller_Number")], tn_edges,
                  [_test("T001", tn_nodes[0])], held=["T001"], judgements=judgements_tn)
    ph = make_net(tmp_path, "PH_run", "Plant_Height",
                  [*map(G, ph_nodes), P("Plant_Height")], ph_edges,
                  [_test("T001", ph_nodes[0])], judgements=judgements_ph, **kw)
    merged = tmp_path / "merged"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    return merged, [tn, ph]


def _read(merged, rel):
    return json.loads((merged / rel).read_text())


def test_union_and_rename(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number",
                  [G("D14"), G("Bud_Outgrowth"), P("Tiller_Number")],
                  [_edge("E1", "D14", "Bud_Outgrowth"), _edge("E2", "Bud_Outgrowth", "Tiller_Number")],
                  [_test("T001", "D14")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height",
                  [G("D14"), G("Bud_Outgrowth"), P("Plant_Height")],
                  [_edge("E1", "D14", "Bud_Outgrowth"), _edge("E2", "Bud_Outgrowth", "Plant_Height", -1)],
                  [_test("T001", "D14")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    log = mg.merge(merged, [tn, ph])
    net = _read(merged, "network/network.json")
    assert len(net["edges"]) == 3          # D14->Bud_Outgrowth is shared
    assert [e["eid"] for e in net["edges"]] == ["M001", "M002", "M003"]
    shared = next(e for e in net["edges"] if e["t"] == "Bud_Outgrowth")
    assert shared["from"] == [{"net": "TN", "eid": "E1"}, {"net": "PH", "eid": "E1"}]
    assert log["shared_nodes"] == {"D14": ["TN", "PH"], "Bud_Outgrowth": ["TN", "PH"]}
    assert net["metadata"]["phenotype_nodes"] == ["Tiller_Number", "Plant_Height"]
    types = {n["id"]: n["ty"] for n in net["nodes"]}
    assert types["Tiller_Number"] == types["Plant_Height"] == "P"
    eq = {q["n"]: q for q in _read(merged, "network/algebraic_equations.json")["equations"]}
    assert eq["Bud_Outgrowth"]["a"] == ["D14"]
    assert eq["Bud_Outgrowth"]["f"] == ("Bud_Outgrowth = (max(D14, 0.01))^(1/1) * "
                                         "gene_modifier + exogenous_supply")
    assert eq["Plant_Height"]["inh"] == ["Bud_Outgrowth"]
    assert eq["D14"]["f"] == "D14 = gene_modifier + exogenous_supply"
    ode = {q["node"]: q for q in _read(merged, "network/ode_equations.json")["equations"]}
    assert ode["Plant_Height"]["formula"] == \
        "ln Plant_Height = -b*ln(Bud_Outgrowth) + ln(gene_modifier) + ln(1 + exogenous)"


def test_rename_applies_to_nodes_edges_and_equations(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("GHD7"), P("Tiller_Number")],
                  [_edge("E1", "GHD7", "Tiller_Number")], [_test("T001", "GHD7")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("Ghd7"), P("Plant_Height")],
                  [_edge("E1", "Ghd7", "Plant_Height")], [_test("T001", "Ghd7")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)], {"TN": {"GHD7": "Ghd7"}, "PH": {}})
    log = mg.merge(merged, [tn, ph])
    assert log["shared_nodes"] == {"Ghd7": ["TN", "PH"]}
    net = _read(merged, "network/network.json")
    assert {e["s"] for e in net["edges"]} == {"Ghd7"}


def test_tests_prefixed_with_phenotype(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "A", "Tiller_Number")], [_edge("E1", "B", "Plant_Height")])
    mg.merge(merged, runs)
    tests = _read(merged, "data/reconciled_perturbation_dataset.json")["perturbations"]
    assert [t["id"] for t in tests] == ["TN_T001", "PH_T001"]
    assert tests[0]["phenotype_node"] == "Tiller_Number"
    assert tests[0]["source_run"] == "TN_run"
    assert _read(merged, "data/holdout.json")["held_out"] == ["TN_T001"]
    log = _read(merged, "data/merge_log.json")
    assert log["source_networks"][0] == {"run": "TN_run", "dir": str(runs[0].resolve()),
                                         "abbr": "TN", "phenotype": "Tiller_Number",
                                         "nodes": 3, "edges": 1, "grounded_edges": 1,
                                         "tests": 1, "held": 1}
    assert Path(log["source_networks"][0]["dir"]).is_absolute()
    assert log["merged"]["tests"] == 2


def test_baseline_keys_renamed(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("Ghd7"), P("Tiller_Number")],
                  [_edge("E1", "Ghd7", "Tiller_Number")], [_test("T001", "Ghd7")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("GHD7"), G("Other"), P("Plant_Height")],
                  [_edge("E1", "GHD7", "Plant_Height")],
                  [_test("T001", "GHD7", bm={"GHD7": 0.0}, be={"Other": 1.0}, exo={"Other": 1.0},
                         fl=["duplicate_of:T000", "n_papers:2"])])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)], {"TN": {}, "PH": {"GHD7": "Ghd7"}})
    mg.merge(merged, [tn, ph])
    t = _read(merged, "data/reconciled_perturbation_dataset.json")["perturbations"][1]
    assert t["bm"] == {"Ghd7": 0.0} and t["ng"] == ["Ghd7"] and t["m"] == {"Ghd7": 0.0}
    assert t["be"] == {"Other": 1.0}
    assert t["fl"] == ["duplicate_of:PH_T000", "n_papers:2"]


def test_sign_conflict_grounded_wins(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "A", "B", 1)], [_edge("E1", "A", "B", -1)],
                        judgements_ph={"E1": "unsupported"})
    log = mg.merge(merged, runs)
    (c,) = log["sign_conflicts"]
    assert (c["s"], c["t"], c["kept"], c["rule"]) == ("A", "B", 1, "grounded")
    assert [(x["net"], x["x"], x["grounded"]) for x in c["candidates"]] == \
        [("TN", 1, True), ("PH", -1, False)]
    eq = {q["n"]: q for q in _read(merged, "network/algebraic_equations.json")["equations"]}
    assert eq["B"]["a"] == ["A"] and eq["B"]["inh"] == []
    (e,) = _read(merged, "network/network.json")["edges"]
    assert e["x"] == 1 and e["from"] == [{"net": "TN", "eid": "E1"}]


def test_sign_conflict_more_dois(tmp_path):
    """Two networks agree on +1 (a DOI each), the third says -1; all three are grounded."""
    runs = []
    for run, trait, x, doi in [("TN_run", "Tiller_Number", 1, "10.1/a"),
                               ("PH_run", "Plant_Height", 1, "10.1/b"),
                               ("GS_run", "Grain_Size", -1, "10.1/c")]:
        runs.append(make_net(tmp_path, run, trait, [G("A"), G("B"), P(trait)],
                             [_edge("E1", "A", "B", x, doi)], [_test("T001", "A")]))
    merged = tmp_path / "m"
    _write_map(merged, list(zip(["TN", "PH", "GS"], runs)))
    log = mg.merge(merged, runs)
    (c,) = log["sign_conflicts"]
    assert c["kept"] == 1 and c["rule"] == "more_dois"
    assert [(x["net"], x["x"], x["grounded"]) for x in c["candidates"]] == \
        [("TN", 1, True), ("PH", 1, True), ("GS", -1, True)]
    (e,) = _read(merged, "network/network.json")["edges"]
    assert e["x"] == 1 and e["dois"] == ["10.1/a", "10.1/b"] and e["d"] == "10.1/a"
    assert e["from"] == [{"net": "TN", "eid": "E1"}, {"net": "PH", "eid": "E1"}]
    eq = {q["n"]: q for q in _read(merged, "network/algebraic_equations.json")["equations"]}
    assert eq["B"]["a"] == ["A"] and eq["B"]["inh"] == []


def test_abbreviations_come_from_name_map(tmp_path):
    """Colliding initials (PH, PH2) are the name map's choice; the merge must not recompute."""
    a = make_net(tmp_path, "PlantH_run", "Plant_Height", [G("A"), P("Plant_Height")],
                 [_edge("E1", "A", "Plant_Height")], [_test("T001", "A")], held=["T001"])
    b = make_net(tmp_path, "PaniH_run", "Panicle_Height", [G("A"), P("Panicle_Height")],
                 [_edge("E1", "A", "Panicle_Height")], [_test("T001", "A")], held=["T001"])
    merged = tmp_path / "m"
    _write_map(merged, [("PH", a), ("PH2", b)])
    log = mg.merge(merged, [a, b])
    tests = _read(merged, "data/reconciled_perturbation_dataset.json")["perturbations"]
    assert [t["id"] for t in tests] == ["PH_T001", "PH2_T001"]
    assert log["shared_nodes"] == {"A": ["PH", "PH2"]}
    nodes = {n["id"]: n for n in _read(merged, "network/network.json")["nodes"]}
    assert nodes["A"]["in"] == ["PH", "PH2"]
    assert [n["abbr"] for n in log["source_networks"]] == ["PH", "PH2"]
    assert _read(merged, "data/holdout.json")["held_out"] == ["PH_T001", "PH2_T001"]
    # Passing the runs in the other order keeps each run's own abbreviation.
    other = tmp_path / "m2"
    _write_map(other, [("PH", a), ("PH2", b)])
    mg.merge(other, [b, a])
    ids = [t["id"] for t in _read(other, "data/reconciled_perturbation_dataset.json")["perturbations"]]
    assert ids == ["PH2_T001", "PH_T001"]


def test_sign_conflict_tie_dropped(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "A", "B", 1, "10.1/a")],
                        [_edge("E1", "A", "B", -1, "10.1/c")])
    log = mg.merge(merged, runs)
    (c,) = log["sign_conflicts"]
    assert c["kept"] is None and c["rule"] == "tie_dropped"
    assert _read(merged, "network/network.json")["edges"] == []
    eq = {q["n"]: q for q in _read(merged, "network/algebraic_equations.json")["equations"]}
    assert eq["B"]["a"] == [] and eq["B"]["inh"] == []


def test_new_loop_logged(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "X", "Y")], [_edge("E1", "Y", "X")],
                        tn_nodes=("X", "Y"), ph_nodes=("X", "Y"))
    assert mg.merge(merged, runs)["new_loops"] == [["X", "Y"]]


def test_loop_inside_one_network_is_not_new(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "X", "Y"), _edge("E2", "Y", "X")], [],
                        tn_nodes=("X", "Y"), ph_nodes=("X", "Y"))
    assert mg.merge(merged, runs)["new_loops"] == []


def test_refined_source_read(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [_edge("E1", "A", "Tiller_Number")], [_test("T001", "A")], refined=True)
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("A"), P("Plant_Height")],
                  [_edge("E1", "A", "Plant_Height")], [_test("T001", "A")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    mg.merge(merged, [tn, ph])
    meta = _read(merged, "network/network.json")["metadata"]
    assert meta["phenotype_nodes"] == ["Tiller_Number", "Plant_Height"]


def test_species_mismatch(tmp_path):
    merged, runs = _two(tmp_path, [], [], species="Zea mays")
    with pytest.raises(mg.MergeError, match="species"):
        mg.merge(merged, runs)
    assert not (merged / "network").exists()


def test_same_run_twice(tmp_path):
    merged, runs = _two(tmp_path, [], [])
    with pytest.raises(mg.MergeError, match="twice"):
        mg.merge(merged, [runs[0], runs[0]])
    assert not (merged / "network").exists()


def test_fewer_than_two_and_wrong_name_map(tmp_path):
    merged, runs = _two(tmp_path, [], [])
    with pytest.raises(mg.MergeError, match="two"):
        mg.merge(merged, runs[:1])
    third = make_net(tmp_path, "X_run", "Xtrait", [G("A"), P("Xtrait")], [], [])
    with pytest.raises(mg.MergeError, match="name_map"):
        mg.merge(merged, [runs[0], third])
    (merged / "data" / "name_map.json").unlink()
    with pytest.raises(mg.MergeError, match="name_map"):
        mg.merge(merged, runs)


def test_test_node_missing_from_merge(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")], [],
                  [_test("T001", "Ghost")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("A"), P("Plant_Height")], [], [])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    with pytest.raises(mg.MergeError, match="Ghost"):
        mg.merge(merged, [tn, ph])
    assert not (merged / "network").exists()


def test_validators_run_on_merged(tmp_path):
    import ode_validator
    merged, runs = _two(tmp_path, [_edge("E1", "A", "Tiller_Number")],
                        [_edge("E1", "A", "Plant_Height", -1)])
    mg.merge(merged, runs)
    res = ode_validator.validate_network_silent(str(merged), K=1.0, n=1,
                                                variant={"model": "loglinear"})
    rows = res["detailed_results"]
    assert {r["test_id"]: r["phenotype_node"] for r in rows} == \
        {"TN_T001": "Tiller_Number", "PH_T001": "Plant_Height"}


def test_log_records_absolute_source_dir_for_runs_elsewhere(tmp_path):
    src = tmp_path / "repo_a" / "runs"
    tn = make_net(src, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [_edge("E1", "A", "Tiller_Number")], [_test("T001", "A")])
    ph = make_net(tmp_path / "repo_c", "PH_run", "Plant_Height", [G("B"), P("Plant_Height")],
                  [_edge("E1", "B", "Plant_Height")], [_test("T001", "B")])
    merged = tmp_path / "repo_b" / "merged"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    log = mg.merge(merged, [tn, ph])
    entry = log["source_networks"][0]
    assert entry["run"] == "TN_run" and entry["dir"] == str(tn.resolve())
    assert log["source_networks"][1]["dir"] == str(ph.resolve())
    assert _read(merged, "data/merge_log.json")["source_networks"][0]["dir"] == entry["dir"]


def test_log_counts_grounded_edges_per_source(tmp_path):
    """A source without evidence.json merges with no grounded edge; the log shows it."""
    merged, runs = _two(tmp_path, [_edge("E1", "A", "B"), _edge("E2", "B", "Tiller_Number")],
                        [_edge("E1", "A", "Plant_Height")], judgements_tn={"E2": "unsupported"})
    (runs[1] / "data" / "evidence.json").unlink()
    log = mg.merge(merged, runs)
    assert [s["grounded_edges"] for s in log["source_networks"]] == [1, 0]


def test_corrupt_evidence_refuses_the_merge(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B", -1)])
    (runs[1] / "data" / "evidence.json").write_text('{"edges": [')
    with pytest.raises(mg.MergeError, match="evidence.json"):
        mg.merge(merged, runs)
    assert not (merged / "network").exists()


# ---------------------------------------------------------------------------
# evidence carried into the merged folder
# ---------------------------------------------------------------------------

def _put_evidence(run, edges=(), perturbations=(), papers=None, curated=()):
    """Overwrite a source run's evidence.json and curated_edges.json with full records."""
    d = Path(run) / "data"
    (d / "evidence.json").write_text(json.dumps(
        {"metadata": {}, "edges": list(edges), "perturbations": list(perturbations),
         "papers": papers or {}}))
    (d / "curated_edges.json").write_text(json.dumps(
        {"metadata": {}, "edges": list(curated)}))


def test_merged_evidence_judgement_any_supported(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    _put_evidence(tn, edges=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "doi": "10.1/a",
                              "quote": "q-tn", "judgement": "unsupported"}])
    _put_evidence(ph, edges=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "doi": "10.1/a",
                              "quote": "q-ph", "judgement": "supported"}])
    mg.merge(merged, [tn, ph])
    ev = _read(merged, "data/evidence.json")
    (edge,) = ev["edges"]
    assert edge["eid"] == "M001" and (edge["s"], edge["t"], edge["x"]) == ("A", "B", 1)
    assert edge["judgement"] == "supported"
    assert [(f["net"], f["eid"], f["judgement"]) for f in edge["from"]] == \
        [("TN", "E1", "unsupported"), ("PH", "E1", "supported")]
    assert edge["quote"] == "q-tn" and edge["doi"] == "10.1/a"


def test_merged_evidence_judgement_partial_beats_unsupported(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")],
                            judgements_tn={"E1": "contradicted"}, judgements_ph={"E1": "partial"})
    mg.merge(merged, [tn, ph])
    assert _read(merged, "data/evidence.json")["edges"][0]["judgement"] == "partial"


def test_merged_curated_edges_carry_quotes(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B"),
                                                              _edge("E2", "B", "Plant_Height")])
    _put_evidence(tn, curated=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "d": "10.1/a"}])
    _put_evidence(ph, curated=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "d": "10.1/a",
                                "qt": "sentence from PH"},
                               {"eid": "E2", "s": "B", "t": "Plant_Height", "x": 1,
                                "d": "10.1/b", "qt": "second"}])
    mg.merge(merged, [tn, ph])
    cur = _read(merged, "data/curated_edges.json")
    assert cur["metadata"]["phenotype_nodes"] == ["Tiller_Number", "Plant_Height"]
    assert cur["metadata"]["merged_from"] == ["TN_run", "PH_run"]
    by = {e["eid"]: e for e in cur["edges"]}
    assert set(by) == {"M001", "M002"}
    # the first source record that has a quote supplies it (TN has none here)
    assert by["M001"]["qt"] == "sentence from PH"
    assert by["M002"]["qt"] == "second"
    assert by["M001"]["from"] == [{"net": "TN", "eid": "E1"}, {"net": "PH", "eid": "E1"}]
    assert by["M001"]["dois"] == ["10.1/a"]


def test_merged_evidence_tests_prefixed(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("D14"), P("Tiller_Number")],
                  [_edge("E1", "D14", "Tiller_Number")], [_test("T001", "D14")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("D14b"), P("Plant_Height")],
                  [_edge("E1", "D14b", "Plant_Height")], [_test("T001", "D14b")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)], {"TN": {"D14": "D14_merged"}, "PH": {}})
    _put_evidence(tn, perturbations=[{"id": "T001", "g": "D14", "ng": ["D14"], "m": {"D14": 0.0},
                                      "doi": "10.1/x", "judgement": "supported",
                                      "reader": {"found": {"D14": "dwarf14",
                                                           "Tiller_Number": "branching"}}}],
                  papers={"10.1/x": {"title": "paper x"}})
    _put_evidence(ph, perturbations=[{"id": "T001", "g": "D14b"}],
                  papers={"10.1/x": {"title": "other copy"}, "10.1/y": {"title": "paper y"}})
    mg.merge(merged, [tn, ph])
    ev = _read(merged, "data/evidence.json")
    rows = {r["id"]: r for r in ev["perturbations"]}
    assert set(rows) == {"TN_T001", "PH_T001"}
    t = rows["TN_T001"]
    assert t["g"] == "D14_merged" and t["ng"] == ["D14_merged"] and t["m"] == {"D14_merged": 0.0}
    assert t["reader"]["found"] == {"D14_merged": "dwarf14", "Tiller_Number": "branching"}
    assert t["from"] == {"net": "TN", "id": "T001"}
    assert set(ev["papers"]) == {"10.1/x", "10.1/y"}
    assert ev["papers"]["10.1/x"]["title"] == "paper x"


def test_missing_evidence_is_allowed_and_logged(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    (ph / "data" / "evidence.json").unlink()
    log = mg.merge(merged, [tn, ph])
    assert log["sources_without_evidence"] == ["PH"]
    assert log["sources_without_curated_edges"] == ["TN", "PH"]
    (edge,) = _read(merged, "data/evidence.json")["edges"]
    assert edge["judgement"] == "supported"        # TN's record
    assert [f["net"] for f in edge["from"]] == ["TN", "PH"]
    assert edge["from"][1]["judgement"] == ""


def test_corrupt_curated_edges_refuses_the_merge(tmp_path):
    merged, runs = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    (runs[1] / "data" / "curated_edges.json").write_text('{"edges": [')
    with pytest.raises(mg.MergeError, match="curated_edges.json"):
        mg.merge(merged, runs)
    assert not (merged / "network").exists()


def test_merged_evidence_keeps_previous_doi(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    _put_evidence(tn, edges=[{"eid": "E1", "doi": "10.1/sub", "previous_doi": "10.1/cited",
                              "quote": "q", "judgement": "partial"}])
    _put_evidence(ph, edges=[{"eid": "E1", "doi": "10.1/a", "previous_doi": "",
                              "judgement": "unsupported"}])
    mg.merge(merged, [tn, ph])
    (edge,) = _read(merged, "data/evidence.json")["edges"]
    assert edge["previous_doi"] == "10.1/cited"
    assert edge["from"][0]["doi"] == "10.1/sub" and edge["from"][0]["previous_doi"] == "10.1/cited"
    assert edge["from"][1]["doi"] == "10.1/a" and edge["from"][1]["previous_doi"] == ""


def test_edge_without_any_source_record_has_empty_judgement(tmp_path):
    """No reading yet is an empty judgement (the convention of evidence_prepare), not a new value."""
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    for r in (tn, ph):
        _put_evidence(r)
    mg.merge(merged, [tn, ph])
    (edge,) = _read(merged, "data/evidence.json")["edges"]
    assert edge["judgement"] == ""


def test_evidence_prepare_runs_on_merged_folder(tmp_path):
    import evidence_prepare as ep
    from provenance import Config
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    _put_evidence(tn, curated=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "d": "10.1/a",
                                "qt": "A activates B."}])
    mg.merge(merged, [tn, ph])
    out = tmp_path / "batches"
    p = ep.prepare_network(str(merged), str(out), Config(offline=True), str(tmp_path / "cache.db"),
                           False, 40)
    assert [c["id"] for c in p["claims"] if c["kind"] == "edge"] == ["M001"]


# ---------------------------------------------------------------------------
# KEGG-grounded edges (verification "database", kegg_ground.py) stay grounded
# ---------------------------------------------------------------------------

KEGG = {"organism": "osa", "reactions": ["R00001"], "steps": 1}


def test_kegg_grounded_edge_counts_as_grounded_in_a_sign_conflict(tmp_path):
    """The reader left TN's A -> B unsupported but KEGG grounded it; PH's A -| B is unsupported
    and ungrounded: the grounded sign wins."""
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B", 1)], [_edge("E1", "A", "B", -1)])
    _put_evidence(tn, edges=[{"eid": "E1", "s": "A", "t": "B", "x": 1, "judgement": "unsupported",
                              "verification": "database", "verification_reason": "KEGG osa: R00001",
                              "kegg": KEGG}])
    _put_evidence(ph, edges=[{"eid": "E1", "s": "A", "t": "B", "x": -1, "judgement": "unsupported",
                              "verification": "ungrounded"}])
    log = mg.merge(merged, [tn, ph])
    (c,) = log["sign_conflicts"]
    assert (c["kept"], c["rule"]) == (1, "grounded")


def test_merged_evidence_keeps_the_best_status_and_the_kegg_record(tmp_path):
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B"), _edge("E2", "B", "C")],
                            [_edge("E1", "A", "B"), _edge("E2", "B", "C")])
    _put_evidence(tn, edges=[
        {"eid": "E1", "s": "A", "t": "B", "x": 1, "judgement": "unsupported",
         "verification": "ungrounded", "verification_reason": "not named"},
        {"eid": "E2", "s": "B", "t": "C", "x": 1, "judgement": "unsupported",
         "verification": "database", "verification_reason": "KEGG osa: R00001", "kegg": KEGG}])
    _put_evidence(ph, edges=[
        {"eid": "E1", "s": "A", "t": "B", "x": 1, "judgement": "unsupported",
         "verification": "database", "verification_reason": "KEGG osa: R00002",
         "kegg": {**KEGG, "reactions": ["R00002"]}},
        {"eid": "E2", "s": "B", "t": "C", "x": 1, "judgement": "supported",
         "verification": "co-mentioned", "verification_reason": "quote"}])
    mg.merge(merged, [tn, ph])
    rows = {(e["s"], e["t"]): e for e in _read(merged, "data/evidence.json")["edges"]}
    ab, bc = rows[("A", "B")], rows[("B", "C")]
    # database beats ungrounded, and its KEGG record comes with it
    assert ab["verification"] == "database" and ab["kegg"]["reactions"] == ["R00002"]
    assert ab["verification_reason"] == "KEGG osa: R00002"
    assert [f["verification"] for f in ab["from"]] == ["ungrounded", "database"]
    # co-mentioned beats database; no KEGG record on a co-mentioned row
    assert bc["verification"] == "co-mentioned" and "kegg" not in bc


def test_merged_evidence_without_statuses_gets_none(tmp_path):
    """Source rows without a verification field (older runs): the merged row has none either."""
    merged, (tn, ph) = _two(tmp_path, [_edge("E1", "A", "B")], [_edge("E1", "A", "B")])
    mg.merge(merged, [tn, ph])
    (edge,) = _read(merged, "data/evidence.json")["edges"]
    assert "verification" not in edge and "kegg" not in edge


def test_merged_environment_node_takes_a_labelled_wild_type(tmp_path):
    # the first source has no wild type; a later source's label fills it
    a = make_net(tmp_path, "A_run", "Tiller_Number",
                 [{"id": "Drought", "ty": "E", "src": True}, G("D14"), P("Tiller_Number")],
                 [_edge("E1", "Drought", "D14"), _edge("E2", "D14", "Tiller_Number")],
                 [_test("T001", "D14")])
    b = make_net(tmp_path, "B_run", "Plant_Height",
                 [{"id": "Drought", "ty": "E", "src": True, "wt": ["Well_Watered"]}, G("D14"),
                  P("Plant_Height")],
                 [_edge("E1", "Drought", "D14"), _edge("E2", "D14", "Plant_Height")],
                 [_test("T001", "D14")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", a), ("PH", b)])
    mg.merge(merged, [a, b])
    node = next(n for n in _read(merged, "network/network.json")["nodes"] if n["id"] == "Drought")
    assert node.get("wt") == ["Well_Watered"]


def test_composite_member_in_ng_is_dropped(tmp_path):
    # a test on one member of a composite names the member in ng and the composite in m
    # (rt cm); Arabidopsis flowering 2026-11-27: GAI gof on the DELLA composite was refused
    comp = {"id": "DELLA", "ty": "PC", "mb": ["RGA", "GAI"]}
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [comp, P("Tiller_Number")],
                  [_edge("E1", "DELLA", "Tiller_Number", -1)],
                  [_test("T001", "GAI", ng=["GAI"], m={"DELLA": 2.0}, rt="cm")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("A"), P("Plant_Height")],
                  [_edge("E1", "A", "Plant_Height")], [_test("T001", "A")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    mg.merge(merged, [tn, ph])
    t = _read(merged, "data/reconciled_perturbation_dataset.json")["perturbations"]
    assert any(x["ng"] == [] and x["m"] == {"DELLA": 2.0} and x["g"] == "GAI" for x in t)


def test_ng_name_outside_its_network_never_perturbs_another_networks_node(tmp_path):
    # TN's family test names GW2 in ng; GW2 is a node only in PH: in the merge it must not be
    # simulated for the TN test
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("GWfam"), P("Tiller_Number")],
                  [_edge("E1", "GWfam", "Tiller_Number")],
                  [_test("T001", "GW2", ng=["GW2"], m={"GWfam": 0.997}, rt="fm")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("GW2"), P("Plant_Height")],
                  [_edge("E1", "GW2", "Plant_Height")], [_test("T001", "GW2")])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    mg.merge(merged, [tn, ph])
    t = {x["id"]: x for x in _read(merged, "data/reconciled_perturbation_dataset.json")["perturbations"]}
    assert t["TN_T001"]["ng"] == [] and t["PH_T001"]["ng"] == ["GW2"]


def test_composite_member_in_m_is_still_refused(tmp_path):
    comp = {"id": "DELLA", "ty": "PC", "mb": ["RGA", "GAI"]}
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [comp, P("Tiller_Number")], [],
                  [_test("T001", "GAI", ng=["GAI"], m={"GAI": 2.0})])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("A"), P("Plant_Height")], [], [])
    merged = tmp_path / "m"
    _write_map(merged, [("TN", tn), ("PH", ph)])
    with pytest.raises(mg.MergeError, match="GAI"):
        mg.merge(merged, [tn, ph])
