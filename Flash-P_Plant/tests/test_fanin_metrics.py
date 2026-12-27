"""Phenotype fan-in metrics (user decision 2026-10-08, option 1). A gene wired straight to the
PHENOTYPE node predicts its own tests almost trivially, and a held-back test whose gene's direct
edge cites the same paper was in effect seen by the BUILDER. Export reports fit on tests two or
more edges from the phenotype, the count of tests on a direct edge and of direct inputs, and the
held-back fit leaves out those leaked tests (counted in `heldout_leaked`)."""
import json

import best_model
import builder_tests as bt
import export_supplementary as ex
import light_io


def _results_file(net, baseline=False):
    """The ODE results of the reported model (or of the baseline, which the held-back fit uses)."""
    d = best_model.iteration_dir(net, 0) if baseline else best_model.best_model(net).results_dir
    if not (d / "ode_validation_results.json").exists():
        d = net / "validation"
    return d / "ode_validation_results.json"


def _rows(net, baseline=False):
    return json.loads(_results_file(net, baseline).read_text())["detailed_results"]


def _changed(rows):
    return [r for r in rows if light_io.normalise_direction(r["expected_direction"]) != "unchanged"]


def test_fit_columns_split_by_path_length(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    f = _results_file(net)
    res = json.loads(f.read_text())
    first = _changed(res["detailed_results"])[0]["test_id"]
    for r in res["detailed_results"]:
        if r["test_id"] == first:
            r["path_length"] = 1                     # make one test sit on a direct edge
    f.write_text(json.dumps(res))
    rows = _changed(res["detailed_results"])
    cols = ex.fit_columns(net)
    far = [r for r in rows if (r.get("path_length") or 0) >= 2]
    assert cols["fit_mediated"] == round(100 * sum(r["correct"] for r in far) / len(far), 1)
    assert cols["tests_on_direct_edge"] == sum(1 for r in rows if r.get("path_length") == 1)
    assert {"fit_mediated", "tests_on_direct_edge", "phenotype_direct_inputs",
            "heldout_leaked"} <= set(ex.FIT_COLUMNS)


def test_phenotype_direct_inputs_counts_nodes_with_an_edge_into_the_phenotype(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    raw = json.loads((net / "network" / "network.json").read_text())
    want = len({e["s"] for e in raw["edges"] if e["t"] == "Stay_Green"})
    assert ex.fit_columns(net)["phenotype_direct_inputs"] == want


def _leak_one(net):
    """Hold back 5 tests and give the first one's gene a direct phenotype edge citing its paper."""
    rec = json.loads((net / "data" / "reconciled_perturbation_dataset.json").read_text())["perturbations"]
    raw_tests = {t["id"]: t for t in json.loads((net / "data" / "perturbation_dataset.json").read_text())["perturbations"]}
    scored = {r["test_id"] for r in _changed(_rows(net, baseline=True))}
    cand = [t for t in rec if t["id"] in scored]
    leaked = cand[0]
    gene = (leaked.get("ng") or [leaked["g"]])[0]
    # the other four on other genes, so only the first can leak through the new edge
    held = [leaked["id"]] + [t["id"] for t in cand[1:] if gene not in (t.get("ng") or [t["g"]])][:4]
    (net / "data" / "holdout.json").write_text(json.dumps({"held_out": held}))
    nw = json.loads((net / "network" / "network.json").read_text())
    nw["edges"] = [e for e in nw["edges"] if not (e["s"] == gene and e["t"] == "Stay_Green")]
    nw["edges"].append({"s": gene, "t": "Stay_Green", "x": 1, "eid": "E999", "d": raw_tests[held[0]]["d"]})
    (net / "network" / "network.json").write_text(json.dumps(nw))
    return held


def test_leaked_held_back_tests_are_found(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    held = _leak_one(net)
    assert bt.leaked_held_out(str(net), set(held)) == {held[0]}


def test_a_direct_edge_from_another_paper_is_no_leak(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    held = _leak_one(net)
    nw = json.loads((net / "network" / "network.json").read_text())
    nw["edges"][-1]["d"] = "10.9999/another.paper"
    (net / "network" / "network.json").write_text(json.dumps(nw))
    assert bt.leaked_held_out(str(net), set(held)) == set()


def test_held_back_fit_leaves_out_leaked_tests(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    held = _leak_one(net)
    cols = ex.fit_columns(net)
    rows = {r["test_id"]: r for r in _changed(_rows(net, baseline=True))}
    kept = [rows[t]["correct"] for t in held[1:]]
    assert cols["heldout_leaked"] == 1
    assert cols["tests_held_out"] == 5
    assert cols["fit_heldout_baseline"] == round(100 * sum(kept) / len(kept), 1)


def test_no_holdout_gives_blank_leak_count(net_copy):
    cols = ex.fit_columns(net_copy("Stay_Green_In_Sorghum"))
    assert cols["heldout_leaked"] == "" and cols["fit_heldout_baseline"] == ""


def test_reports_name_the_fan_in_columns():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for rel in ("Agent/ORCHESTRATOR.md", "Agent/EXPORT_AGENT.md",
                "Agent/shared/PIPELINE_REFERENCE.md"):
        text = (root / rel).read_text(encoding="utf-8")
        for col in ("phenotype_direct_inputs", "tests_on_direct_edge", "fit_mediated", "heldout_leaked"):
            assert col in text, (rel, col)
    assert "heldout_leaked" in (root / "CLAUDE.md").read_text(encoding="utf-8")
