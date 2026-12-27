"""Merge diagnostics on a repair work folder (merge_diagnose): added-input ablation and the
redundant-shortcut finder."""
import json

import merge_diagnose as md
import merge_repair as mr
import merge_score as ms
from merge_fixture import make_net
from test_merge_score import G, P, _edge, _merged, _test

OE = dict(pt="oe", m={"IPA1": 5.0})


def tiller_work(tmp_path):
    """The rice D53 / IPA1 case in miniature.

    TN: D53 -> Bud, D53 -| IPA1, IPA1 -> TB1, TB1 -| Bud -> Tiller_Number, and a side module
    X -> W -> Tiller_Number, X -| V -> Tiller_Number whose two tests (X overexpressed up, X
    knocked out down) are right only when activation outweighs inhibition (K > 1 in the
    log-linear model), so every sweep picks K > 1.
    PH: IPA1 -> D53 -> Plant_Height and IPA1 -> Plant_Height (an edge into a trait with a
    same-sign longer route, which the shortcut finder must not list).

    TN_T001 (IPA1 overexpressed, tillers down) is right on TN alone (IPA1 -> TB1 -| Bud) and
    wrong merged: IPA1 -> D53 -> Bud outweighs the mechanism at K > 1."""
    tn = make_net(tmp_path, "TN_run", "Tiller_Number",
                  [G("D53"), G("IPA1"), G("TB1"), G("Bud"), G("X"), G("W"), G("V"),
                   P("Tiller_Number")],
                  [_edge("E1", "D53", "Bud"), _edge("E2", "D53", "IPA1", -1),
                   _edge("E3", "IPA1", "TB1"), _edge("E4", "TB1", "Bud", -1),
                   _edge("E5", "Bud", "Tiller_Number"), _edge("E6", "X", "W"),
                   _edge("E7", "W", "Tiller_Number"), _edge("E8", "X", "V", -1),
                   _edge("E9", "V", "Tiller_Number")],
                  [_test("T001", "IPA1", ed="dn", **OE),
                   _test("T002", "X", ed="up", pt="oe", m={"X": 5.0}),
                   _test("T003", "X", ed="dn")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("IPA1"), G("D53"), P("Plant_Height")],
                  [_edge("E1", "IPA1", "D53"), _edge("E2", "D53", "Plant_Height"),
                   _edge("E3", "IPA1", "Plant_Height")],
                  [_test("T001", "D53", ed="up", pt="oe", m={"D53": 5.0})])
    merged = _merged(tmp_path, tn, ph)
    assert ms.main([str(merged)]) == 0
    work = mr.prepare(merged)
    plan = json.loads((work / "data" / "repair_targets.json").read_text())
    assert [t["test_id"] for t in plan["targets"]] == ["TN_T001"], plan
    return work


def test_shortcut_marked_when_path_uses_added_edge(tmp_path):
    work = tiller_work(tmp_path)
    found = md.find_shortcuts(work)
    by_edge = {(r["s"], r["t"]): r for r in found}
    row = by_edge[("D53", "Bud")]
    # the path is all TN edges; the loop D53 -| IPA1 -> D53 through its first edge holds PH's
    # IPA1 -> D53, which TN (the shortcut's own network) never had
    assert row["path"] == ["D53", "IPA1", "TB1", "Bud"]
    assert row["x"] == 1 and row["marked"] is True
    assert row["on_target_route"] == ["TN_T001"]
    # IPA1 -> Plant_Height has the same-sign route IPA1 -> D53 -> Plant_Height but goes into
    # a trait node; no edge into a trait is ever listed
    traits = {"Tiller_Number", "Plant_Height"}
    assert not [r for r in found if r["t"] in traits]
    assert set(by_edge) == {("D53", "Bud")}


def test_shortcut_unmarked_when_route_is_the_networks_own(tmp_path):
    """A shortcut whose path and loops lie inside its own source network is not marked."""
    work = tiller_work(tmp_path)
    net = json.loads((work / "network" / "network.json").read_text())
    curated = json.loads((work / "data" / "curated_edges.json").read_text())
    # call PH's IPA1 -> D53 a TN edge too: nothing on the route is then new to TN
    for doc in (net, curated):
        for e in doc["edges"]:
            if (e["s"], e["t"]) == ("IPA1", "D53"):
                e["from"].append({"net": "TN", "eid": "E99"})
    (work / "network" / "network.json").write_text(json.dumps(net))
    (work / "data" / "curated_edges.json").write_text(json.dumps(curated))
    row = next(r for r in md.find_shortcuts(work) if (r["s"], r["t"]) == ("D53", "Bud"))
    assert row["marked"] is False


def test_ablation_ranks_the_culprit(tmp_path):
    work = tiller_work(tmp_path)
    rows = md.ablate_added_inputs(work)
    top = rows[0]
    assert (top["trait"], top["node"], top["added_inputs"]) == ("Tiller_Number", "D53", ["IPA1"])
    assert top["targets_put_right"] >= 1 and top["shown_newly_wrong"] == 0
    # PH's IPA1 gained D53 -| IPA1 from TN; removing it leaves the flip in place
    ipa1 = next(r for r in rows if (r["trait"], r["node"]) == ("Plant_Height", "IPA1"))
    assert ipa1["added_inputs"] == ["D53"] and ipa1["targets_put_right"] == 0
    scores = [r["targets_put_right"] - r["shown_newly_wrong"] for r in rows]
    assert scores == sorted(scores, reverse=True)


def test_diagnose_cli_writes_file_and_short_summary(tmp_path, capsys):
    work = tiller_work(tmp_path)
    capsys.readouterr()
    assert md.main([str(work)]) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) <= 40
    assert "D53" in out and "accuracy" not in out.lower()
    data = json.loads((work / "data" / "merge_diagnosis.json").read_text())
    assert data["ablation"][0]["node"] == "D53"
    assert [(r["s"], r["t"]) for r in data["shortcuts"]] == [("D53", "Bud")]


def test_diagnose_refuses_merged_folder(tmp_path):
    folder = tmp_path / "Merged_x"
    (folder / "network").mkdir(parents=True)
    assert md.main([str(folder)]) == 2
    assert not (folder / "data" / "merge_diagnosis.json").exists()
