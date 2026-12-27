"""Merge repair work folder (merge_repair.prepare) and the agent commands validate and decide."""
import csv
import json
import re
import shutil
from pathlib import Path

import pytest

import merge_repair as mr
import merge_score as ms
from merge_fixture import make_net
from test_merge_score import G, P, _edge, _merged, _test

HELD = "TN_T002"


def _scored_merge(tmp_path):
    """TN: G and Hub both activate the trait; PH: G inhibits Hub. TN_T001 (shown) and TN_T002
    (held) both expect no change when G is overexpressed: right on TN alone, flipped by the
    merge (test_merge_score FLIPS, 'nc'). TN_T003 duplicates TN_T001 and is never scored."""
    oe = dict(pt="oe", m={"G": 5.0})
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("G"), G("Hub"), P("Tiller_Number")],
                  [_edge("E1", "G", "Tiller_Number"), _edge("E2", "Hub", "Tiller_Number")],
                  [_test("T001", "G", ed="nc", **oe), _test("T002", "G", ed="nc", **oe),
                   _test("T003", "G", ed="nc", fl=["duplicate_of:T001"], **oe)],
                  held=["T002"])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("G"), G("Hub"), P("Plant_Height")],
                  [_edge("E1", "G", "Hub", -1), _edge("E2", "Hub", "Plant_Height")],
                  [_test("T001", "G", ed="up")])
    merged = _merged(tmp_path, tn, ph)
    # the toy source runs carry no test evidence; the real merged file has one row per test
    path = merged / "data" / "evidence.json"
    evidence = json.loads(path.read_text())
    evidence["perturbations"] = [{"id": i, "from": {"net": i[:2], "id": i[3:]}, "reader": {}}
                                 for i in ("TN_T001", "TN_T002", "TN_T003", "PH_T001")]
    path.write_text(json.dumps(evidence))
    assert ms.main([str(merged)]) == 0
    return merged


def _fresh(tmp_path):
    return _scored_merge(tmp_path)


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_prepare_drops_held_back_everywhere(tmp_path):
    merged = _fresh(tmp_path)
    assert HELD in {t["id"] for t in _json(merged / "data" / "reconciled_perturbation_dataset.json")["perturbations"]}
    assert HELD in (merged / "data" / "evidence.json").read_text()
    assert HELD in (merged / "validation" / "merge_scores.csv").read_text()
    work = mr.prepare(merged)
    assert work == merged.parent / "Repair_merged"
    token = re.compile(rf"(?<![A-Za-z0-9_]){HELD}(?![A-Za-z0-9_])")
    for path in work.rglob("*"):
        if path.is_file():
            assert not token.search(path.read_text(encoding="utf-8", errors="ignore")), path
    assert _json(work / "data" / "holdout.json") == {"fraction": 0.0, "held_out": []}
    tests = _json(work / "data" / "reconciled_perturbation_dataset.json")
    assert {t["id"] for t in tests["perturbations"]} == {"TN_T001", "TN_T003", "PH_T001"}
    assert tests["metadata"]["total_tested"] == 3
    assert not (work / "validation" / "merge_scores.csv").exists()
    assert {r["id"] for r in _json(work / "data" / "evidence.json")["perturbations"]} == {
        "TN_T001", "TN_T003", "PH_T001"}
    marker = _json(work / "data" / "repair_marker.json")
    assert marker["merged_dir"] == str(merged.resolve()) and marker["prepared"]
    assert mr.is_work_folder(work) and not mr.is_work_folder(merged)
    for name in ("merge_log.json", "name_map.json", "curated_edges.json"):
        assert (work / "data" / name).is_file()


def test_prepare_targets_are_merge_broken_shown(tmp_path):
    work = mr.prepare(_fresh(tmp_path))
    plan = _json(work / "data" / "repair_targets.json")
    assert [t["test_id"] for t in plan["targets"]] == ["TN_T001"]
    target = plan["targets"][0]
    assert target["trait"] == "Tiller_Number" and target["expected"] == "unchanged"
    assert target["single_pred"] == "unchanged" and target["merged_pred"] == "increased"
    assert target["new_edges_on_paths"] == ["G>Hub"]
    # held (TN_T002) and unscored (TN_T003) tests are not in the fixed set
    assert sorted(plan["fixed_set"]) == ["PH_T001", "TN_T001"]


def test_prepare_refuses_existing(tmp_path):
    merged = _fresh(tmp_path)
    mr.prepare(merged)
    with pytest.raises(mr.RepairError, match="already exists"):
        mr.prepare(merged)
    other = tmp_path / "second"
    other_merged = _scored_merge(other)
    (other_merged / "refinement").mkdir()
    with pytest.raises(mr.RepairError, match="refinement"):
        mr.prepare(other_merged)
    assert not (other / "Repair_merged").exists()


def test_prepare_makes_iteration_0(tmp_path):
    work = mr.prepare(_fresh(tmp_path))
    it = work / "refinement" / "iteration_0"
    assert (it / "equations_snapshot.json").is_file()
    results = _json(it / "ode_validation_results.json")
    assert {r["test_id"] for r in results["detailed_results"]} <= {"TN_T001", "PH_T001"}
    assert (work / "validation" / "ode_sensitivity_results.json").is_file()


def test_prepare_keeps_flag_naming_a_held_test(tmp_path):
    """Ruling T: a shown test's duplicate_of/twin flag may name a held test; only held records
    are barred."""
    merged = _fresh(tmp_path)
    path = merged / "data" / "reconciled_perturbation_dataset.json"
    data = _json(path)
    next(t for t in data["perturbations"] if t["id"] == "PH_T001")["fl"] = [f"twin:{HELD}"]
    path.write_text(json.dumps(data))
    work = mr.prepare(merged)
    kept = _json(work / "data" / "reconciled_perturbation_dataset.json")["perturbations"]
    assert next(t for t in kept if t["id"] == "PH_T001")["fl"] == [f"twin:{HELD}"]
    held = {HELD}
    for path in work.rglob("*.json"):
        assert not mr._held_records(_json(path), held), path


def test_leak_guard_refuses_a_held_record(tmp_path, monkeypatch):
    """A held record in a copied file or a validator output stops prepare and leaves no folder."""
    merged = _fresh(tmp_path)
    real = mr._run_ode_validator

    def leaky(work):
        real(work)
        path = work / "validation" / "ode_validation_results.json"
        data = _json(path)
        data["detailed_results"].append({"test_id": HELD, "expected_direction": "unchanged"})
        path.write_text(json.dumps(data))

    monkeypatch.setattr(mr, "_run_ode_validator", leaky)
    with pytest.raises(mr.RepairError, match="ode_validation_results.json"):
        mr.prepare(merged)
    assert not (merged.parent / "Repair_merged").exists()


def test_prepare_keeps_only_papers_of_shown_tests_and_edges(tmp_path):
    """Item 3: a paper (title, abstract) cited only by a held-back test would tell the agent
    that test's result. Only papers a kept edge row or a shown test row cites (doi or
    previous_doi, case aside) are copied."""
    merged = _fresh(tmp_path)
    path = merged / "data" / "evidence.json"
    evidence = _json(path)
    dois = {"TN_T001": ("10.1/Shown", ""), "TN_T002": ("10.1/held", "10.1/held-cited"),
            "TN_T003": ("10.1/sub", "10.1/both")}
    for row in evidence["perturbations"]:
        row["doi"], row["previous_doi"] = dois.get(row["id"], ("", ""))
    evidence["perturbations"].append({"id": "TN_T002", "doi": "10.1/both", "previous_doi": ""})
    edge_dois = {e["doi"] for e in evidence["edges"]}
    assert edge_dois == {"10.1/a"}
    evidence["papers"] = {d: {"title": d, "abstract": "..."} for d in (
        "10.1/shown", "10.1/held", "10.1/held-cited", "10.1/sub", "10.1/both", "10.1/a",
        "10.1/nobody")}
    path.write_text(json.dumps(evidence))
    work = mr.prepare(merged)
    papers = _json(work / "data" / "evidence.json")["papers"]
    assert set(papers) == {"10.1/shown", "10.1/sub", "10.1/both", "10.1/a"}


def test_leak_guard_refuses_a_paper_cited_only_by_held_tests(tmp_path):
    work = tmp_path / "w"
    (work / "data").mkdir(parents=True)
    (work / "data" / "repair_targets.json").write_text(json.dumps({"fixed_set": [], "targets": []}))
    (work / "data" / "evidence.json").write_text(json.dumps({"papers": {"10.1/HELD": {}}}))
    with pytest.raises(mr.RepairError, match="10.1/HELD"):
        mr._check_no_leak(work, {HELD}, held_only_dois={"10.1/held"})


def test_leak_guard_checks_evidence_and_csv(tmp_path):
    work = tmp_path / "w"
    (work / "data").mkdir(parents=True)
    (work / "data" / "repair_targets.json").write_text(json.dumps({"fixed_set": [], "targets": []}))
    (work / "data" / "evidence.json").write_text(json.dumps({"perturbations": [{"id": HELD}]}))
    with pytest.raises(mr.RepairError, match="evidence.json"):
        mr._check_no_leak(work, {HELD})
    (work / "data" / "evidence.json").write_text("{}")
    (work / "data" / "x.csv").write_text(f"test_id,expected\n{HELD},up\n")
    with pytest.raises(mr.RepairError, match="x.csv"):
        mr._check_no_leak(work, {HELD})


@pytest.mark.parametrize("content", [None, "not json", "{}", '{"held_out": "TN_T002"}'])
def test_prepare_reads_holdout_strictly(tmp_path, content):
    merged = _fresh(tmp_path)
    path = merged / "data" / "holdout.json"
    if content is None:
        path.unlink()
    else:
        path.write_text(content)
    with pytest.raises(mr.RepairError, match="holdout.json"):
        mr.prepare(merged)
    assert not (merged.parent / "Repair_merged").exists()


# ---------------------------------------------------------------------------
# validate and decide (agent-facing commands)
# ---------------------------------------------------------------------------

TARGETS = ["TN_T1", "TN_T2", "TN_T3", "TN_T4"]
# TN_A, TN_B and PH_1 are right on the merged baseline; TN_NC expects no change
OTHERS = {"TN_A": ("Tiller_Number", "decreased"), "TN_B": ("Tiller_Number", "increased"),
          "TN_NC": ("Tiller_Number", "unchanged"), "PH_1": ("Plant_Height", "increased")}


def _row(tid, trait, expected, predicted, converged=True):
    return {"test_id": tid, "phenotype_node": trait, "expected_direction": expected,
            "predicted_direction": predicted, "correct": predicted == expected,
            "converged": converged}


def _results(rows):
    return {"parameters": {"K": 2.0, "n": 1}, "metrics": {"changed_fit": 50.0},
            "detailed_results": rows}


def _baseline_rows():
    rows = [_row(t, "Tiller_Number", "decreased", "increased") for t in TARGETS]
    return rows + [_row(t, trait, ed, ed) for t, (trait, ed) in OTHERS.items()]


def _iteration_rows(put_right=(), newly_wrong=(), unconverged=(), missing=()):
    """Iteration N's rows: the baseline with the named tests flipped, unconverged or gone."""
    out = []
    for r in _baseline_rows():
        tid, ed = r["test_id"], r["expected_direction"]
        if tid in missing:
            continue
        pred = r["predicted_direction"]
        if tid in put_right:
            pred = ed
        if tid in newly_wrong:
            pred = "unchanged" if ed != "unchanged" else "increased"
        out.append(_row(tid, r["phenotype_node"], ed, pred, converged=tid not in unconverged))
    return out


TN, PH = ["TN"], ["PH"]
NODES = ([{"id": i, "fn": i, "ty": "G", "src": False, "in": ["TN", "PH"]}
          for i in ("D53", "IPA1", "TB1")]
         + [{"id": i, "fn": i, "ty": "G", "src": False, "in": TN}
            for i in ("Bud", "Gx", "A", "B", "C")]
         + [{"id": "Tiller_Number", "fn": "Tiller_Number", "ty": "P", "src": False, "in": TN},
            {"id": "Plant_Height", "fn": "Plant_Height", "ty": "P", "src": False, "in": PH}])
# TN's D53 -> Bud beside D53 -| IPA1 -> TB1 -| Bud, with PH's IPA1 -> D53 closing a loop (a
# marked shortcut on the targets' route); A -> C beside A -> B -> C with PH's B -> A (marked,
# but no target perturbs A); Gx -| Bud has unconfirmed evidence.
EDGES = [(s, t, x, net) for s, t, x, net in (
    ("D53", "Bud", 1, "TN"), ("D53", "IPA1", -1, "TN"), ("IPA1", "TB1", 1, "TN"),
    ("TB1", "Bud", -1, "TN"), ("Bud", "Tiller_Number", 1, "TN"), ("Gx", "Bud", -1, "TN"),
    ("IPA1", "D53", 1, "PH"), ("D53", "Plant_Height", 1, "PH"),
    ("A", "C", 1, "TN"), ("A", "B", 1, "TN"), ("B", "C", 1, "TN"), ("B", "A", 1, "PH"))]
GOOD_FIXES = [
    {"iteration": 1, "action": "edge_removal", "description": "remove D53 -> Bud",
     "reason": "shortcut beside D53 -| IPA1 -> TB1 -| Bud", "source": "D53", "target": "Bud",
     "removal_reason": "redundant_shortcut", "route": ["D53", "IPA1", "TB1", "Bud"]},
    {"iteration": 1, "action": "edge_removal", "description": "remove Gx -| Bud",
     "reason": "never confirmed", "source": "Gx", "target": "Bud",
     "removal_reason": "unconfirmed_evidence"},
    {"iteration": 1, "action": "edge_addition", "description": "add TB1 -| D53",
     "reason": "r", "source": "TB1", "target": "D53", "sign": -1, "doi": "10.1234/new",
     "biological_justification": "TB1 represses D53."},
]
SHORT_ED = {"decreased": "dn", "increased": "up", "unchanged": "nc"}


def _edge_rows(edges):
    """Rows with stable IDs: an edge of EDGES keeps its merged ID (M00k) and source record
    whichever edges an iteration removed; an added edge is N00k."""
    index = {(s, t): i for i, (s, t, _, _) in enumerate(EDGES, 1)}
    rows = []
    for j, (s, t, x, net) in enumerate(edges, 1):
        i = index.get((s, t))
        rows.append({"eid": f"M{i:03d}" if i else f"N{j:03d}", "s": s, "t": t, "x": x,
                     "d": "10.1234/a", "from": [{"net": net, "eid": f"E{i}"}] if net else []})
    return rows


def _with_fixes(edges, fixes):
    """The fixture's own edit of the edges for the fixes (not merge_repair's replay)."""
    out = list(edges)
    for f in fixes:
        if f["action"] == "edge_removal":
            out = [e for e in out if (e[0], e[1]) != (f["source"], f["target"])]
        elif f["action"] == "edge_addition":
            out.append((f["source"], f["target"], f["sign"], None))
    return out


def _snapshots(it, edges, tests):
    rows = _edge_rows(edges)
    mr._write(it / "network_snapshot.json",
              {"metadata": {"phenotype_nodes": ["Tiller_Number", "Plant_Height"],
                            "species": "Oryza sativa"}, "nodes": NODES, "edges": rows})
    eqs = [{"n": n["id"], "ty": n["ty"],
            "a": [e["s"] for e in rows if e["t"] == n["id"] and e["x"] > 0],
            "inh": [e["s"] for e in rows if e["t"] == n["id"] and e["x"] < 0],
            "f": f"{n['id']} = toy"} for n in NODES]
    for q in eqs:          # a source iff it has no inputs, as merge_networks derives it
        q["src"] = not (q["a"] or q["inh"])
    mr._write(it / "equations_snapshot.json",
              {"metadata": {"species": "Oryza sativa"}, "equations": eqs})
    mr._write(it / "reconciled_perturbation_dataset_snapshot.json",
              {"metadata": {}, "perturbations": tests})


def _tests():
    expected = {**{t: ("Tiller_Number", "decreased") for t in TARGETS}, **OTHERS}
    return [{"id": tid, "g": "IPA1", "pt": "oe", "ed": SHORT_ED[ed], "ng": ["IPA1"],
             "m": {"IPA1": 5.0}, "exo": {}, "cb": "WT", "rt": "em", "d": "10.1234/x",
             "sp": "Oryza sativa", "phenotype_node": trait, "source_run": "TN_run"}
            for tid, (trait, ed) in expected.items()]


def _decide_folder(tmp_path, iteration_rows, fixes=GOOD_FIXES, base_rows=None):
    """A work folder with hand-written validator results (iteration 0's as the cached
    reference), so the keep rule is tested on known predictions without an ODE run.
    Iteration 1's snapshots are iteration 0's with the fixes' edges edited."""
    work = tmp_path / "Repair_x"
    data = work / "data"
    data.mkdir(parents=True)
    mr._write(data / "repair_marker.json", {"merged_dir": str(tmp_path / "Merged_x")})
    fixed = TARGETS + list(OTHERS)
    mr._write(data / "repair_targets.json", {
        "fixed_set": fixed,
        "targets": [{"test_id": t, "trait": "Tiller_Number", "expected": "decreased",
                     "single_pred": "decreased", "merged_pred": "increased",
                     "new_edges_on_paths": ["IPA1>D53"]} for t in TARGETS]})
    it0, it1 = (work / "refinement" / f"iteration_{n}" for n in (0, 1))
    _snapshots(it0, EDGES, _tests())
    _snapshots(it1, _with_fixes(EDGES, fixes), _tests())
    # the merged network, its curated edges and tests (what find_shortcuts reads)
    (work / "network").mkdir()
    (work / "network" / "network.json").write_text((it0 / "network_snapshot.json").read_text())
    mr._write(data / "curated_edges.json", {"edges": _edge_rows(EDGES)})
    mr._write(data / "reconciled_perturbation_dataset.json", {"perturbations": _tests()})
    mr._write(data / "name_map.json", {"networks": {"TN": "TN_run", "PH": "PH_run"},
                                       "rename": {"TN": {}, "PH": {"FC1": "TB1"}},
                                       "decisions": [{"cid": "C001", "members": []}]})
    mr._write(data / "evidence.json", {"edges": [
        {"eid": "M001", "s": "D53", "t": "Bud", "x": 1, "judgement": "supported"},
        {"eid": "M006", "s": "Gx", "t": "Bud", "x": -1, "judgement": "unsupported"},
        {"eid": "N001", "s": "TB1", "t": "D53", "x": -1, "judgement": "supported"},
        # confirmed, so the trait -> trait test isolates that rule
        {"eid": "N002", "s": "Plant_Height", "t": "Tiller_Number", "x": 1,
         "judgement": "supported"}]})
    mr.write_reference(work, 2.0, 1, base_rows or _baseline_rows())
    # as validate writes them: with the checksums of the snapshots they score (Item 8)
    mr._write(it1 / "ode_validation_results.json",
              {**_results(iteration_rows), "snapshot_sha256": mr.snapshot_sums(work, 1)})
    mr._write(it1 / "fixes_applied.json", {"iteration": 1, "date": "2026-10-21", "fixes": fixes})
    return work


def test_agent_commands_refuse_merged_folder(tmp_path):
    import merge_diagnose
    merged = tmp_path / "Merged_x"
    (merged / "refinement" / "iteration_1").mkdir(parents=True)
    assert mr.main(["validate", str(merged), "1"]) == 2
    assert mr.main(["decide", str(merged), "1"]) == 2
    assert merge_diagnose.main([str(merged)]) == 2
    with pytest.raises(mr.RepairError, match="work folder"):
        mr.validate(merged, 1)
    with pytest.raises(mr.RepairError, match="work folder"):
        mr.decide(merged, 1)
    assert not (merged / "refinement" / "iteration_1" / "ode_validation_results.json").exists()


@pytest.mark.parametrize("case, rows, kept, says", [
    ("a", _iteration_rows(put_right=TARGETS[:3], newly_wrong=["TN_A"]), True, "margin 2"),
    ("b", _iteration_rows(put_right=TARGETS[:2], newly_wrong=["TN_A"]), False, "margin 1 < 2"),
    ("c", _iteration_rows(put_right=TARGETS, newly_wrong=["PH_1"]), False, "Plant_Height"),
])
def test_decide_keep_rule(tmp_path, case, rows, kept, says):
    work = _decide_folder(tmp_path, rows)
    out = mr.decide(work, 1)
    assert out["kept"] is kept and says in out["reason"], out
    fixes = _json(work / "refinement" / "iteration_1" / "fixes_applied.json")
    assert fixes["results"]["kept"] is kept and fixes["results"]["reason"] == out["reason"]
    assert "accuracy" not in json.dumps(fixes["results"]).lower()
    report = _json(work / "refinement" / "refinement_report.json")
    from schemas.refinement import RefinementReportFile
    RefinementReportFile.model_validate(report)
    assert report["metadata"]["best_iteration"] == (1 if kept else 0)
    assert [r["iteration"] for r in report["iteration_history"]] == [0, 1]
    assert report["best_model"]["location"] == f"refinement/iteration_{1 if kept else 0}/"
    assert len(report["fixes_applied"]) == len(GOOD_FIXES)
    with pytest.raises(mr.RepairError, match="already decided"):
        mr.decide(work, 1)


@pytest.mark.parametrize("bad, names", [
    ({"iteration": 1, "action": "test_exclusion", "test_id": "TN_A", "description": "d",
      "reason": "r"}, "test_exclusion TN_A"),
    ({"iteration": 1, "action": "edge_addition", "description": "d", "reason": "r",
      "source": "Plant_Height", "target": "Tiller_Number", "sign": 1, "doi": "10.1234/x"},
     "edge_addition Plant_Height -> Tiller_Number"),
    ({"iteration": 1, "action": "edge_removal", "description": "d", "reason": "r",
      "source": "Gx", "target": "Bud", "removal_reason": "redundant_shortcut",
      "route": ["Gx", "D53", "Bud"]}, "edge_removal Gx -> Bud"),
])
def test_decide_refuses_disallowed_fix(tmp_path, bad, names):
    # the outcome alone would be kept (case a); the disallowed fix reverts it
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]),
                          fixes=GOOD_FIXES + [bad])
    assert mr.check_fixes(work, GOOD_FIXES) == []
    problems = mr.check_fixes(work, [bad])
    assert len(problems) == 1 and names in problems[0], problems
    out = mr.decide(work, 1)
    assert out["kept"] is False and names in out["reason"], out
    report = _json(work / "refinement" / "refinement_report.json")
    assert report["metadata"]["best_iteration"] == 0


def test_check_fixes_other_rules(tmp_path):
    work = _decide_folder(tmp_path, _baseline_rows())
    base = {"iteration": 1, "description": "d", "reason": "r"}
    cases = {
        # a removal needs one of the two reasons; a supported edge is not "unconfirmed"
        "no removal reason": {**base, "action": "edge_removal", "source": "Gx", "target": "Bud"},
        "supported": {**base, "action": "edge_removal", "source": "D53", "target": "Bud",
                      "removal_reason": "unconfirmed_evidence"},
        # an addition needs a DOI and an evidence row the reader judged supported or partial
        "no doi": {**base, "action": "edge_addition", "source": "TB1", "target": "D53",
                   "sign": -1},
        "not confirmed": {**base, "action": "edge_addition", "source": "Gx", "target": "D53",
                          "sign": -1, "doi": "10.1234/x"},
        # an encoding fix must cite a name-sync decision that exists
        "unknown cid": {**base, "action": "perturbation_encoding", "test_id": "TN_A",
                        "name_sync_cid": "C999"},
        "no cid": {**base, "action": "perturbation_encoding", "test_id": "TN_A"},
        "relabel": {**base, "action": "test_relabel", "test_id": "TN_A"},
    }
    for label, fix in cases.items():
        assert len(mr.check_fixes(work, [fix])) == 1, label
    assert mr.check_fixes(work, [{**base, "action": "perturbation_encoding",
                                  "test_id": "TN_A", "name_sync_cid": "C001"}]) == []


def test_unscored_counts_as_wrong(tmp_path):
    """TN_A does not converge and TN_B is not scored in iteration 1: both count as newly
    wrong, so 3 put right - 2 newly wrong = 1 < 2."""
    rows = _iteration_rows(put_right=TARGETS[:3], unconverged=["TN_A"], missing=["TN_B"])
    assert next(r for r in rows if r["test_id"] == "TN_A")["predicted_direction"] == "decreased"
    work = _decide_folder(tmp_path, rows)
    out = mr.decide(work, 1)
    assert out["kept"] is False and "margin 1 < 2" in out["reason"]
    results = _json(work / "refinement" / "iteration_1" / "fixes_applied.json")["results"]
    assert sorted(results["shown_newly_wrong"]) == ["TN_A", "TN_B"]
    assert sorted(results["targets_put_right"]) == TARGETS[:3]


def test_validate_scores_an_iteration(tmp_path, capsys):
    """Removing IPA1 -> D53 (the merge-added edge) in iteration 1 puts the target right."""
    import snapshot_iteration
    from test_merge_diagnose import tiller_work
    work = tiller_work(tmp_path)
    it = snapshot_iteration.next_iteration(work)
    eq_path = it / "equations_snapshot.json"
    eqs = _json(eq_path)
    for e in eqs["equations"]:
        if e["n"] == "D53":
            e["a"] = [x for x in e["a"] if x != "IPA1"]
    eq_path.write_text(json.dumps(eqs))
    capsys.readouterr()
    assert mr.main(["validate", str(work), "1"]) == 0
    out = capsys.readouterr().out
    assert 0 < len(out.strip().splitlines()) <= 15 and "accuracy" not in out.lower()
    result = mr.validate(work, 1)
    assert result["targets_put_right"] == 1 and result["shown_newly_wrong"] == 0
    assert result["K"] > 1
    assert set(result["fit_changed_by_trait"]) == {"Tiller_Number", "Plant_Height"}
    report = _json(it / "ode_validation_results.json")
    assert report["parameters"]["K"] == result["K"]
    assert {r["test_id"] for r in report["detailed_results"]} >= {"TN_T001", "PH_T001"}


def test_decide_cli_is_short_and_says_what_next(tmp_path, capsys):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3], newly_wrong=["TN_A"]))
    assert mr.main(["decide", str(work), "1"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[0] == "iteration 1 kept" and len(lines) <= 15
    assert "next: iteration 2 from iteration 1" in lines[-1]
    assert "accuracy" not in "\n".join(lines).lower()
    assert mr.main(["decide", str(work), "x"]) == 2


# ---------------------------------------------------------------------------
# fix round 1: one scoring procedure, undeclared changes, tighter fix rules
# ---------------------------------------------------------------------------

def test_unchanged_iteration_is_not_kept(tmp_path):
    """Iteration 0 is scored by validate's own sweep, so an iteration identical to it gains
    and loses nothing."""
    import snapshot_iteration
    from test_merge_diagnose import tiller_work
    work = tiller_work(tmp_path)
    it = snapshot_iteration.next_iteration(work)
    result = mr.validate(work, 1)
    assert (result["targets_put_right"], result["shown_newly_wrong"]) == (0, 0)
    assert (result["K"], result["n"]) == (result["reference_K"], result["reference_n"])
    assert mr.undeclared_changes(work, 0, 1, []) == []
    # an iteration of no fixes is not decided at all (Item 7: 1 to 5 fixes)
    mr._write(it / "fixes_applied.json", {"iteration": 1, "date": "2026-10-21", "fixes": []})
    with pytest.raises(mr.RepairError, match="1 to 5 fixes"):
        mr.decide(work, 1)
    ref = _json(work / "refinement" / "iteration_0" / mr.REFERENCE)
    assert ref["selected_on"].startswith("fixed set")


def test_target_right_at_reference_is_flagged(tmp_path):
    base = [_row(t, "Tiller_Number", "decreased", "decreased" if t == "TN_T4" else "increased")
            for t in TARGETS] + [_row(t, tr, ed, ed) for t, (tr, ed) in OTHERS.items()]
    rows = _iteration_rows(put_right=TARGETS)
    work = _decide_folder(tmp_path, rows, base_rows=base)
    out = mr.decide(work, 1)
    results = _json(work / "refinement" / "iteration_1" / "fixes_applied.json")["results"]
    assert results["targets_right_at_iteration_0"] == ["TN_T4"]
    assert results["targets_put_right"] == TARGETS[:3]
    assert out["kept"] is True


def test_reference_refuses_edited_iteration_0(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    path = work / "refinement" / "iteration_0" / "equations_snapshot.json"
    path.write_text(path.read_text().replace('"a": []', '"a": ["Gx"]', 1))
    with pytest.raises(mr.RepairError, match="equations_snapshot.json changed after"):
        mr.decide(work, 1)


SNAPSHOTS = ("network_snapshot.json", "equations_snapshot.json",
             "reconciled_perturbation_dataset_snapshot.json")


def _edit(path, change, restamp=True):
    """Edit a JSON file. A snapshot of an iteration validate has scored is re-stamped in its
    results, as if validate ran again after the edit (the agent's order: edit, then validate);
    restamp=False leaves the results stale."""
    data = _json(path)
    change(data)
    path.write_text(json.dumps(data))
    results = path.parent / mr.RESULTS
    if (restamp and path.name in SNAPSHOTS and path.parent.name != "iteration_0"
            and results.is_file() and "snapshot_sha256" in _json(results)):
        n = int(path.parent.name.split("_")[1])
        work = path.parent.parent.parent
        _edit(results, lambda d: d.update(snapshot_sha256=mr.snapshot_sums(work, n)))


def test_undeclared_edge_is_not_kept(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    it1 = work / "refinement" / "iteration_1"
    _edit(it1 / "network_snapshot.json", lambda d: d["edges"].append(
        {"eid": "X1", "s": "Gx", "t": "TB1", "x": 1, "d": "10.1234/a"}))
    _edit(it1 / "equations_snapshot.json", lambda d: next(
        e for e in d["equations"] if e["n"] == "TB1")["a"].append("Gx"))
    out = mr.decide(work, 1)
    assert out["kept"] is False and "undeclared" in out["reason"]
    assert "edge Gx -> TB1" in out["reason"] and "equation of TB1 changed (activators)" in out["reason"]


def test_undeclared_test_field_is_not_kept(tmp_path):
    def oe_10(d):
        next(t for t in d["perturbations"] if t["id"] == "TN_A")["m"] = {"IPA1": 10.0}
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    _edit(work / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_snapshot.json",
          oe_10)
    out = mr.decide(work, 1)
    assert out["kept"] is False and "test TN_A field gene_modifiers" in out["reason"]
    # the same edit declared as an encoding fix from a name-sync decision is explained
    other = tmp_path / "declared"
    encoding = {"iteration": 1, "action": "perturbation_encoding", "test_id": "TN_A",
                "description": "d", "reason": "r", "name_sync_cid": "C001"}
    work = _decide_folder(other, _iteration_rows(put_right=TARGETS[:3]),
                          fixes=GOOD_FIXES + [encoding])
    _edit(work / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_snapshot.json",
          oe_10)
    assert mr.decide(work, 1)["kept"] is True


def test_declared_fix_not_made_is_undeclared(tmp_path):
    """A removal declared but left in the network snapshot is a difference too."""
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    it1 = work / "refinement" / "iteration_1"
    _edit(it1 / "network_snapshot.json", lambda d: d["edges"].append(
        {"eid": "M001", "s": "D53", "t": "Bud", "x": 1, "d": "10.1234/a"}))
    out = mr.decide(work, 1)
    assert out["kept"] is False and "edge D53 -> Bud: in the snapshot" in out["reason"]


@pytest.mark.parametrize("fix, says", [
    ({"action": "edge_addition", "source": "Zz", "target": "Bud", "sign": 1, "doi": "10.1234/x"},
     "Zz is not a node"),
    ({"action": "edge_addition", "source": "D53", "target": "Bud", "sign": 1, "doi": "10.1234/x"},
     "already has an edge D53 -> Bud"),
    ({"action": "node_split", "split_node": "TB1", "split_into": {"TN": "TB1", "PH": "TB1b"}},
     "split_into[PH] must be PH's original ID FC1"),
    ({"action": "node_split", "split_node": "TB1", "split_into": {"TN": "TB1"}},
     "exactly the networks"),
    ({"action": "node_split", "split_node": "Bud", "split_into": {"TN": "Bud", "PH": "X"}},
     "one network only"),
    # marked (the loop A -> B -> A holds PH's B -> A) but no target perturbs A
    ({"action": "edge_removal", "source": "A", "target": "C", "removal_reason": "redundant_shortcut",
      "route": ["A", "B", "C"]}, "not a redundant shortcut the finder marks"),
    ({"action": "edge_removal", "source": "Bud", "target": "Tiller_Number",
      "removal_reason": "redundant_shortcut", "route": ["Bud", "X", "Tiller_Number"]},
     "edge into a trait node"),
    ({"action": "edge_removal", "source": "D53", "target": "Bud",
      "removal_reason": "redundant_shortcut", "route": ["D53", "TB1", "Bud"]},
     "route is not a path"),
    ({"action": "perturbation_encoding", "name_sync_cid": "C001"}, "needs test_id"),
])
def test_check_fixes_ruling_w(tmp_path, fix, says):
    work = _decide_folder(tmp_path, _baseline_rows())
    problems = mr.check_fixes(work, [{"iteration": 1, "description": "d", "reason": "r", **fix}])
    assert len(problems) == 1 and says in problems[0], problems


def test_node_split_to_original_ids_is_allowed(tmp_path):
    work = _decide_folder(tmp_path, _baseline_rows())
    fix = {"iteration": 1, "description": "d", "reason": "r", "action": "node_split",
           "split_node": "TB1", "split_into": {"TN": "TB1", "PH": "FC1"}}
    assert mr.check_fixes(work, [fix]) == []


def test_shortcut_eligibility_ignores_a_written_diagnosis(tmp_path):
    """data/merge_diagnosis.json is writable by the agent; eligibility is recomputed."""
    work = _decide_folder(tmp_path, _baseline_rows())
    mr._write(work / "data" / "merge_diagnosis.json", {"ablation": [], "shortcuts": [
        {"s": "A", "t": "C", "x": 1, "path": ["A", "B", "C"], "marked": True,
         "on_target_route": ["TN_T1"]}]})
    fix = {"iteration": 1, "description": "d", "reason": "r", "action": "edge_removal",
           "source": "A", "target": "C", "removal_reason": "redundant_shortcut",
           "route": ["A", "B", "C"]}
    problems = mr.check_fixes(work, [fix])
    assert len(problems) == 1 and "not a redundant shortcut" in problems[0]


# ---------------------------------------------------------------------------
# fix round 2: equation entries, the cached reference, flags
# ---------------------------------------------------------------------------

def test_deleted_equation_entry_is_not_kept(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    _edit(work / "refinement" / "iteration_1" / "equations_snapshot.json",
          lambda d: d.update(equations=[e for e in d["equations"] if e["n"] != "Gx"]))
    out = mr.decide(work, 1)
    assert out["kept"] is False
    assert "equation of Gx: in the fixes' result, not in the snapshot" in out["reason"]


def test_undeclared_exogenous_change_is_not_kept(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    _edit(work / "refinement" / "iteration_1" / "equations_snapshot.json",
          lambda d: next(e for e in d["equations"] if e["n"] == "Bud").update(
              exogenous_positive=["Gx"], src=True))
    out = mr.decide(work, 1)
    assert out["kept"] is False
    assert "equation of Bud changed (exogenous_positive, is_source)" in out["reason"]


def test_edited_reference_row_is_refused(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    path = work / "refinement" / "iteration_0" / mr.REFERENCE
    # a target "already right" at iteration 0 would shrink what the iteration must put right
    _edit(path, lambda d: d["detailed_results"][0].update(predicted_direction="decreased"))
    with pytest.raises(mr.RepairError, match="edited after validate wrote it"):
        mr.decide(work, 1)


def test_reference_refuses_changed_targets(tmp_path):
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    _edit(work / "data" / "repair_targets.json", lambda d: d["targets"].pop())
    with pytest.raises(mr.RepairError, match="repair_targets.json changed after"):
        mr.decide(work, 1)


def _flag(d, tid="TN_A"):
    next(t for t in d["perturbations"] if t["id"] == tid)["fl"] = ["checklist:new_flag"]


@pytest.mark.parametrize("declared, kept", [(False, False), (True, True)])
def test_flags_change_only_with_an_encoding_fix(tmp_path, declared, kept):
    encoding = {"iteration": 1, "action": "perturbation_encoding", "test_id": "TN_A",
                "description": "d", "reason": "r", "name_sync_cid": "C001"}
    fixes = GOOD_FIXES + ([encoding] if declared else [])
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]), fixes=fixes)
    tests = work / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_snapshot.json"
    _edit(tests, _flag)
    out = mr.decide(work, 1)
    assert out["kept"] is kept, out
    if not declared:
        assert "test TN_A field flags changed" in out["reason"]


def test_flags_of_another_test_stay_undeclared(tmp_path):
    encoding = {"iteration": 1, "action": "perturbation_encoding", "test_id": "TN_A",
                "description": "d", "reason": "r", "name_sync_cid": "C001"}
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]),
                          fixes=GOOD_FIXES + [encoding])
    tests = work / "refinement" / "iteration_1" / "reconciled_perturbation_dataset_snapshot.json"
    _edit(tests, lambda d: _flag(d, "TN_B"))
    out = mr.decide(work, 1)
    assert out["kept"] is False and "test TN_B field flags changed" in out["reason"]


# ---------------------------------------------------------------------------
# apply: the kept fixes replayed onto the full merged folder (held-back tests included)
# ---------------------------------------------------------------------------

def _join_merge(root):
    """tiller_work's D53 / IPA1 case twice over, with a name-sync join.

    Two TN modules, D53 -> Bud, D53 -| IPA1 -> TB1 -| Bud -> Tiller_Number and its copy
    D2 / I2 / T2 / B2, each with a PH edge never confirmed (IPA1 -> D53, I2 -> D2) that turns
    its two IPA1 (I2) overexpression tests wrong at K > 1: four merge-broken targets in two
    pairs, so the real keep rule (margin 2) can keep one fix per iteration. Six X-module tests
    are right only at K > 1, so every sweep picks K > 1.
    PH's FC1 was renamed TB1: the merged TB1 is in both networks. IPA1 -> TB1 is in both (TN E3,
    PH E4); TB1 -> Plant_Height is PH's. PH_T002 (held back) and PH_T003 (shown) perturb FC1,
    merged as TB1. TN_T003 carries a baseline flag no fix touches. TN's TB1 -| Bud beside its
    own TB1 -> Q -| Bud is a same-sign shortcut on the targets' route that the finder leaves
    unmarked (all TN, no loop)."""
    import merge_networks as mg
    genes = ("D53", "IPA1", "TB1", "Bud", "D2", "I2", "T2", "B2", "X", "W", "V", "Q")
    oe = lambda tid, g, ed, v: _test(tid, g, ed=ed, pt="oe", m={g: v})
    tn = make_net(root, "TN_run", "Tiller_Number", [G(x) for x in genes] + [P("Tiller_Number")],
                  [_edge("E1", "D53", "Bud"), _edge("E2", "D53", "IPA1", -1),
                   _edge("E3", "IPA1", "TB1"), _edge("E4", "TB1", "Bud", -1),
                   _edge("E5", "Bud", "Tiller_Number"), _edge("E6", "X", "W"),
                   _edge("E7", "W", "Tiller_Number"), _edge("E8", "X", "V", -1),
                   _edge("E9", "V", "Tiller_Number"), _edge("E10", "D2", "B2"),
                   _edge("E11", "D2", "I2", -1), _edge("E12", "I2", "T2"),
                   _edge("E13", "T2", "B2", -1), _edge("E14", "B2", "Tiller_Number"),
                   _edge("E15", "TB1", "Q"), _edge("E16", "Q", "Bud", -1)],
                  [oe("T001", "IPA1", "dn", 5.0), oe("T004", "IPA1", "dn", 3.0),
                   oe("T005", "I2", "dn", 5.0), oe("T006", "I2", "dn", 3.0),
                   oe("T002", "X", "up", 5.0), _test("T003", "X", ed="dn", fl=["checklist:baseline"]),
                   oe("T007", "X", "up", 3.0), oe("T008", "X", "up", 2.0),
                   _test("T009", "X", ed="dn", pt="kd", m={"X": 0.3}),
                   _test("T010", "X", ed="dn", pt="kd", m={"X": 0.5})])
    ph = make_net(root, "PH_run", "Plant_Height",
                  [G(x) for x in ("IPA1", "D53", "FC1", "I2", "D2")] + [P("Plant_Height")],
                  [_edge("E1", "IPA1", "D53"), _edge("E2", "D53", "Plant_Height"),
                   _edge("E3", "FC1", "Plant_Height"), _edge("E4", "IPA1", "FC1"),
                   _edge("E5", "I2", "D2"), _edge("E6", "D2", "Plant_Height")],
                  [oe("T001", "D53", "up", 5.0), oe("T002", "FC1", "up", 5.0),
                   _test("T003", "FC1", ed="dn"), oe("T004", "D2", "up", 5.0)],
                  held=["T002"], judgements={"E1": "unsupported", "E5": "unsupported"})
    merged = Path(root) / "out" / "Merged_x"
    (merged / "data").mkdir(parents=True)
    mr._write(merged / "data" / "name_map.json",
              {"networks": {"TN": tn.name, "PH": ph.name},
               "rename": {"TN": {}, "PH": {"FC1": "TB1"}},
               "decisions": [{"cid": "C001", "members": []}]})
    mg.merge(merged, [tn, ph])
    assert ms.main([str(merged)]) == 0
    return merged


TARGET_PAIRS = (["TN_T001", "TN_T004"], ["TN_T005", "TN_T006"])
HELD_PH = "PH_T002"


@pytest.fixture(scope="module")
def _toy_template(tmp_path_factory):
    """Built once (merge, score, prepare, iteration 0's reference); each test gets a copy."""
    root = tmp_path_factory.mktemp("join")
    work = mr.prepare(_join_merge(root))
    plan = _json(work / "data" / "repair_targets.json")
    assert [t["test_id"] for t in plan["targets"]] == [t for p in TARGET_PAIRS for t in p], plan
    mr.Reference.load(work)
    return root


@pytest.fixture
def toy(_toy_template, tmp_path):
    """(merged folder, work folder): a copy of the template with its absolute paths moved."""
    dst = tmp_path / "toy"
    shutil.copytree(_toy_template, dst)
    for path in dst.rglob("*.json"):
        text = path.read_text(encoding="utf-8")
        if str(_toy_template) in text:
            path.write_text(text.replace(str(_toy_template), str(dst)), encoding="utf-8")
    return dst / "out" / "Merged_x", dst / "out" / "Repair_x"


def _fix(action, **kw):
    return {"iteration": 1, "action": action, "description": "d", "reason": "r", **kw}


REMOVE = _fix("edge_removal", source="IPA1", target="D53", removal_reason="unconfirmed_evidence")
REMOVE2 = _fix("edge_removal", source="I2", target="D2", removal_reason="unconfirmed_evidence")
SPLIT = _fix("node_split", split_node="TB1", split_into={"TN": "TB1", "PH": "FC1"})
ENCODE = _fix("perturbation_encoding", test_id="TN_T002", name_sync_cid="C001")


# What the agent writes for each fix, edited by hand (not by merge_repair's replay).
def _remove(s, t):
    def edit(it):
        _edit(it / "network_snapshot.json", lambda d: d.update(
            edges=[e for e in d["edges"] if (e["s"], e["t"]) != (s, t)]))

        def eq(d):
            q = next(e for e in d["equations"] if e["n"] == t)
            q["a"], q["inh"] = [x for x in q["a"] if x != s], [x for x in q["inh"] if x != s]
            q["src"] = not (q["a"] or q["inh"])        # Ruling AD
        _edit(it / "equations_snapshot.json", eq)
    return edit


def _split_tb1(it):
    def network(d):
        tb1 = next(n for n in d["nodes"] if n["id"] == "TB1")
        tb1["in"] = ["TN"]
        d["nodes"].append({**tb1, "id": "FC1", "in": ["PH"]})
        for e in list(d["edges"]):
            if (e["s"], e["t"]) == ("IPA1", "TB1"):        # in both networks: one copy each
                d["edges"].append({**e, "eid": e["eid"] + "_PH", "t": "FC1",
                                   "from": [f for f in e["from"] if f["net"] == "PH"]})
                e["from"] = [f for f in e["from"] if f["net"] == "TN"]
                e["eid"] += "_TN"                  # each copy's ID names its network
            if (e["s"], e["t"]) == ("TB1", "Plant_Height"):  # PH's only
                e["s"] = "FC1"

    def equations(d):
        eqs = {e["n"]: e for e in d["equations"]}
        eqs["Plant_Height"]["a"] = ["FC1" if x == "TB1" else x for x in eqs["Plant_Height"]["a"]]
        d["equations"].append({**eqs["TB1"], "n": "FC1", "a": ["IPA1"]})

    _edit(it / "network_snapshot.json", network)
    _edit(it / "equations_snapshot.json", equations)
    _edit(it / "reconciled_perturbation_dataset_snapshot.json", lambda d: next(
        t for t in d["perturbations"] if t["id"] == "PH_T003").update(
        g="FC1", ng=["FC1"], m={"FC1": 0.0}))


def _encode_t002(it):
    _edit(it / "reconciled_perturbation_dataset_snapshot.json", lambda d: next(
        t for t in d["perturbations"] if t["id"] == "TN_T002").update(
        m={"X": 4.0}, fl=["checklist:reencoded"]))


def _iterate(work, n, fixes, edits, from_n=None, decide=True):
    """Iteration N made from iteration from_n by the hand edits; with decide, scored by the
    real validate and judged by the real decide."""
    import snapshot_iteration
    it = snapshot_iteration.next_iteration(work, from_n)
    assert it.name == f"iteration_{n}"
    for edit in edits:
        edit(it)
    mr._write(it / "fixes_applied.json",
              {"iteration": n, "date": "2026-10-21", "fixes": [{**f, "iteration": n} for f in fixes]})
    if decide:
        mr.validate(work, n, workers=4)
        return mr.decide(work, n)
    return it


def _mark(work, n, kept=True, base=0, best=None):
    """A decision written by hand (as an agent could), bypassing decide."""
    path = work / "refinement" / f"iteration_{n}" / "fixes_applied.json"
    _edit(path, lambda d: d.update(results={"kept": kept, "compared_with_iteration": base}))
    report = work / "refinement" / "refinement_report.json"
    data = _json(report) if report.is_file() else {"metadata": {}, "iteration_history": []}
    data["metadata"]["best_iteration"] = (n if kept else base) if best is None else best
    mr._write(report, data)


def _kept_split(work):
    """Iteration 1: REMOVE (puts the first pair right) and SPLIT, kept by the real decide."""
    out = _iterate(work, 1, [REMOVE, SPLIT], [_remove("IPA1", "D53"), _split_tb1])
    assert out["kept"] is True, out
    return out


def test_split_diff_is_exact(toy):
    """Ruling AA: decide replays a split exactly, so the agent's correct edit has no undeclared
    change and an extra edge on a split node, or a test left on the joined node, is named."""
    merged, work = toy
    it = _iterate(work, 1, [REMOVE, SPLIT], [_remove("IPA1", "D53"), _split_tb1], decide=False)
    assert mr.undeclared_changes(work, 0, 1, [REMOVE, SPLIT]) == []
    _edit(it / "network_snapshot.json", lambda d: d["edges"].append(
        {"eid": "X1", "s": "Bud", "t": "FC1", "x": 1, "d": "10.1/a", "from": []}))
    _edit(it / "reconciled_perturbation_dataset_snapshot.json", lambda d: next(
        t for t in d["perturbations"] if t["id"] == "PH_T003").update(m={"TB1": 0.0}))
    found = mr.undeclared_changes(work, 0, 1, [REMOVE, SPLIT])
    assert "edge Bud -> FC1: in the snapshot, not in the fixes' result" in found, found
    assert "test PH_T003 field gene_modifiers changed" in found, found


def test_diff_compares_from_in_and_type(toy):
    """Item 3: an edge's source networks, a node's networks and an equation's type are compared."""
    merged, work = toy
    it = _iterate(work, 1, [REMOVE], [_remove("IPA1", "D53")], decide=False)
    _edit(it / "network_snapshot.json", lambda d: (
        next(e for e in d["edges"] if (e["s"], e["t"]) == ("IPA1", "TB1")).update(
            {"from": [{"net": "TN", "eid": "E3"}]}),
        next(n for n in d["nodes"] if n["id"] == "Bud").update({"in": ["TN", "PH"]})))
    _edit(it / "equations_snapshot.json", lambda d: next(
        e for e in d["equations"] if e["n"] == "W").update(ty="P"))
    found = mr.undeclared_changes(work, 0, 1, [REMOVE])
    assert any(f.startswith("edge IPA1 -> TB1: source networks (from) differ") for f in found), found
    assert "node Bud changed (in)" in found and "equation of W changed (type)" in found, found


def test_check_fixes_after_a_split(toy):
    """An edge added after a split names the post-split IDs; one added before it may not name
    the joined node (the split could not tell which network's node it belongs to)."""
    merged, work = toy
    _iterate(work, 1, [REMOVE, SPLIT], [_remove("IPA1", "D53"), _split_tb1], decide=False)
    _edit(work / "data" / "evidence.json", lambda d: d["edges"].extend([
        {"eid": "N1", "s": "FC1", "t": "D53", "x": 1, "judgement": "supported"},
        {"eid": "N2", "s": "TB1", "t": "D53", "x": 1, "judgement": "supported"}]))
    add = lambda s: _fix("edge_addition", source=s, target="D53", sign=1, doi="10.1234/x")
    assert mr.check_fixes(work, [SPLIT, add("FC1")]) == []
    problems = mr.check_fixes(work, [add("TB1"), SPLIT])
    assert len(problems) == 1 and "fix 1 (edge_addition TB1 -> D53)" in problems[0], problems
    assert "split" in problems[0]
    trait_split = {**SPLIT, "split_node": "Plant_Height", "split_into": {"PH": "Plant_Height"}}
    assert any("trait" in p for p in mr.check_fixes(work, [trait_split]))


def test_apply_replays_edges_and_split(toy):
    """Review Focus 3, on an iteration the real decide kept: the held-back PH_T002, which the
    agent never saw, is re-pointed to PH's own node FC1; the edge in both networks is
    duplicated onto each network's node; D53, left without inputs, becomes a source."""
    import best_model
    merged, work = toy
    _kept_split(work)
    out = mr.apply(work, merged, workers=4)
    it1 = merged / "refinement" / "iteration_1"
    eqs = {e["n"]: e for e in _json(it1 / "equations_snapshot.json")["equations"]}
    assert "IPA1" not in eqs["D53"]["a"] + eqs["D53"]["inh"] and "IPA1" not in eqs["D53"]["f"]
    assert eqs["D53"]["src"] is True
    assert eqs["FC1"]["a"] == ["IPA1"] and eqs["TB1"]["a"] == ["IPA1"]
    assert "FC1" in eqs["Plant_Height"]["a"] and "TB1" not in eqs["Plant_Height"]["a"]
    assert "FC1" in eqs["Plant_Height"]["f"]
    net = _json(it1 / "network_snapshot.json")
    nodes = {n["id"]: n for n in net["nodes"]}
    assert nodes["TB1"]["in"] == ["TN"] and nodes["FC1"]["in"] == ["PH"]
    edges = {(e["s"], e["t"]): e for e in net["edges"]}
    assert ("IPA1", "D53") not in edges
    assert [f["net"] for f in edges["IPA1", "TB1"]["from"]] == ["TN"]
    assert [f["net"] for f in edges["IPA1", "FC1"]["from"]] == ["PH"]
    assert ("FC1", "Plant_Height") in edges and ("TB1", "Plant_Height") not in edges
    tests = {t["id"]: t for t in
             _json(it1 / "reconciled_perturbation_dataset_snapshot.json")["perturbations"]}
    assert tests[HELD_PH]["m"] == {"FC1": 5.0} and tests[HELD_PH]["ng"] == ["FC1"]
    assert tests["PH_T003"]["m"] == {"FC1": 0.0}
    # the baseline stays the merged network; iteration 0 is its copy
    assert any((e["s"], e["t"]) == ("IPA1", "D53")
               for e in _json(merged / "network" / "network.json")["edges"])
    assert (merged / "refinement" / "iteration_0" / "network_snapshot.json").is_file()
    assert _json(merged / "refinement" / "refinement_report.json")["metadata"]["best_iteration"] == 1
    assert best_model.best_model(merged).iteration == 1
    assert [f["action"] for f in _json(it1 / "fixes_applied.json")["fixes"]] == [
        "edge_removal", "node_split"]
    log = _json(merged / "data" / "repair_log.json")
    assert log["kept"] == 2 and log["best_iteration"] == 1 and out["kept"] == 2
    assert log["fixes_by_action"] == {"edge_removal": 1, "node_split": 1}
    assert log["removals_by_reason"] == {"unconfirmed_evidence": 1}
    with pytest.raises(mr.RepairError, match="refinement"):
        mr.apply(work, merged)


def test_apply_refuses_disallowed(toy):
    """Review Focus 2: a kept iteration edited afterwards to hold a test exclusion."""
    merged, work = toy
    _kept_split(work)
    exclusion = _fix("test_exclusion", test_id="TN_T001")
    _edit(work / "refinement" / "iteration_1" / "fixes_applied.json",
          lambda d: d["fixes"].append(exclusion))
    with pytest.raises(mr.RepairError, match=r"fix 3 \(test_exclusion TN_T001\)"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()
    assert not (merged / "data" / "repair_log.json").exists()


def test_apply_refuses_a_fix_removed_after_decide(toy):
    """The fix list is re-checked against the kept snapshots: a declared fix dropped from
    fixes_applied.json after decide leaves an undeclared change."""
    merged, work = toy
    _kept_split(work)
    _edit(work / "refinement" / "iteration_1" / "fixes_applied.json",
          lambda d: d.update(fixes=[f for f in d["fixes"] if f["action"] != "edge_removal"]))
    with pytest.raises(mr.RepairError, match="edge IPA1 -> D53"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_rescores_a_hand_marked_keep(toy):
    """Ruling AC: a split alone puts nothing right; marked kept by hand it is re-scored by
    validate's sweep, fails the margin-2 rule and is refused."""
    merged, work = toy
    _iterate(work, 1, [SPLIT], [_split_tb1], decide=False)
    # a forged results file claiming both targets right must not be read
    mr._write(work / "refinement" / "iteration_1" / "ode_validation_results.json",
              {"metadata": {}, "detailed_results": []})
    _mark(work, 1)
    with pytest.raises(mr.RepairError, match=r"iteration 1 is recorded as kept.*margin 0 < 2"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()
    assert not (merged / "data" / "repair_log.json").exists()


def test_apply_refuses_a_best_iteration_that_is_not_the_last_kept(toy):
    merged, work = toy
    _kept_split(work)
    _edit(work / "refinement" / "refinement_report.json",
          lambda d: d["metadata"].update(best_iteration=0))
    with pytest.raises(mr.RepairError, match="last iteration fixes_applied.json records as kept is 1"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "data" / "repair_log.json").exists()


def test_apply_encoding_fix_carries_its_encoding(toy):
    """Item 2: a kept encoding fix carries its test's m and fl into the merged iteration_1; a
    test no fix names keeps its baseline flags."""
    merged, work = toy
    out = _iterate(work, 1, [REMOVE, SPLIT, ENCODE], [_remove("IPA1", "D53"), _split_tb1,
                                                      _encode_t002])
    assert out["kept"] is True, out
    mr.apply(work, merged, workers=4)
    tests = {t["id"]: t for t in _json(merged / "refinement" / "iteration_1" /
                                       "reconciled_perturbation_dataset_snapshot.json")["perturbations"]}
    assert tests["TN_T002"]["m"] == {"X": 4.0} and tests["TN_T002"]["fl"] == ["checklist:reencoded"]
    assert tests["TN_T003"]["fl"] == ["checklist:baseline"]
    assert _json(merged / "data" / "repair_log.json")["fixes_by_action"][
        "perturbation_encoding"] == 1


def test_apply_replays_a_chain(toy):
    """Item 2: iteration 2 built on kept iteration 1 (each kept by the real rule, each putting
    one pair right): apply replays both, in order, as the merged iteration_1."""
    merged, work = toy
    assert _iterate(work, 1, [REMOVE], [_remove("IPA1", "D53")])["kept"] is True
    out = _iterate(work, 2, [REMOVE2, SPLIT], [_remove("I2", "D2"), _split_tb1], from_n=1)
    assert out["kept"] is True, out
    log = mr.apply(work, merged, workers=4)
    assert log["kept_iterations"] == [1, 2] and log["kept"] == 3
    eqs = {e["n"]: e for e in _json(merged / "refinement" / "iteration_1" /
                                    "equations_snapshot.json")["equations"]}
    assert "IPA1" not in eqs["D53"]["a"] and "I2" not in eqs["D2"]["a"] and "FC1" in eqs
    assert [f["action"] for f in _json(merged / "refinement" / "iteration_1" /
                                       "fixes_applied.json")["fixes"]] == [
        "edge_removal", "edge_removal", "node_split"]


@pytest.mark.parametrize("break_link, says", [
    # iteration 1 reverted, yet iteration 2 claims to build on it
    (lambda w: _mark(w, 1, kept=False, best=2), "the best iteration before 2 is 0"),
    # iteration 1 kept, but iteration 2 claims to be compared with iteration 0
    (lambda w: _mark(w, 2, base=0), "the best iteration before 2 is 1"),
])
def test_apply_refuses_a_broken_link(toy, break_link, says):
    merged, work = toy
    _iterate(work, 1, [REMOVE], [_remove("IPA1", "D53")], decide=False)
    _mark(work, 1)
    _iterate(work, 2, [REMOVE2], [_remove("I2", "D2")], from_n=1, decide=False)
    _mark(work, 2, base=1)
    break_link(work)
    with pytest.raises(mr.RepairError, match=says):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_refuses_a_from_edit_before_a_split(toy):
    """Item 3, the reviewer's case: kept iteration 1 quietly drops PH from IPA1 -> TB1's source
    networks; iteration 2's split, replayed on iteration 1, would then not copy the edge onto
    FC1. The undeclared from edit in iteration 1 is refused."""
    merged, work = toy
    it1 = _iterate(work, 1, [REMOVE], [_remove("IPA1", "D53")], decide=False)
    _edit(it1 / "network_snapshot.json", lambda d: next(
        e for e in d["edges"] if (e["s"], e["t"]) == ("IPA1", "TB1")).update(
        {"from": [{"net": "TN", "eid": "E3"}]}))
    _mark(work, 1)
    import snapshot_iteration
    it2 = snapshot_iteration.next_iteration(work, 1)
    # iteration 2 is exactly SPLIT on iteration 1, so iteration 2 alone shows nothing
    paths = __import__("best_model").iteration_paths(work, 1)
    state = mr.replay_snapshots(*mr._raw_snapshots(paths), [SPLIT], mr._networks(work))
    for name, data in zip(("network_snapshot.json", "equations_snapshot.json",
                           "reconciled_perturbation_dataset_snapshot.json"), state):
        mr._write(it2 / name, data)
    mr._write(it2 / "fixes_applied.json", {"iteration": 2, "date": "d", "fixes": [SPLIT]})
    _mark(work, 2, base=1)
    assert mr.undeclared_changes(work, 1, 2, [SPLIT]) == []
    with pytest.raises(mr.RepairError,
                       match=r"iteration 1: undeclared change edge IPA1 -> TB1: source networks"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_cleans_up_on_any_error(toy, monkeypatch):
    """Item 4: an unexpected error while writing leaves no half-made refinement/."""
    merged, work = toy
    _kept_split(work)

    def broken(*args, **kwargs):
        raise KeyError("injected")
    monkeypatch.setattr(mr, "_merged_report", broken)
    with pytest.raises(KeyError, match="injected"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()
    assert not (merged / "data" / "repair_log.json").exists()


def test_apply_reads_edge_judgements_from_the_merged_folder(toy):
    """Ruling AE: the work copy's evidence.json is agent-writable. Forged to call TN's
    confirmed D53 -> Bud unconfirmed, it fools a check on the work folder alone; apply reads
    that edge's judgement from the merged folder and refuses."""
    merged, work = toy
    bud = _fix("edge_removal", source="D53", target="Bud", removal_reason="unconfirmed_evidence")
    eid = next(e["eid"] for e in _json(work / "network" / "network.json")["edges"]
               if (e["s"], e["t"]) == ("D53", "Bud"))
    _edit(work / "data" / "evidence.json", lambda d: next(
        e for e in d["edges"] if e["eid"] == eid).update(judgement="unsupported"))
    assert mr.check_fixes(work, [REMOVE, bud]) == []
    _iterate(work, 1, [REMOVE, bud], [_remove("IPA1", "D53"), _remove("D53", "Bud")],
             decide=False)
    _mark(work, 1)
    with pytest.raises(mr.RepairError, match=r"fix 2 \(edge_removal D53 -> Bud\): its evidence is confirmed"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_nothing_kept(toy):
    """Review Focus 4: the real decide reverts a split that puts nothing right -> 'repair kept
    nothing', the merged folder gets no refinement/, and the summary's repaired block equals the
    merged one."""
    merged, work = toy
    assert _iterate(work, 1, [SPLIT], [_split_tb1])["kept"] is False
    out = mr.apply(work, merged, workers=4)
    log = _json(merged / "data" / "repair_log.json")
    assert log["kept"] == 0 and log["note"] == "repair kept nothing" and out["kept"] == 0
    assert not (merged / "refinement").exists()
    assert ms.main([str(merged)]) == 0
    summary = _json(merged / "validation" / "merge_summary.json")
    assert summary["repair"] == "kept_nothing"
    for prop in ms.PROPAGATORS:
        for t in summary[prop].values():
            assert t["repaired"] == t["merged"]
            assert t["repair_put_right"] == 0 and t["repair_newly_wrong"] == 0
    rows = list(csv.DictReader((merged / "validation" / "merge_scores.csv").open()))
    assert all(r["repaired_pred"] == r["merged_pred"] for r in rows)


def test_apply_without_any_decision(toy):
    """No refinement_report.json in the work folder: nothing was decided, so nothing is kept."""
    merged, work = toy
    assert mr.apply(work, merged)["kept"] == 0
    log = _json(merged / "data" / "repair_log.json")
    assert log["note"] == "repair kept nothing" and "no iteration was decided" in log["detail"]
    assert not (merged / "refinement").exists()


def test_apply_cli(toy, capsys):
    merged, work = toy
    _kept_split(work)
    assert mr.main(["apply", str(work)]) == 2           # the merged folder is named too
    assert mr.main(["apply", str(merged), str(merged)]) == 2     # not a work folder
    assert mr.main(["apply", str(work), str(merged)]) == 0
    assert "2 fixes" in capsys.readouterr().out
    assert mr.main(["apply", str(work), str(merged)]) == 1      # already applied


def test_apply_refuses_a_merged_folder_that_is_not_the_work_folders(toy, tmp_path):
    """Item 2: the merged folder comes from run_merge.sh, never from the agent-writable
    repair_marker.json. Another merged folder, or a marker naming another one, is refused."""
    merged, work = toy
    _kept_split(work)
    other = merged.parent / "Merged_y"
    shutil.copytree(merged, other)
    with pytest.raises(mr.RepairError, match="Repair_y"):
        mr.apply(work, other, workers=4)
    assert not (other / "refinement").exists()
    # the marker points apply at another merged folder: refused even with the right pair
    _edit(work / "data" / "repair_marker.json", lambda d: d.update(merged_dir=str(other)))
    with pytest.raises(mr.RepairError, match="repair_marker.json"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists() and not (other / "refinement").exists()


def test_score_three_stages(toy):
    """After the kept repair, the first pair of merge-broken shown tests is right again: the
    repaired fit on Tiller_Number's changed tests rises above the merged fit; held-back rows
    are scored too."""
    merged, work = toy
    _kept_split(work)
    mr.apply(work, merged, workers=4)
    assert ms.main([str(merged)]) == 0
    summary = _json(merged / "validation" / "merge_summary.json")
    tn = summary["loglinear"]["Tiller_Number"]
    assert tn["repaired"]["fit_changed"] > tn["merged"]["fit_changed"]
    assert tn["repair_put_right"] == 2 and tn["repair_newly_wrong"] == 0
    assert set(tn["repaired"]) == set(tn["merged"]) == set(tn["single"])
    rows = list(csv.DictReader((merged / "validation" / "merge_scores.csv").open()))
    held = [r for r in rows if r["test_id"] == HELD_PH]
    assert len(held) == 2 and all(r["repaired_pred"] for r in held)
    for tid in TARGET_PAIRS[0]:
        r = next(r for r in rows if r["test_id"] == tid and r["propagator"] == "loglinear")
        assert r["merged_pred"] != r["expected"] == r["repaired_pred"]


def test_addition_ends_a_source(tmp_path):
    """Ruling AD: an input added to a source node (Gx) makes it a non-source; the agent's
    snapshot saying so is the fixes' result, not an undeclared change."""
    add = {"iteration": 1, "action": "edge_addition", "description": "d", "reason": "r",
           "source": "D53", "target": "Gx", "sign": 1, "doi": "10.1234/gx"}
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]), fixes=GOOD_FIXES + [add])
    _edit(work / "data" / "evidence.json", lambda d: d["edges"].append(
        {"eid": "N009", "s": "D53", "t": "Gx", "x": 1, "judgement": "supported"}))
    eq = lambda n, it: next(e for e in _json(work / "refinement" / f"iteration_{it}" /
                                             "equations_snapshot.json")["equations"] if e["n"] == n)
    assert eq("Gx", 0)["src"] is True and eq("Gx", 1)["src"] is False
    assert mr.undeclared_changes(work, 0, 1, GOOD_FIXES + [add]) == []
    assert mr.decide(work, 1)["kept"] is True
    # left marked a source, Gx is named
    other = _decide_folder(tmp_path / "b", _iteration_rows(put_right=TARGETS[:3]),
                           fixes=GOOD_FIXES + [add])
    _edit(other / "refinement" / "iteration_1" / "equations_snapshot.json", lambda d: next(
        e for e in d["equations"] if e["n"] == "Gx").update(src=True))
    assert "equation of Gx changed (is_source)" in mr.undeclared_changes(other, 0, 1, GOOD_FIXES + [add])


def test_apply_recomputes_shortcuts_from_the_merged_folder(toy):
    """Ruling AF: the work copy's curated_edges.json is agent-writable. Forged to say TN's
    TB1 -| Bud came from PH, it makes that unmarked shortcut marked (its route TB1 -> Q -| Bud
    is then new to PH), which fools a check on the work folder alone; apply recomputes
    eligibility from the merged folder and refuses."""
    import merge_diagnose as md
    merged, work = toy
    row = next(r for r in md.find_shortcuts(work) if (r["s"], r["t"]) == ("TB1", "Bud"))
    assert row["marked"] is False and row["on_target_route"]
    _edit(work / "data" / "curated_edges.json", lambda d: next(
        e for e in d["edges"] if (e["s"], e["t"]) == ("TB1", "Bud")).update(
        {"from": [{"net": "PH", "eid": "E99"}]}))
    cut = _fix("edge_removal", source="TB1", target="Bud", removal_reason="redundant_shortcut",
               route=["TB1", "Q", "Bud"])
    assert mr.check_fixes(work, [REMOVE, cut]) == []
    assert mr.check_fixes(work, [REMOVE, cut], trusted=merged) != []
    _iterate(work, 1, [REMOVE, cut], [_remove("IPA1", "D53"), _remove("TB1", "Bud")],
             decide=False)
    _mark(work, 1)
    with pytest.raises(mr.RepairError, match=r"fix 2 \(edge_removal TB1 -> Bud\): not a "
                                             r"redundant shortcut the finder marks"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_refuses_an_edge_id_rename(toy):
    """Fix round 2, the re-reviewer's probe: kept iteration 1 quietly gives TN's confirmed
    D53 -> Bud an edge ID the merged evidence lacks; kept iteration 2 then removes it as
    unconfirmed_evidence. The rename is an undeclared change, and apply finds the edge's
    judgement through the merged network's own D53 -> Bud, not the renamed ID."""
    merged, work = toy
    it1 = _iterate(work, 1, [REMOVE], [_remove("IPA1", "D53")], decide=False)
    _edit(it1 / "network_snapshot.json", lambda d: next(
        e for e in d["edges"] if (e["s"], e["t"]) == ("D53", "Bud")).update(eid="ZZZ"))
    _mark(work, 1)
    bud = _fix("edge_removal", source="D53", target="Bud", removal_reason="unconfirmed_evidence")
    _iterate(work, 2, [bud], [_remove("D53", "Bud")], from_n=1, decide=False)
    _mark(work, 2, base=1)
    assert mr.check_fixes(work, [bud], base=1, iteration=2) == []      # the work folder is fooled
    assert any("its evidence is confirmed" in p
               for p in mr.check_fixes(work, [bud], base=1, iteration=2, trusted=merged))
    with pytest.raises(mr.RepairError) as err:
        mr.apply(work, merged, workers=4)
    assert "iteration 1: undeclared change edge D53 -> Bud: edge ID ZZZ differs" in str(err.value)
    assert ("iteration 2: disallowed fix 1 (edge_removal D53 -> Bud): its evidence is confirmed"
            in str(err.value))
    assert not (merged / "refinement").exists()


def test_apply_refuses_targets_that_differ_from_the_merged_scores(toy):
    """Ruling AG: a work repair_targets.json with an extra target, and its cached reference
    rewritten to match, passes decide; apply re-derives the plan from the merged folder's
    merge_scores.csv and refuses."""
    merged, work = toy
    path = work / "data" / "repair_targets.json"
    _edit(path, lambda d: d["targets"].append({**d["targets"][0], "test_id": "TN_T002"}))
    cache = _json(work / "refinement" / "iteration_0" / mr.REFERENCE)
    mr.write_reference(work, cache["K"], cache["n"], cache["detailed_results"])
    _kept_split(work)
    with pytest.raises(mr.RepairError, match="repair_targets.json \\(targets\\) differs") as err:
        mr.apply(work, merged, workers=4)
    # Item 10: the usual cause is named
    assert "merge_score" in str(err.value) and "after prepare" in str(err.value)
    assert not (merged / "refinement").exists()
    assert not (merged / "data" / "repair_log.json").exists()


# ---------------------------------------------------------------------------
# final-review fix wave
# ---------------------------------------------------------------------------

def _forge_iteration_0(work, name, change):
    """Edit a work iteration_0 snapshot and re-stamp the cached reference's checksums, as an
    agent could: decide then trusts the edited baseline."""
    _edit(work / "refinement" / "iteration_0" / name, change)
    cache = _json(work / "refinement" / "iteration_0" / mr.REFERENCE)
    mr.write_reference(work, cache["K"], cache["n"], cache["detailed_results"])


def _drop_input(d):
    eq = next(e for e in d["equations"] if e["n"] == "Bud")
    eq["a"] = [x for x in eq["a"] if x != "D53"]


@pytest.mark.parametrize("name, change, says", [
    ("equations_snapshot.json", _drop_input, "equations_snapshot.json"),
    ("network_snapshot.json", lambda d: d["metadata"].update(note="x"), "network_snapshot.json"),
    ("reconciled_perturbation_dataset_snapshot.json",
     lambda d: d["perturbations"][0].update(d="10.9/forged"),
     "reconciled_perturbation_dataset_snapshot.json"),
])
def test_apply_refuses_an_iteration_0_that_is_not_the_merged_baseline(toy, name, change, says):
    """Item 5: iteration 0 is the baseline every keep decision is measured from. Edited (its
    reference checksums forged to match), apply refuses before replaying anything."""
    merged, work = toy
    _forge_iteration_0(work, name, change)
    _kept_split(work)
    with pytest.raises(mr.RepairError, match=rf"iteration_0.*{re.escape(says)}"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_refuses_a_stale_work_folder(toy):
    """Item 5: the merged folder re-made after prepare (a --skip-agent rerun reuses the old
    work folder): its network no longer matches the work folder's iteration 0."""
    merged, work = toy
    _kept_split(work)
    path = merged / "network" / "network.json"
    path.write_text(json.dumps(_json(path), indent=2))
    with pytest.raises(mr.RepairError, match="stale"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_refused_apply_leaves_a_log(toy):
    """Item 6: a refused apply writes {"refused", "agent_exit"} to the merged folder's repair
    log (nothing else), and merge_score records the outcome; a success records agent_exit."""
    merged, work = toy
    _kept_split(work)
    _edit(work / "refinement" / "iteration_1" / "fixes_applied.json",
          lambda d: d["fixes"].append(_fix("test_exclusion", test_id="TN_T001")))
    assert mr.main(["apply", str(work), str(merged), "--agent-exit", "3"]) == 1
    log = _json(merged / "data" / "repair_log.json")
    assert set(log) == {"refused", "agent_exit"} and log["agent_exit"] == 3
    assert "test_exclusion TN_T001" in log["refused"]
    assert not (merged / "refinement").exists()
    assert ms.main([str(merged)]) == 0
    summary = _json(merged / "validation" / "merge_summary.json")
    assert summary["repair"] == "refused"
    for prop in ms.PROPAGATORS:
        for t in summary[prop].values():
            assert t["repaired"] == t["merged"]


def test_apply_records_the_agent_exit(toy):
    merged, work = toy
    _kept_split(work)
    assert mr.main(["apply", str(work), str(merged), "--agent-exit", "0"]) == 0
    assert _json(merged / "data" / "repair_log.json")["agent_exit"] == 0
    before = (merged / "data" / "repair_log.json").read_text()
    # refused as already applied: the applied repair's log stands
    assert mr.main(["apply", str(work), str(merged), "--agent-exit", "1"]) == 1
    assert (merged / "data" / "repair_log.json").read_text() == before
    assert mr.main(["apply", str(work), str(merged), "--agent-exit", "x"]) == 2


def test_apply_without_an_agent_records_no_exit(toy):
    """--skip-agent: no agent ran, so agent_exit is null."""
    merged, work = toy
    assert mr.main(["apply", str(work), str(merged)]) == 0
    log = _json(merged / "data" / "repair_log.json")
    assert log["agent_exit"] is None and log["note"] == "repair kept nothing"


@pytest.mark.parametrize("log, outcome", [
    (None, "not_run"),
    ({"note": "no merge-broken shown tests"}, "no_targets"),
    ({"refused": "x", "agent_exit": 0}, "refused"),
    ({"kept": 0, "note": "repair kept nothing"}, "kept_nothing"),
])
def test_summary_repair_outcome(toy, log, outcome):
    merged, _ = toy
    if log is not None:
        mr._write(merged / "data" / "repair_log.json", log)
    assert ms.repair_outcome(merged) == outcome
    mr._write(merged / "data" / "repair_log.json", {"kept": 2})
    with pytest.raises(ms.ScoreError, match="refinement"):      # kept, yet not repaired
        ms.repair_outcome(merged)


ENCODE_A = {"iteration": 1, "action": "perturbation_encoding", "test_id": "TN_A",
            "description": "d", "reason": "r", "name_sync_cid": "C001"}


@pytest.mark.parametrize("fixes", [[], [ENCODE_A] * 6])
def test_decide_refuses_an_iteration_outside_the_fix_cap(tmp_path, fixes):
    """Item 7: an iteration holds 1 to 5 fixes (MAX_FIXES)."""
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]), fixes=fixes)
    with pytest.raises(mr.RepairError, match=r"1 to 5 fixes \(MAX_FIXES\)"):
        mr.decide(work, 1)
    assert not (work / "refinement" / "refinement_report.json").exists()
    assert "results" not in _json(work / "refinement" / "iteration_1" / "fixes_applied.json")


def test_validate_and_decide_refuse_an_iteration_above_the_cap(tmp_path):
    """Item 7: at most 2 iterations (MAX_ITERATIONS)."""
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    it3 = work / "refinement" / "iteration_3"
    shutil.copytree(work / "refinement" / "iteration_1", it3)
    for command in (mr.validate, mr.decide):
        with pytest.raises(mr.RepairError, match=r"cap of 2 iterations \(MAX_ITERATIONS\)"):
            command(work, 3)


def test_apply_refuses_a_kept_iteration_above_the_cap(toy):
    merged, work = toy
    for n in (1, 2):
        _iterate(work, n, [SPLIT], [_split_tb1], decide=False)
    _iterate(work, 3, [REMOVE], [_remove("IPA1", "D53")], from_n=0, decide=False)
    _mark(work, 3, base=0)
    with pytest.raises(mr.RepairError, match=r"iteration 3.*cap of 2 iterations"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_apply_refuses_a_kept_iteration_above_the_fix_cap(toy):
    merged, work = toy
    _iterate(work, 1, [REMOVE, SPLIT] + [ENCODE] * 4, [_remove("IPA1", "D53"), _split_tb1],
             decide=False)
    _mark(work, 1)
    with pytest.raises(mr.RepairError, match=r"iteration 1.*6 fixes.*1 to 5 fixes"):
        mr.apply(work, merged, workers=4)
    assert not (merged / "refinement").exists()


def test_decide_refuses_results_older_than_the_snapshots(tmp_path):
    """Item 8: snapshots edited after validate would be judged on results that did not score
    them; decide asks for validate again. Results without checksums are refused too."""
    work = _decide_folder(tmp_path, _iteration_rows(put_right=TARGETS[:3]))
    it1 = work / "refinement" / "iteration_1"
    _edit(it1 / "network_snapshot.json", lambda d: d["metadata"].update(note="x"), restamp=False)
    with pytest.raises(mr.RepairError, match="network_snapshot.json changed after validate"):
        mr.decide(work, 1)
    _edit(it1 / mr.RESULTS, lambda d: d.pop("snapshot_sha256"))
    with pytest.raises(mr.RepairError, match="validate"):
        mr.decide(work, 1)
    assert not (work / "refinement" / "refinement_report.json").exists()


def test_validate_records_snapshot_checksums(tmp_path):
    import snapshot_iteration
    from test_merge_diagnose import tiller_work
    work = tiller_work(tmp_path)
    it = snapshot_iteration.next_iteration(work)
    mr.validate(work, 1)
    assert _json(it / mr.RESULTS)["snapshot_sha256"] == mr.snapshot_sums(work, 1)


def test_shortcut_rules_off_route_and_into_a_trait(tmp_path):
    """Item 10: a shortcut the finder marks but no target's route uses, and a direct edge into
    a trait node (never a shortcut, so never listed), are both refused as redundant_shortcut."""
    import merge_diagnose as md
    work = _decide_folder(tmp_path, _baseline_rows())
    rows = {(r["s"], r["t"]): r for r in md.find_shortcuts(work)}
    assert rows["A", "C"]["marked"] is True and rows["A", "C"]["on_target_route"] == []
    assert ("Bud", "Tiller_Number") not in rows
    base = {"iteration": 1, "description": "d", "reason": "r", "action": "edge_removal",
            "removal_reason": "redundant_shortcut"}
    off_route = mr.check_fixes(work, [{**base, "source": "A", "target": "C",
                                       "route": ["A", "B", "C"]}])
    assert len(off_route) == 1 and "not a redundant shortcut the finder marks" in off_route[0]
    into_trait = mr.check_fixes(work, [{**base, "source": "Bud", "target": "Tiller_Number",
                                        "route": ["Bud", "TB1", "Tiller_Number"]}])
    assert len(into_trait) == 1 and "edge into a trait node" in into_trait[0]


def test_kegg_grounded_edge_is_not_unconfirmed(tmp_path):
    """Gx -| Bud: the reader left it unsupported, but KEGG grounded it (status database), so
    it may not be removed as unconfirmed evidence; an edge addition backed only by a KEGG
    grounded row counts as confirmed."""
    work = _decide_folder(tmp_path, _baseline_rows())
    ev_path = work / "data" / "evidence.json"
    ev = _json(ev_path)
    for row in ev["edges"]:
        if row["eid"] == "M006":
            row.update({"verification": "database", "verification_reason": "KEGG osa: R00001"})
    ev["edges"].append({"eid": "N003", "s": "Gx", "t": "D53", "x": -1,
                        "judgement": "unsupported", "verification": "database"})
    mr._write(ev_path, ev)
    base = {"iteration": 1, "description": "d", "reason": "r"}
    (problem,) = mr.check_fixes(work, [{**base, "action": "edge_removal", "source": "Gx",
                                        "target": "Bud", "removal_reason": "unconfirmed_evidence"}])
    assert "grounded by KEGG reactions" in problem
    assert mr.check_fixes(work, [{**base, "action": "edge_addition", "source": "Gx",
                                  "target": "D53", "sign": -1, "doi": "10.1234/x"}]) == []
