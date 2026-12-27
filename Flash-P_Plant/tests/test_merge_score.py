"""Per-trait fit of the merged network against each single network (merge_score)."""
import csv
import json
from pathlib import Path

import pytest

import merge_networks as mg
import merge_score as ms
from merge_fixture import make_net

PROPS = ("hill", "loglinear")
P = lambda t: {"id": t, "ty": "P"}
G = lambda i: {"id": i, "ty": "G"}


def _test(tid, gene, ed="dn", **kw):
    return {"id": tid, "g": gene, "pt": "ko", "ed": ed, "ng": [gene], "m": {gene: 0.0},
            "exo": {}, "cb": "WT", "rt": "em", "d": "10.1/x", "sp": "Oryza sativa", **kw}


def _edge(eid, s, t, x=1):
    return {"eid": eid, "s": s, "t": t, "x": x, "d": "10.1/a"}


def _merged(tmp_path, tn, ph):
    # the merged folder is deliberately not beside the source runs
    merged = tmp_path / "out" / "merged"
    (merged / "data").mkdir(parents=True)
    (merged / "data" / "name_map.json").write_text(json.dumps(
        {"networks": {"TN": tn.name, "PH": ph.name}, "rename": {"TN": {}, "PH": {}},
         "decisions": []}))
    mg.merge(merged, [tn, ph])
    return merged


def _disjoint(tmp_path, extra_tn=()):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [_edge("E1", "A", "Tiller_Number")],
                  [_test("T001", "A"), _test("T002", "A", ed="up", pt="oe", m={"A": 2.0}),
                   _test("T003", "A", ed="nc", pt="oe", m={"A": 3.0}), *extra_tn],
                  held=["T002"])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("B"), P("Plant_Height")],
                  [_edge("E1", "B", "Plant_Height", -1)], [_test("T001", "B", ed="up")])
    return _merged(tmp_path, tn, ph)


def _shared(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number",
                  [G("G"), G("Hub"), P("Tiller_Number")],
                  [_edge("E1", "G", "Tiller_Number"), _edge("E2", "Hub", "Tiller_Number", -1)],
                  [_test("T001", "G")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("G"), G("Hub"), P("Plant_Height")],
                  [_edge("E1", "G", "Hub", -1), _edge("E2", "Hub", "Plant_Height")],
                  [_test("T001", "G")])
    return _merged(tmp_path, tn, ph)


def test_merge_does_not_change_disjoint_networks(tmp_path):
    merged = _disjoint(tmp_path)
    rows = ms.score(merged)
    assert {r["propagator"] for r in rows} == {"hill", "loglinear"}
    assert len(rows) == 8
    for r in rows:
        assert r["single_pred"] is not None and r["merged_pred"] is not None
        assert r["expected"] is not None
        assert r["single_pred"] == r["merged_pred"]
        # a plain activating chain: knockout lowers, overexpression raises the trait
        assert r["single_pred"] == {"TN_T001": "decreased", "TN_T002": "increased",
                                    "TN_T003": "increased", "PH_T001": "increased"}[r["test_id"]]
        assert r["new_edges_on_paths"] == ""
    assert {r["test_id"] for r in rows} == {"TN_T001", "TN_T002", "TN_T003", "PH_T001"}
    assert {r["held_out"] for r in rows if r["test_id"] == "TN_T002"} == {True}
    summary = ms.summarise(rows)
    for prop in summary.values():
        for t in prop.values():
            assert t["flipped_right_to_wrong"] == 0 and t["flipped_wrong_to_right"] == 0


def _flip_toy(tmp_path, expected):
    """TN: G and Hub both activate the trait. PH: G inhibits Hub. Overexpressing G raises the
    trait in TN alone; in the merged network it also lowers Hub, which wins. Verified under
    the swept K, n of both propagators (see the parametrised expectations)."""
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("G"), G("Hub"), P("Tiller_Number")],
                  [_edge("E1", "G", "Tiller_Number"), _edge("E2", "Hub", "Tiller_Number")],
                  [_test("T001", "G", ed=expected, pt="oe", m={"G": 5.0})])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("G"), G("Hub"), P("Plant_Height")],
                  [_edge("E1", "G", "Hub", -1), _edge("E2", "Hub", "Plant_Height")],
                  [_test("T001", "G", ed="up")])
    return _merged(tmp_path, tn, ph)


# expected direction -> {propagator: (single_pred, merged_pred)}, flips (right to wrong, wrong to right)
FLIPS = [("dn", {"hill": ("increased", "decreased"), "loglinear": ("increased", "decreased")}, 0, 1),
         ("nc", {"hill": ("unchanged", "decreased"), "loglinear": ("unchanged", "increased")}, 1, 0)]


@pytest.mark.parametrize("expected, preds, right_to_wrong, wrong_to_right", FLIPS)
def test_shared_route_flip_counted(tmp_path, expected, preds, right_to_wrong, wrong_to_right):
    merged = _flip_toy(tmp_path, expected)
    rows = ms.score(merged)
    summary = ms.summarise(rows)
    tn_rows = [r for r in rows if r["test_id"] == "TN_T001"]
    assert len(tn_rows) == 2
    for r in tn_rows:
        assert (r["single_pred"], r["merged_pred"]) == preds[r["propagator"]]
        edges = r["new_edges_on_paths"].split(";")
        assert edges == ["G>Hub"]      # PH's edge; TN's own G>, Hub>Tiller_Number are excluded
        t = summary[r["propagator"]]["Tiller_Number"]
        assert t["tests"] == 1
        assert t["flipped_right_to_wrong"] == right_to_wrong
        assert t["flipped_wrong_to_right"] == wrong_to_right
        assert t["not_converged"] == 0
        # the other trait is untouched by the flip
        assert summary[r["propagator"]]["Plant_Height"]["flipped_right_to_wrong"] == 0


def test_fit_classes_by_value(tmp_path):
    """TN_T001 (shown, expected decrease) and TN_T002 (held, expected increase) are predicted
    right; TN_T003 (shown, expected no change) is predicted 'increased', wrong."""
    summary = ms.summarise(ms.score(_disjoint(tmp_path)))
    for prop in PROPS:
        tn = summary[prop]["Tiller_Number"]
        assert tn["tests"] == 3
        assert (tn["scored"], tn["scored_one_side"], tn["not_scored"]) == (3, 0, 0)
        for side in ("single", "merged"):
            assert tn[side] == {"fit_all": 66.7, "n_all": 3, "fit_shown": 50.0, "n_shown": 2,
                                "fit_held": 100.0, "n_held": 1, "fit_changed": 100.0,
                                "n_changed": 2, "fit_no_change": 0.0, "n_no_change": 1}
        ph = summary[prop]["Plant_Height"]
        assert ph["merged"] == {"fit_all": 100.0, "n_all": 1, "fit_shown": 100.0, "n_shown": 1,
                                "fit_held": None, "n_held": 0, "fit_changed": 100.0,
                                "n_changed": 1, "fit_no_change": None, "n_no_change": 0}


def test_unscored_duplicate_is_not_counted_right(tmp_path):
    """C1: TN_T004 is a duplicate_of TN_T001, which the validator does not score on either
    side. It must not enter any fit (None == None would count it right) and is reported."""
    merged = _disjoint(tmp_path, extra_tn=[_test("T004", "A", fl=["duplicate_of:T001"])])
    rows = ms.score(merged)
    dup = [r for r in rows if r["test_id"] == "TN_T004"]
    assert len(dup) == 2 and all(r["scored"] == "neither" for r in dup)
    assert all(r["scored"] == "both" for r in rows if r["test_id"] != "TN_T004")
    summary = ms.summarise(rows)
    for prop in PROPS:
        tn = summary[prop]["Tiller_Number"]
        assert tn["tests"] == 4
        assert (tn["scored"], tn["scored_one_side"], tn["not_scored"]) == (3, 0, 1)
        for side in ("single", "merged"):
            assert tn[side]["fit_all"] == 66.7 and tn[side]["n_all"] == 3
            assert tn[side]["fit_shown"] == 50.0 and tn[side]["n_shown"] == 2
        assert tn["flipped_right_to_wrong"] == tn["flipped_wrong_to_right"] == 0


def test_row_scored_on_one_side(tmp_path):
    """C1: a row only one side scored counts for that side's fit alone, is never compared
    against None, and takes no part in the flip counts."""
    base = {"trait": "T", "held_out": False, "propagator": "hill", "merged_converged": None}
    rows = [{**base, "test_id": "a", "expected": "increased", "single_pred": "increased",
             "merged_pred": None, "scored": "single_only"},
            {**base, "test_id": "b", "expected": "decreased", "single_pred": "decreased",
             "merged_pred": "increased", "scored": "both", "merged_converged": True}]
    t = ms.summarise(rows)["hill"]["T"]
    assert (t["tests"], t["scored"], t["scored_one_side"], t["not_scored"]) == (2, 1, 1, 0)
    assert t["single"]["fit_all"] == 100.0 and t["single"]["n_all"] == 2
    assert t["merged"]["fit_all"] == 0.0 and t["merged"]["n_all"] == 1
    assert t["flipped_right_to_wrong"] == 1 and t["flipped_wrong_to_right"] == 0


def test_held_out_excluded_from_selection(tmp_path, monkeypatch):
    merged = _disjoint(tmp_path)
    seen = []
    real = ms.selection_fit

    def spy(report, held):
        seen.append(set(held))
        return real(report, held)

    monkeypatch.setattr(ms, "selection_fit", spy)
    ms.sweep(merged, ms.PROPAGATORS["hill"])
    assert seen and all(h == {"TN_T002"} for h in seen)
    assert len(seen) == 24


def test_summary_uses_fit_word(tmp_path):
    merged = _disjoint(tmp_path)
    assert ms.main([str(merged)]) == 0
    text = (merged / "validation" / "merge_summary.json").read_text()
    assert "accuracy" not in text.lower()
    summary = json.loads(text)
    t = summary["hill"]["Tiller_Number"]
    assert t["merged"]["fit_all"] is None or isinstance(t["merged"]["fit_all"], float)
    for key in ("fit_all", "fit_shown", "fit_held", "fit_changed", "fit_no_change"):
        assert key in t["single"] and key in t["merged"]
    csv_rows = list(csv.DictReader((merged / "validation" / "merge_scores.csv").open()))
    assert len(csv_rows) == 8
    assert "accuracy" not in (merged / "validation" / "merge_scores.csv").read_text().lower()


def test_missing_source_run_is_named(tmp_path):
    merged = _disjoint(tmp_path)
    import shutil
    shutil.rmtree(tmp_path / "PH_run")
    with pytest.raises(ms.ScoreError, match="PH_run"):
        ms.score(merged)


def test_repaired_stage_counts():
    """repair_put_right: merge-broken shown tests (right single, wrong merged) right after
    repair; repair_newly_wrong: shown tests right merged and wrong, or not scored, after it."""
    base = {"trait": "T", "held_out": False, "propagator": "hill", "scored": "both",
            "merged_converged": True, "repaired_converged": True, "repaired_scored": True}
    rows = [
        # merge-broken, put right
        {**base, "test_id": "a", "expected": "increased", "single_pred": "increased",
         "merged_pred": "decreased", "repaired_pred": "increased"},
        # right merged, wrong after repair
        {**base, "test_id": "b", "expected": "decreased", "single_pred": "decreased",
         "merged_pred": "decreased", "repaired_pred": "unchanged"},
        # right merged, not scored after repair: counts as newly wrong
        {**base, "test_id": "c", "expected": "decreased", "single_pred": "decreased",
         "merged_pred": "decreased", "repaired_pred": None, "repaired_scored": False},
        # held back, merge-broken, put right: counted apart from the shown tests
        {**base, "test_id": "d", "held_out": True, "expected": "increased",
         "single_pred": "increased", "merged_pred": "decreased", "repaired_pred": "increased"},
    ]
    t = ms.summarise(rows)["hill"]["T"]
    assert t["repair_put_right"] == 1 and t["repair_newly_wrong"] == 2
    assert t["repair_put_right_held"] == 1 and t["repair_newly_wrong_held"] == 0
    assert t["repaired"]["n_all"] == 3 and t["repaired"]["fit_all"] == 66.7
    assert t["merged"]["fit_all"] == 50.0


def test_parallel_sweep_gives_the_serial_rows(tmp_path):
    """Item 9: the K, n grid runs on a worker pool, one ODE validation per grid point; the
    rows (K, n and every prediction) are those of the serial sweep."""
    merged = _flip_toy(tmp_path, "nc")
    assert ms.score(merged, workers=4) == ms.score(merged, workers=1)


def test_single_side_is_cached_within_a_run(tmp_path, monkeypatch):
    """Item 9: run_merge.sh scores twice per run; the single networks have not changed, so the
    second run reuses their sweeps (--single-cache) and writes the same rows. A source run that
    changed is swept again."""
    merged = _flip_toy(tmp_path, "nc")
    cache = merged / "validation" / "merge_single_cache.json"
    assert ms.main([str(merged), "--single-cache", str(cache)]) == 0
    first = (merged / "validation" / "merge_scores.csv").read_text()
    swept = []
    real = ms.sweep

    def spy(net_dir, *args, **kwargs):
        swept.append(Path(net_dir).name)
        return real(net_dir, *args, **kwargs)

    monkeypatch.setattr(ms, "sweep", spy)
    assert ms.main([str(merged), "--single-cache", str(cache)]) == 0
    assert swept == ["merged", "merged"]                   # one sweep per propagator
    assert (merged / "validation" / "merge_scores.csv").read_text() == first
    # PH's network changes: only PH is swept again
    path = tmp_path / "PH_run" / "network" / "network.json"
    data = json.loads(path.read_text())
    data["metadata"]["note"] = "edited"
    path.write_text(json.dumps(data))
    swept.clear()
    assert ms.main([str(merged), "--single-cache", str(cache)]) == 0
    assert sorted(swept) == ["PH_run", "PH_run", "merged", "merged"]
