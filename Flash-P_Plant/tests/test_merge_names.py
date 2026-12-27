"""Candidate node matches across trait networks (merge_names)."""
import json

import pytest

import merge_names as mn
from merge_fixture import make_net


def _src(tmp_path, run, abbr, phenotype, nodes, **kw):
    nodes = [*nodes, {"id": phenotype, "ty": "P"}]
    net = mn.load_source(make_net(tmp_path, run, phenotype, nodes, [], [], **kw))
    net.abbr = abbr
    return net


def _find(cands, a, b):
    for c in cands:
        ids = {m["net"]: m["id"] for m in c["members"]}
        if ids.get("A") == a and ids.get("B") == b:
            return c
    return None


def test_abbreviations_collide():
    assert mn.trait_abbreviations(["Plant_Height", "Panicle_Height", "Tiller_Number"]) == \
        ["PH", "PH2", "TN"]


def test_case_and_prefix_candidates(tmp_path):
    a = _src(tmp_path, "a", "A", "Plant_Height",
             [{"id": "GHD7", "ty": "G", "fn": "GRAIN NUMBER, PLANT HEIGHT AND HEADING DATE 7 (Hd4)"},
              {"id": "SD1", "ty": "G"}])
    b = _src(tmp_path, "b", "B", "Tiller_Number",
             [{"id": "Ghd7", "ty": "G"}, {"id": "OsSD1", "ty": "G"}])
    cands = mn.find_candidates([a, b])
    case = _find(cands, "GHD7", "Ghd7")
    assert case and "case" in case["codes"] and case["auto"] is None
    pref = _find(cands, "SD1", "OsSD1")
    assert pref and "os_prefix" in pref["codes"]


def test_synonym_candidate(tmp_path):
    a = _src(tmp_path, "a", "A", "Plant_Height",
             [{"id": "GHD7", "ty": "G", "fn": "GRAIN NUMBER, PLANT HEIGHT AND HEADING DATE 7 (Hd4)"}])
    b = _src(tmp_path, "b", "B", "Tiller_Number", [{"id": "Hd4", "ty": "G"}])
    c = _find(mn.find_candidates([a, b]), "GHD7", "Hd4")
    assert c and "synonym" in c["codes"]


def test_exact_match_auto_same(tmp_path):
    a = _src(tmp_path, "a", "A", "Plant_Height", [{"id": "D14", "ty": "G"}])
    b = _src(tmp_path, "b", "B", "Tiller_Number", [{"id": "D14", "ty": "G"}])
    c = _find(mn.find_candidates([a, b]), "D14", "D14")
    assert c["cid"] == "C001" and "exact_id" in c["codes"] and c["auto"] == "same"


def test_env_wt_differs_auto_different(tmp_path):
    a = _src(tmp_path, "a", "A", "Plant_Height",
             [{"id": "Nitrogen", "ty": "E", "src": True, "wt": ["Nitrogen"]}])
    b = _src(tmp_path, "b", "B", "Tiller_Number",
             [{"id": "Nitrogen", "ty": "E", "src": True, "wt": ["Low_Nitrogen"]}])
    c = _find(mn.find_candidates([a, b]), "Nitrogen", "Nitrogen")
    assert "env_wt_differs" in c["codes"] and c["auto"] == "different"


def test_two_traits_never_same(tmp_path):
    a = _src(tmp_path, "a", "A", "Tiller_Number", [])
    b = _src(tmp_path, "b", "B", "Tiller_Number", [])
    c = _find(mn.find_candidates([a, b]), "Tiller_Number", "Tiller_Number")
    assert "two_traits" in c["codes"] and c["auto"] == "different"
    b2 = _src(tmp_path, "b2", "B", "Plant_Height", [{"id": "Tiller_Number", "ty": "PR"}])
    c = _find(mn.find_candidates([a, b2]), "Tiller_Number", "Tiller_Number")
    assert "trait_inside" in c["codes"] and c["auto"] is None


def test_reads_best_model(tmp_path):
    d = make_net(tmp_path, "r", "Tiller_Number", [{"id": "Tiller_Number", "ty": "P"}],
                 [], [], refined=True)
    assert mn.load_source(d).phenotype == "Tiller_Number"


def test_load_source_fields_and_cli(tmp_path):
    nodes = [{"id": "D14", "ty": "G"}, {"id": "Tiller_Number", "ty": "P"}]
    edges = [{"eid": "E1", "s": "D14", "t": "Tiller_Number", "x": -1},
             {"eid": "E2", "s": "D14", "t": "Tiller_Number", "x": 1}]
    tests = [{"id": "T001", "g": "D14", "pt": "ko", "ed": "up"}]
    d1 = make_net(tmp_path, "run1", "Tiller_Number", nodes, edges, tests, held=["T001"],
                  judgements={"E2": "unsupported"})
    d2 = make_net(tmp_path, "run2", "Plant_Height",
                  [{"id": "D14", "ty": "G"}, {"id": "Plant_Height", "ty": "P"}], [], [])
    net = mn.load_source(d1)
    assert net.held == {"T001"} and net.grounded_eids == {"E1"}
    assert net.nodes["D14"]["type"] == "GENE" and len(net.edges) == 2 and net.equations
    out = tmp_path / "merged"
    assert mn.main(["candidates", "--out", str(out), str(d1), str(d2)]) == 0
    cand = json.loads((out / "data" / "name_candidates.json").read_text())
    assert cand["networks"] == {"TN": "run1", "PH": "run2"}
    table = json.loads((out / "data" / "node_table.json").read_text())
    assert {r["id"] for r in table["TN"]} == {"D14", "Tiller_Number"}


# ---------------------------------------------------------------------------
# name map
# ---------------------------------------------------------------------------

def _member(net, id_):
    return {"net": net, "id": id_}


def _cand(cid, a, b, auto, codes=("exact_id",)):
    return {"cid": cid, "members": [_member(*a), _member(*b)], "codes": list(codes), "auto": auto}


def _node(id_, ty="GENE", wt=None):
    return {"id": id_, "type": ty, "full_name": "", "description": "", "wild_type": wt,
            "members": None}


def _setup(tmp_path, cands, decisions=None, extra=None, table=None, nets=("DTH", "GY")):
    """Write the three Task 1 / agent files the map reads; return the merged folder.
    A decision without 'members' echoes its candidate's, as the agent is told to."""
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "name_candidates.json").write_text(json.dumps(
        {"networks": {n: f"run_{n}" for n in nets}, "candidates": cands}))
    default = {"DTH": [_node("D14"), _node("GHD7"), _node("RFT1"), _node("Nitrogen", "ENVIRONMENT", [1]),
                       _node("DTH", "PHENOTYPE")],
               "GY": [_node("D14"), _node("Ghd7"), _node("HD3A"), _node("Nitrogen", "ENVIRONMENT", [2]),
                      _node("GY", "PHENOTYPE")]}
    (data / "node_table.json").write_text(json.dumps(table or default))
    members = {c["cid"]: c["members"] for c in cands}
    decisions = [{"members": members[d["cid"]], **d}
                 if isinstance(d, dict) and d.get("cid") in members else d
                 for d in decisions or []]
    (data / "name_decisions.json").write_text(json.dumps(
        {"decisions": decisions, "extra": extra or []}))
    return tmp_path


def _dec(cid, decision, merged_id=None, reason="r"):
    d = {"cid": cid, "decision": decision, "reason": reason}
    if merged_id:
        d["merged_id"] = merged_id
    return d


def _base_cands():
    # Every ID the default table shares across networks has a candidate, as find_candidates
    # guarantees; the final-ID check refuses two unrelated nodes under one ID.
    return [_cand("C001", ("DTH", "D14"), ("GY", "D14"), "same"),
            _cand("C002", ("DTH", "GHD7"), ("GY", "Ghd7"), None, ["case"]),
            _cand("C003", ("DTH", "Nitrogen"), ("GY", "Nitrogen"), "different",
                  ["exact_id", "env_wt_differs"])]


def test_map_auto_and_agent(tmp_path):
    d = _setup(tmp_path, _base_cands(), [_dec("C002", "same", "Ghd7")])
    m = mn.build_name_map(d)
    assert m["networks"] == {"DTH": "run_DTH", "GY": "run_GY"}
    assert m["rename"]["DTH"]["GHD7"] == "Ghd7"
    assert m["rename"]["GY"]["Ghd7"] == "Ghd7"
    assert m["rename"]["DTH"]["D14"] == "D14" and m["rename"]["GY"]["D14"] == "D14"
    by = {x["cid"]: x["by"] for x in m["decisions"]}
    assert by == {"C001": "script", "C002": "agent", "C003": "script"}


def test_undecided_kept_apart(tmp_path):
    m = mn.build_name_map(_setup(tmp_path, _base_cands()))
    c2 = next(x for x in m["decisions"] if x["cid"] == "C002")
    assert c2["decision"] == "different" and c2["reason"] == "no decision: kept apart"
    assert "GHD7" not in m["rename"]["DTH"]


def test_different_same_id_suffixed(tmp_path):
    cands = [_cand("C001", ("DTH", "Nitrogen"), ("GY", "Nitrogen"), "different",
                   ["exact_id", "env_wt_differs"]),
             _cand("C002", ("DTH", "D14"), ("GY", "D14"), "same")]
    m = mn.build_name_map(_setup(tmp_path, cands))
    assert m["rename"]["DTH"]["Nitrogen"] == "Nitrogen_DTH"
    assert m["rename"]["GY"]["Nitrogen"] == "Nitrogen_GY"


def test_agent_different_overrides_auto_same(tmp_path):
    m = mn.build_name_map(_setup(tmp_path, _base_cands(), [_dec("C001", "different")]))
    assert m["rename"]["DTH"]["D14"] == "D14_DTH" and m["rename"]["GY"]["D14"] == "D14_GY"


def test_agent_cannot_merge_env_wt(tmp_path):
    cands = [_cand("C001", ("DTH", "Nitrogen"), ("GY", "Nitrogen"), "different",
                   ["exact_id", "env_wt_differs"])]
    with pytest.raises(mn.NameMapError, match="C001"):
        mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "same", "Nitrogen")]))


def test_agent_cannot_merge_traits(tmp_path):
    cands = [_cand("C001", ("DTH", "DTH"), ("GY", "GY"), "different", ["case", "two_traits"])]
    with pytest.raises(mn.NameMapError, match="C001"):
        mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "same", "DTH")]))


def test_extra_phenotype_merge_refused(tmp_path):
    extra = [{"members": [_member("DTH", "DTH"), _member("GY", "GY")], "decision": "same",
              "merged_id": "DTH", "reason": "r"}]
    with pytest.raises(mn.NameMapError, match="extra"):
        mn.build_name_map(_setup(tmp_path, [], extra=extra))


def test_merged_id_collision(tmp_path):
    table = {"DTH": [_node("HD3A"), _node("RFT1"), _node("DTH", "PHENOTYPE")],
             "GY": [_node("Hd3a"), _node("GY", "PHENOTYPE")]}
    cands = [_cand("C001", ("DTH", "HD3A"), ("GY", "Hd3a"), None, ["case"])]
    with pytest.raises(mn.NameMapError, match="RFT1"):
        mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "same", "RFT1")], table=table))


def test_unknown_cid_and_member(tmp_path):
    with pytest.raises(mn.NameMapError, match="C999"):
        mn.build_name_map(_setup(tmp_path, _base_cands(), [_dec("C999", "different")]))
    extra = [{"members": [_member("DTH", "NOPE"), _member("GY", "Ghd7")], "decision": "same",
              "merged_id": "X", "reason": "r"}]
    with pytest.raises(mn.NameMapError, match="NOPE"):
        mn.build_name_map(_setup(tmp_path, [], extra=extra))


def test_same_needs_merged_id(tmp_path):
    with pytest.raises(mn.NameMapError, match="C002"):
        mn.build_name_map(_setup(tmp_path, _base_cands(), [_dec("C002", "same")]))


def test_three_networks_transitive(tmp_path):
    cands = [_cand("C001", ("A", "X"), ("B", "X"), "same"),
             _cand("C002", ("A", "X"), ("C", "X"), "same"),
             _cand("C003", ("B", "X"), ("C", "X"), "same")]
    table = {n: [_node("X"), _node(n + "T", "PHENOTYPE")] for n in "ABC"}
    m = mn.build_name_map(_setup(tmp_path, cands, table=table, nets=("A", "B", "C")))
    assert all(m["rename"][n]["X"] == "X" for n in "ABC")


def test_transitive_conflicting_merged_ids(tmp_path):
    cands = [_cand("C001", ("A", "X"), ("B", "x"), None, ["case"]),
             _cand("C002", ("A", "X"), ("C", "Y"), None, ["synonym"])]
    table = {"A": [_node("X"), _node("AT", "PHENOTYPE")], "B": [_node("x"), _node("BT", "PHENOTYPE")],
             "C": [_node("Y"), _node("CT", "PHENOTYPE")]}
    dec = [_dec("C001", "same", "X"), _dec("C002", "same", "Z")]
    with pytest.raises(mn.NameMapError, match="C001.*C002|C002.*C001"):
        mn.build_name_map(_setup(tmp_path, cands, dec, table=table, nets=("A", "B", "C")))


def test_map_cli(tmp_path):
    d = _setup(tmp_path, _base_cands(), [_dec("C002", "same", "Ghd7")])
    assert mn.main(["map", str(d)]) == 0
    assert json.loads((d / "data" / "name_map.json").read_text())["rename"]["GY"]["Ghd7"] == "Ghd7"


def test_env_collision_uses_final_ids(tmp_path):
    # X is an environment node in A, B, C; B's wild type differs, so only A and C merge.
    cands = [_cand("C001", ("A", "X"), ("B", "X"), "different", ["exact_id", "env_wt_differs"]),
             _cand("C002", ("A", "X"), ("C", "X"), "same"),
             _cand("C003", ("B", "X"), ("C", "X"), "different", ["exact_id", "env_wt_differs"])]
    wt = {"A": [1], "B": [2], "C": [1]}
    table = {n: [_node("X", "ENVIRONMENT", wt[n]), _node(n + "T", "PHENOTYPE")] for n in "ABC"}
    m = mn.build_name_map(_setup(tmp_path, cands, table=table, nets=("A", "B", "C")))
    assert m["rename"]["A"]["X"] == "X" and m["rename"]["C"]["X"] == "X"
    assert m["rename"]["B"]["X"] == "X_B"


def _abc_same(tmp_path, decisions):
    cands = [_cand("C001", ("A", "X"), ("B", "X"), "same"),
             _cand("C002", ("A", "X"), ("C", "X"), "same"),
             _cand("C003", ("B", "X"), ("C", "X"), "same")]
    table = {n: [_node("X"), _node(n + "T", "PHENOTYPE")] for n in "ABC"}
    return mn.build_name_map(_setup(tmp_path, cands, decisions, table=table, nets=("A", "B", "C")))


def test_different_inside_same_set_refused(tmp_path):
    with pytest.raises(mn.NameMapError, match="C001"):
        _abc_same(tmp_path, [_dec("C001", "different")])


def test_agent_group_overrides_auto_same(tmp_path):
    m = mn.build_name_map(_setup(tmp_path, _base_cands(), [_dec("C001", "group")]))
    assert next(x for x in m["decisions"] if x["cid"] == "C001")["decision"] == "group"
    assert m["rename"]["DTH"]["D14"] == "D14_DTH"


def test_malformed_decisions_name_the_entry(tmp_path):
    with pytest.raises(mn.NameMapError, match="C002"):
        mn.build_name_map(_setup(tmp_path, _base_cands(), [{"cid": "C002", "reason": "r"}]))
    with pytest.raises(mn.NameMapError, match="extra 1"):
        mn.build_name_map(_setup(tmp_path, [], extra=[{"decision": "same", "merged_id": "X"}]))


# ---------------------------------------------------------------------------
# I1 (ruling J): a node shared by three networks sits in several pairwise candidates
# ---------------------------------------------------------------------------

def _ghd7_three(tmp_path, decisions):
    """A:GHD7, B:Ghd7, C:Ghd7. B-C is an exact-ID auto 'same'; A meets each by case."""
    cands = [_cand("C001", ("A", "GHD7"), ("B", "Ghd7"), None, ["case"]),
             _cand("C002", ("A", "GHD7"), ("C", "Ghd7"), None, ["case"]),
             _cand("C003", ("B", "Ghd7"), ("C", "Ghd7"), "same")]
    table = {"A": [_node("GHD7"), _node("AT", "PHENOTYPE")],
             "B": [_node("Ghd7"), _node("BT", "PHENOTYPE")],
             "C": [_node("Ghd7"), _node("CT", "PHENOTYPE")]}
    return mn.build_name_map(_setup(tmp_path, cands, decisions, table=table, nets=("A", "B", "C")))


def test_agent_merged_id_replaces_exact_match_default(tmp_path):
    m = _ghd7_three(tmp_path, [_dec("C001", "same", "GHD7"), _dec("C002", "same", "GHD7")])
    assert m["rename"]["A"]["GHD7"] == "GHD7"
    assert m["rename"]["B"]["Ghd7"] == "GHD7" and m["rename"]["C"]["Ghd7"] == "GHD7"
    c3 = next(x for x in m["decisions"] if x["cid"] == "C003")
    assert c3["decision"] == "same" and c3["merged_id"] == "GHD7"


def test_undecided_candidate_joined_via_other_decisions(tmp_path):
    m = _ghd7_three(tmp_path, [_dec("C001", "same", "GHD7")])
    assert {m["rename"][n].get(i) for n, i in (("A", "GHD7"), ("B", "Ghd7"), ("C", "Ghd7"))} \
        == {"GHD7"}
    c2 = next(x for x in m["decisions"] if x["cid"] == "C002")
    assert c2["decision"] == "same" and c2["reason"] == "joined via other decisions"
    assert c2["merged_id"] == "GHD7"


def test_two_agent_merged_ids_disagree(tmp_path):
    with pytest.raises(mn.NameMapError, match="C001.*C002|C002.*C001"):
        _ghd7_three(tmp_path, [_dec("C001", "same", "GHD7"), _dec("C002", "same", "Ghd7")])


def test_agent_different_inside_joined_set_still_refused(tmp_path):
    with pytest.raises(mn.NameMapError, match="C002"):
        _ghd7_three(tmp_path, [_dec("C001", "same", "GHD7"), _dec("C002", "different")])


# ---------------------------------------------------------------------------
# I2: malformed inputs are errors, not empty files
# ---------------------------------------------------------------------------

def test_corrupt_decisions_json_refused(tmp_path):
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "name_decisions.json").write_text('{"decisions": [],}')
    with pytest.raises(mn.NameMapError, match="name_decisions.json"):
        mn.build_name_map(d)


def test_missing_input_files_refused(tmp_path):
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "name_decisions.json").unlink()
    with pytest.raises(mn.NameMapError, match="name_decisions.json"):
        mn.build_name_map(d)
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "node_table.json").unlink()
    with pytest.raises(mn.NameMapError, match="node_table.json"):
        mn.build_name_map(d)


def test_wrong_top_level_types_refused(tmp_path):
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "name_decisions.json").write_text("[]")
    with pytest.raises(mn.NameMapError, match="name_decisions.json"):
        mn.build_name_map(d)
    (d / "data" / "name_decisions.json").write_text('{"decisions": {}}')
    with pytest.raises(mn.NameMapError, match="name_decisions.json"):
        mn.build_name_map(d)
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "name_candidates.json").write_text('{"networks": {}, "candidates": {}}')
    with pytest.raises(mn.NameMapError, match="name_candidates.json"):
        mn.build_name_map(d)
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "node_table.json").write_text('{"DTH": {}}')
    with pytest.raises(mn.NameMapError, match="node_table.json"):
        mn.build_name_map(d)


def test_duplicate_cid_refused(tmp_path):
    with pytest.raises(mn.NameMapError, match="C002"):
        mn.build_name_map(_setup(tmp_path, _base_cands(),
                                 [_dec("C002", "same", "Ghd7"), _dec("C002", "different")]))


def test_corrupt_evidence_json_is_an_error(tmp_path):
    d = make_net(tmp_path, "r", "Tiller_Number", [{"id": "Tiller_Number", "ty": "P"}], [], [])
    (d / "data" / "evidence.json").write_text('{"edges": [')
    with pytest.raises(mn.SourceError, match="evidence.json"):
        mn.load_source(d)
    # a missing evidence file stays allowed: no edge is grounded
    (d / "data" / "evidence.json").unlink()
    assert mn.load_source(d).grounded_eids == set()


# ---------------------------------------------------------------------------
# I3 (ruling K): a decision echoes its candidate's members
# ---------------------------------------------------------------------------

def test_decision_members_must_match_its_cid(tmp_path):
    stale = {**_dec("C002", "same", "Ghd7"),
             "members": [_member("DTH", "RFT1"), _member("GY", "HD3A")]}
    with pytest.raises(mn.NameMapError, match="C002"):
        mn.build_name_map(_setup(tmp_path, _base_cands(), [stale]))


def test_decision_members_order_insensitive(tmp_path):
    flipped = {**_dec("C002", "same", "Ghd7"),
               "members": [_member("GY", "Ghd7"), _member("DTH", "GHD7")]}
    m = mn.build_name_map(_setup(tmp_path, _base_cands(), [flipped]))
    assert m["rename"]["DTH"]["GHD7"] == "Ghd7"


def test_decision_without_members_refused(tmp_path):
    d = _setup(tmp_path, _base_cands())
    (d / "data" / "name_decisions.json").write_text(json.dumps(
        {"decisions": [_dec("C002", "same", "Ghd7")], "extra": []}))
    with pytest.raises(mn.NameMapError, match="C002.*members"):
        mn.build_name_map(d)


# ---------------------------------------------------------------------------
# minors
# ---------------------------------------------------------------------------

def test_number_tokens_are_not_synonyms(tmp_path):
    """M2: '1.0' in two environment full names is not a shared gene symbol."""
    a = _src(tmp_path, "a", "A", "Plant_Height",
             [{"id": "Nitrogen_Supply", "ty": "E", "src": True, "wt": ["Nitrogen_Supply"],
               "fn": "Nitrogen supply (1.0 = field rate)"}])
    b = _src(tmp_path, "b", "B", "Tiller_Number",
             [{"id": "Light", "ty": "E", "src": True, "wt": ["Light"],
               "fn": "Light intensity (1.0 = full sun)"}])
    assert _find(mn.find_candidates([a, b]), "Nitrogen_Supply", "Light") is None


def test_candidates_refuse_species_mismatch_and_same_run_twice(tmp_path, capsys):
    """M3: checked before the agent spends budget."""
    d1 = make_net(tmp_path, "run1", "Tiller_Number", [{"id": "Tiller_Number", "ty": "P"}], [], [])
    d2 = make_net(tmp_path, "run2", "Plant_Height", [{"id": "Plant_Height", "ty": "P"}], [], [],
                  species="Zea mays")
    out = tmp_path / "merged"
    assert mn.main(["candidates", "--out", str(out), str(d1), str(d2)]) == 1
    assert "species" in capsys.readouterr().err
    assert not (out / "data" / "name_candidates.json").exists()
    assert mn.main(["candidates", "--out", str(out), str(d1), str(d1)]) == 1
    assert "twice" in capsys.readouterr().err
    assert not (out / "data" / "name_candidates.json").exists()


def _trait_inside(tmp_path, decision):
    """A's trait Tiller_Number against B's process node of the same ID."""
    table = {"A": [_node("Tiller_Number", "PHENOTYPE")],
             "B": [_node("Tiller_Number", "PROCESS"), _node("BT", "PHENOTYPE")]}
    cands = [_cand("C001", ("A", "Tiller_Number"), ("B", "Tiller_Number"), None,
                   ["exact_id", "trait_inside"])]
    return mn.build_name_map(_setup(tmp_path, cands, [decision], table=table, nets=("A", "B")))


def test_kept_apart_trait_pair_suffixes_only_the_non_trait(tmp_path):
    """M4 (ruling L): PHENOTYPE nodes are never renamed."""
    m = _trait_inside(tmp_path, _dec("C001", "different"))
    assert "Tiller_Number" not in m["rename"]["A"]
    assert m["rename"]["B"]["Tiller_Number"] == "Tiller_Number_B"


def test_merge_into_trait_keeps_the_trait_id(tmp_path):
    table = {"A": [_node("Tillering", "PHENOTYPE")],
             "B": [_node("Tiller_Outgrowth", "PROCESS"), _node("BT", "PHENOTYPE")]}
    cands = [_cand("C001", ("A", "Tillering"), ("B", "Tiller_Outgrowth"), None,
                   ["synonym", "trait_inside"])]
    with pytest.raises(mn.NameMapError, match="PHENOTYPE"):
        mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "same", "Tiller_Outgrowth")],
                                 table=table, nets=("A", "B")))
    m = mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "same", "Tillering")],
                                 table=table, nets=("A", "B")))
    assert m["rename"]["B"]["Tiller_Outgrowth"] == "Tillering"
    assert m["rename"]["A"].get("Tillering", "Tillering") == "Tillering"


def test_two_traits_with_one_id_refused(tmp_path):
    """Two PHENOTYPE nodes cannot be renamed apart, so one ID for both cannot be merged."""
    table = {"A": [_node("Tiller_Number", "PHENOTYPE")], "B": [_node("Tiller_Number", "PHENOTYPE")]}
    cands = [_cand("C001", ("A", "Tiller_Number"), ("B", "Tiller_Number"), "different",
                   ["exact_id", "two_traits"])]
    with pytest.raises(mn.NameMapError, match="Tiller_Number"):
        mn.build_name_map(_setup(tmp_path, cands, table=table, nets=("A", "B")))


def test_suffixed_id_colliding_with_existing_node(tmp_path):
    """M5: X kept apart becomes X_A and X_B, but B already has a node X_A."""
    table = {"A": [_node("X"), _node("AT", "PHENOTYPE")],
             "B": [_node("X"), _node("X_A"), _node("BT", "PHENOTYPE")]}
    cands = [_cand("C001", ("A", "X"), ("B", "X"), "same")]
    with pytest.raises(mn.NameMapError, match="X_A"):
        mn.build_name_map(_setup(tmp_path, cands, [_dec("C001", "different")],
                                 table=table, nets=("A", "B")))


@pytest.mark.parametrize("bad", ["GHD 7", "7GHD", "GHD7\n", "Ghd7;"])
def test_merged_id_must_be_a_legal_node_id(tmp_path, bad):
    """M6: the node-ID rule of check_network_structure (gene symbols, the widest)."""
    with pytest.raises(mn.NameMapError, match="C002.*legal"):
        mn.build_name_map(_setup(tmp_path, _base_cands(), [_dec("C002", "same", bad)]))


def test_env_unlabelled_wt_is_not_different(tmp_path):
    # a missing wild type is unknown, not a different condition (rice DTH/TN Drought had none,
    # GS/GY Well_Watered; 2026-11-26): exact IDs still auto-merge
    a = _src(tmp_path, "a", "A", "Plant_Height", [{"id": "Drought", "ty": "E", "src": True}])
    b = _src(tmp_path, "b", "B", "Tiller_Number",
             [{"id": "Drought", "ty": "E", "src": True, "wt": ["Well_Watered"]}])
    c = _find(mn.find_candidates([a, b]), "Drought", "Drought")
    assert "env_wt_differs" not in c["codes"] and c["auto"] == "same"


def test_env_unlabelled_wt_merges_with_labelled(tmp_path):
    table = {"DTH": [_node("Drought", "ENVIRONMENT", None), _node("DTH", "PHENOTYPE")],
             "GY": [_node("Drought", "ENVIRONMENT", ["Well_Watered"]), _node("GY", "PHENOTYPE")]}
    cands = [_cand("C001", ("DTH", "Drought"), ("GY", "Drought"), "same")]
    m = mn.build_name_map(_setup(tmp_path, cands, [], table=table))
    assert m["rename"]["DTH"]["Drought"] == m["rename"]["GY"]["Drought"] == "Drought"


def test_candidates_carry_descriptions_and_gene_index(tmp_path):
    d1 = make_net(tmp_path, "run1", "Tiller_Number",
                  [{"id": "D14", "ty": "G", "fn": "DWARF14"}, {"id": "ABA", "ty": "H"},
                   {"id": "Tiller_Number", "ty": "P"}], [], [])
    d2 = make_net(tmp_path, "run2", "Plant_Height",
                  [{"id": "OsD14", "ty": "G", "fn": "DWARF14 strigolactone receptor"},
                   {"id": "Plant_Height", "ty": "P"}], [], [])
    out = tmp_path / "merged"
    assert mn.main(["candidates", "--out", str(out), str(d1), str(d2)]) == 0
    cand = json.loads((out / "data" / "name_candidates.json").read_text())
    c = next(c for c in cand["candidates"] if {m["id"] for m in c["members"]} == {"D14", "OsD14"})
    assert [a["full_name"] for a in c["about"]] == ["DWARF14", "DWARF14 strigolactone receptor"]
    assert all(set(m) == {"net", "id"} for m in c["members"])          # members untouched
    assert {(g["net"], g["id"]) for g in cand["gene_index"]} == {("TN", "D14"), ("PH", "OsD14")}
