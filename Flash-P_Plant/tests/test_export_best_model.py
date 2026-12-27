"""Plan 3 Task 8: export, atlas, Cytoscape and visual read the best model (addendum P2, P7, R14).

Both committed fixtures carry refinement output whose best iteration (1) is byte-identical to
network/ and data/, so every test here first makes the best iteration DIFFERENT from the
baseline; otherwise reading the wrong folder would go unnoticed.
"""

import csv
import json
import subprocess
import sys
from pathlib import Path

import best_model
import export_supplementary as ex
import light_io


def _rows(path: Path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _run(shared_dir, script, *args, cwd):
    r = subprocess.run([sys.executable, str(shared_dir / script), *map(str, args)],
                       capture_output=True, text=True, cwd=str(cwd), timeout=600)
    assert r.returncode == 0 and "Traceback" not in r.stderr, r.stdout[-1500:] + r.stderr[-1500:]
    return r


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict):
    path.write_text(json.dumps(data), encoding="utf-8")


def _diverge_pea(net: Path) -> dict:
    """Make the pea fixture's best iteration (1) differ from network/, data/ and validation/:
    one edge fewer, one formula marked, one test fewer, a marked RWR kappa. Returns the
    expected best-iteration values."""
    paths = best_model.best_model(net)
    assert paths.label == "iteration_1"

    netj = _load(paths.network)
    dropped = netj["edges"].pop()
    _save(paths.network, netj)

    eqs = _load(paths.equations)
    eqs["equations"][5]["f"] = eqs["equations"][5]["f"] + "  # ITERATION_MARKER"
    _save(paths.equations, eqs)

    tests = _load(paths.tests)
    gone = tests["perturbations"].pop()["id"]
    _save(paths.tests, tests)

    rwr = paths.results_dir / "rwr_validation_results.json"
    res = _load(rwr)
    res["metrics"]["cohens_kappa"] = 0.1234
    _save(rwr, res)
    return {"n_edges": len(netj["edges"]), "dropped": (dropped["s"], dropped["t"]),
            "n_tests": len(tests["perturbations"]), "gone": gone}


# --------------------------------------------------------------------------- R14
def test_fit_columns_read_the_best_iterations_tests(net_copy):
    """ed0 and fl come from the best iteration's tests, not data/ (R14)."""
    net = net_copy("Stay_Green_In_Sorghum")
    paths = best_model.best_model(net)
    assert paths.label == "iteration_1"
    base = ex.fit_columns(net)
    assert base["tests_relabelled"] == 3           # T101-T103, found against iteration_0

    res = best_model.results_in(paths.results_dir)
    detailed = res[best_model.reported_method(res)]["detailed_results"]
    hit = next(r for r in detailed if r["correct"] and r["expected_direction"] == "increased")

    # A relabel written into data/ (where REFINEMENT must not write) changes nothing ...
    base_raw = light_io.read_raw(str(net / "data" / "reconciled_perturbation_dataset.json"), "reconciled")
    for t in base_raw["perturbations"]:
        if t["id"] == hit["test_id"]:
            t["ed0"] = "dn"
        t["fl"] = ["polarity_suspect"]
    _save(net / "data" / "reconciled_perturbation_dataset.json", base_raw)
    assert ex.fit_columns(net) == base

    # ... the same relabel in the best iteration's tests snapshot is counted.
    raw = light_io.read_raw(str(paths.tests), "reconciled")
    for t in raw["perturbations"]:
        if t["id"] == hit["test_id"]:
            t["ed0"] = "dn"
            t["fl"] = ["polarity_suspect"]
    _save(paths.tests, raw)
    after = ex.fit_columns(net)
    assert after["tests_relabelled"] == 4
    assert after["fit_original_labels"] < base["fit_original_labels"]
    others = [r for r in detailed if r["test_id"] != hit["test_id"]]
    assert after["fit_excluding_flagged"] == round(100.0 * sum(r["correct"] for r in others) / len(others), 1)


# --------------------------------------------------------------------------- duplicates (option i″)
def test_duplicate_and_replication_counts(net_copy, shared_dir):
    """duplicate_tests_skipped counts what the validators skipped (metrics.duplicate_tests;
    Plan 3 final review), n_papers: tests are counted as replicated; both flags show in
    Table S3, and neither drops a test from fit_excluding_flagged."""
    net = net_copy("Stay_Green_In_Sorghum")
    paths = best_model.best_model(net)
    base = ex.fit_columns(net)
    assert base["duplicate_tests_skipped"] == 0 and base["replicated_tests"] == 0

    detailed = best_model.results_in(paths.results_dir)["Algebraic"]["detailed_results"]
    kept = next(r["test_id"] for r in detailed if not r["correct"])      # a misfit test
    dups = [r["test_id"] for r in detailed if r["correct"]][:2]
    raw = light_io.read_raw(str(paths.tests), "reconciled")
    for t in raw["perturbations"]:
        if t["id"] == kept:
            t["fl"] = ["n_papers:3"]
        if t["id"] in dups:
            t["fl"] = [f"duplicate_of:{kept}"]
    _save(paths.tests, raw)
    # What a validator run would record had the two been genuine duplicates of ``kept``.
    for res_file in best_model.ITERATION_RESULT_NAMES.values():
        d = json.loads((paths.results_dir / res_file).read_text(encoding="utf-8"))
        d["metrics"]["duplicate_tests"] = list(dups)
        _save(paths.results_dir / res_file, d)

    fit = ex.fit_columns(net, method="Algebraic")
    assert fit["duplicate_tests_skipped"] == 2
    assert fit["replicated_tests"] == 1
    # Both are information flags: nothing drops out (real duplicates are not scored at all).
    assert fit["fit_excluding_flagged"] == round(100.0 * sum(r["correct"] for r in detailed) / len(detailed), 1)

    _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    sup = net / "supplementary"
    s3 = {r["test_id"]: r for r in _rows(sup / "Table_S3_reconciled_perturbations.csv")}
    assert "n_papers:3" in s3[kept]["flags"].split(";")
    assert f"duplicate_of:{kept}" in s3[dups[0]]["flags"].split(";")
    summary = _rows(sup / "Fig_Data" / "network_summary.csv")[0]
    assert summary["duplicate_tests_skipped"] == "2" and summary["replicated_tests"] == "1"
    s8 = _rows(sup / "Table_S8_method_comparison.csv")
    assert {r["duplicate_tests_skipped"] for r in s8} == {"2"}
    assert {r["replicated_tests"] for r in s8} == {"1"}


def test_fit_excluding_flagged_drops_warning_flags_only(net_copy):
    """Warning flags (and unknown or legacy ones) drop a test from fit_excluding_flagged;
    the information flags inv, n_papers: and duplicate_of: never do."""
    net = net_copy("Stay_Green_In_Sorghum")
    paths = best_model.best_model(net)
    detailed = best_model.results_in(paths.results_dir)["Algebraic"]["detailed_results"]
    misfits = [r["test_id"] for r in detailed if not r["correct"]]
    assert len(misfits) >= 5
    marks = {misfits[0]: ["inv"], misfits[1]: ["n_papers:2"], misfits[2]: ["twin:T001"],
             misfits[3]: ["inv", "polarity_suspect"], misfits[4]: ["opposite_class_cue"]}
    raw = light_io.read_raw(str(paths.tests), "reconciled")
    for t in raw["perturbations"]:
        if t["id"] in marks:
            t["fl"] = marks[t["id"]]
    _save(paths.tests, raw)

    dropped = set(misfits[2:5])
    rest = [r for r in detailed if r["test_id"] not in dropped]
    fit = ex.fit_columns(net, method="Algebraic")
    assert fit["fit_excluding_flagged"] == round(100.0 * sum(r["correct"] for r in rest) / len(rest), 1)
    assert ex._is_warning_flag("twin:T001") and ex._is_warning_flag("baseline_suspect")
    assert ex._is_warning_flag("opposite_class") and ex._is_warning_flag("paralog_suspect")
    assert not any(ex._is_warning_flag(f) for f in ("inv", "n_papers:2", "duplicate_of:T001"))
    assert ex._is_warning_flag("involved")            # a name without a colon matches exactly


# --------------------------------------------------------------------------- tables
def test_export_tables_come_from_the_best_iteration(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    want = _diverge_pea(net)
    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert "Model: iteration_1" in r.stdout
    sup = net / "supplementary"

    s3 = _rows(sup / "Table_S3_reconciled_perturbations.csv")
    assert len(s3) == want["n_tests"] and want["gone"] not in {x["test_id"] for x in s3}

    s4 = _rows(sup / "Table_S4_algebraic_equations.csv")
    assert any("ITERATION_MARKER" in x["formula"] for x in s4)
    # Only formula text changed, so the baseline ODE table still describes this model.
    assert (sup / "Table_S5_ode_equations.csv").exists()

    s8 = {x["method"]: x for x in _rows(sup / "Table_S8_method_comparison.csv")}
    assert s8["RWR"]["kappa"] == "0.1234"

    edges = _rows(sup / "Fig_Data" / "edge_list.csv")
    assert len(edges) == want["n_edges"]
    assert want["dropped"] not in {(x["source"], x["target"]) for x in edges}
    in_model = {(x["source"], x["target"]): x["in_model"]
                for x in _rows(sup / "Fig_Data" / "evidence_per_edge.csv")}
    assert in_model.get(want["dropped"]) == "False"

    summary = _rows(sup / "Fig_Data" / "network_summary.csv")[0]
    assert summary["rwr_kappa"] == "0.1234"


def test_ode_table_skipped_when_refinement_changed_the_equations(net_copy, shared_dir):
    """network/ode_equations.json describes the baseline; once refinement changes a node's
    regulators, printing it as the reported model's ODE table would be wrong."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    eq_path = best_model.best_model(net).equations
    eqs = _load(eq_path)
    q = next(q for q in eqs["equations"] if q.get("a"))
    q["a"] = q["a"][1:] + ["Decapitation"]
    _save(eq_path, eqs)
    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert not (net / "supplementary" / "Table_S5_ode_equations.csv").exists()
    assert "Table S5 skipped" in r.stdout
    assert (net / "supplementary" / "Table_S4_algebraic_equations.csv").exists()


def test_export_without_refinement_reads_the_baseline(net_copy, shared_dir):
    import shutil
    net = net_copy("Bud_Outgrowth_In_Pea")
    shutil.rmtree(net / "refinement")
    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert "Model: baseline" in r.stdout
    s3 = _rows(net / "supplementary" / "Table_S3_reconciled_perturbations.csv")
    recon = light_io.load(str(net / "data" / "reconciled_perturbation_dataset.json"))
    assert len(s3) == len(recon["perturbations"])
    assert (net / "supplementary" / "Table_S5_ode_equations.csv").exists()


# --------------------------------------------------------------------------- Cytoscape / visual
def test_cytoscape_builds_from_the_best_model_and_baseline_on_request(net_copy, shared_dir):
    net = net_copy("Bud_Outgrowth_In_Pea")
    want = _diverge_pea(net)
    n_base = len(light_io.load(str(net / "network" / "network.json"))["edges"])
    attrs = net / "network" / "cytoscape" / "edge_attributes.txt"

    r = _run(shared_dir, "network_to_cytoscape.py", net, cwd=net)
    assert "Model: iteration_1" in r.stdout
    assert len(attrs.read_text(encoding="utf-8").splitlines()) - 1 == want["n_edges"]

    r = _run(shared_dir, "network_to_cytoscape.py", net, "--baseline", cwd=net)
    assert "Model: baseline" in r.stdout
    assert len(attrs.read_text(encoding="utf-8").splitlines()) - 1 == n_base == want["n_edges"] + 1


def test_visual_builds_from_the_best_model_and_baseline_on_request(net_copy, shared_dir):
    import network_to_visual as viz
    net = net_copy("Bud_Outgrowth_In_Pea")
    want = _diverge_pea(net)
    payload = viz.build_payload(net)
    assert payload["meta"]["model"] == "iteration_1"
    assert payload["meta"]["n_edges"] == want["n_edges"]
    base = viz.build_payload(net, best_model.baseline_paths(net))
    assert base["meta"]["model"] == "baseline"
    assert base["meta"]["n_edges"] == want["n_edges"] + 1

    r = _run(shared_dir, "network_to_visual.py", net, "--no-static", "--baseline", cwd=net)
    assert "Model: baseline" in r.stdout
    assert (net / "network" / "visual" / "network.html").exists()
    r = _run(shared_dir, "network_to_visual.py", net, "--no-static", cwd=net)
    assert "Model: iteration_1" in r.stdout


# --------------------------------------------------------------------------- atlas (P7)
def _atlas_net(tmp_path: Path) -> Path:
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    ev = {
        "metadata": {"phenotype": "Bud Outgrowth", "species": "Pisum sativum"},
        "summary": {"papers": 2},
        "papers": {"10.1111/a": {"title": "A", "year": 2001},
                   "10.1111/sub": {"title": "Sub", "year": 2003}},
        "edges": [
            {"eid": "E1", "s": "RMS1", "t": "Strigolactone", "x": 1, "doi": "10.1111/a",
             "evidence": "s1", "verification": "co-mentioned"},
            {"eid": "E2", "s": "RMS5", "t": "Strigolactone", "x": 1, "doi": "10.1111/sub",
             "previous_doi": "10.1111/cited", "evidence": "s2", "verification": "substituted"},
            {"eid": "E3", "s": "D27", "t": "Strigolactone", "x": 1, "doi": "10.1111/b",
             "verification": "repaired"},
        ],
        "perturbations": [
            {"id": "T1", "g": "RMS1", "pt": "knockout", "ed": "increased", "doi": "10.1111/sub",
             "previous_doi": "10.1111/cited2", "verification": "substituted"},
        ],
    }
    (net / "data" / "evidence.json").write_text(json.dumps(ev), encoding="utf-8")
    return net


def test_atlas_substituted_rows_carry_both_dois(tmp_path):
    from provenance.atlas_out import export_atlas
    net = _atlas_net(tmp_path)
    out = export_atlas(str(net), out_dir=str(tmp_path / "atlas"))
    rows = [json.loads(line) for line in
            (tmp_path / "atlas" / "rows.jsonl").read_text(encoding="utf-8").splitlines()]
    edges = {r["source"]: r for r in rows if r["_table"] == "edge"}
    pert = next(r for r in rows if r["_table"] == "perturbation")

    assert edges["RMS5"]["verification"] == "substituted"
    assert edges["RMS5"]["cited_doi"] == "10.1111/cited"
    assert edges["RMS5"]["substitute_doi"] == "10.1111/sub"
    assert edges["RMS5"]["doi"] == "10.1111/sub"             # the paper the sentence is from
    assert edges["RMS1"]["verification"] == "co-mentioned"
    assert edges["RMS1"]["cited_doi"] == "10.1111/a" and edges["RMS1"]["substitute_doi"] == ""
    # a legacy substitution that did not keep the cited DOI: the substitute is still named
    assert edges["D27"]["verification"] == "substituted"
    assert edges["D27"]["cited_doi"] == "" and edges["D27"]["substitute_doi"] == "10.1111/b"
    assert pert["verification"] == "substituted"
    assert pert["cited_doi"] == "10.1111/cited2" and pert["substitute_doi"] == "10.1111/sub"

    bundle = json.loads(Path(out["edges_file"]).read_text(encoding="utf-8"))
    paper = next(p for e in bundle["edges"] if e["source"] == "RMS5" for p in e["papers"])
    assert paper["cited_doi"] == "10.1111/cited" and paper["verification"] == "substituted"
    assert bundle["provenance"]["model"] == "baseline"       # no network/ nor refinement/


def test_atlas_records_the_reported_model(net_copy, shared_dir, tmp_path):
    net = net_copy("Bud_Outgrowth_In_Pea")
    r = _run(shared_dir, "export_atlas.py", net, "--out", tmp_path / "atlas", cwd=net.parent)
    assert "Model: iteration_1" in r.stdout
    bundle = next(p for p in sorted((tmp_path / "atlas").glob("*.json"))
                  if p.name != "catalog_entry.json")
    assert json.loads(bundle.read_text(encoding="utf-8"))["provenance"]["model"] == "iteration_1"


# --------------------------------------------------------------------------- composite nodes
# Controller ruling on top of the brief: export_supplementary.py and network_to_cytoscape.py
# called evidence_join.match_edge without ``members``, so a composite edge (a node with
# ``mb``) that check 6 grounds through its members would be exported with no evidence.

def test_export_s1_grounds_composite_edge_through_a_members_record(tmp_path):
    """A composite node's own edge has no direct evidence record; a member's co-mentioned
    record grounds it, and Table S1's row must carry that status (not 'ungrounded')."""
    net = tmp_path / "CompositeExport"
    (net / "data").mkdir(parents=True)
    (net / "network").mkdir(parents=True)

    curated = {"metadata": {}, "nodes": {"D27_FAMILY": "GENE", "BRC1": "GENE"},
              "edges": [{"eid": "E001", "s": "D27_FAMILY", "t": "BRC1", "x": -1}]}
    (net / "data" / "curated_edges.json").write_text(json.dumps(curated), encoding="utf-8")

    netj = {"metadata": {"phenotype": "test", "species": "Pisum sativum"},
           "nodes": [{"id": "D27_FAMILY", "ty": "G", "mb": ["D27a", "D27b"]},
                     {"id": "BRC1", "ty": "G"}],
           "edges": []}
    (net / "network" / "network.json").write_text(json.dumps(netj), encoding="utf-8")

    ev = {"metadata": {}, "summary": {}, "papers": {},
         "edges": [{"s": "D27a", "t": "BRC1", "x": -1, "doi": "10.1111/member",
                    "verification": "co-mentioned",
                    "evidence": "D27a directly represses BRC1 (co-mentioned)."}],
         "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(ev), encoding="utf-8")

    data = light_io.load(str(net / "data" / "curated_edges.json"))
    out = tmp_path / "s1.csv"
    ex.export_edges(data, out, net)
    row = _rows(out)[0]
    assert row["source"] == "D27_FAMILY" and row["target"] == "BRC1"
    assert row["verification"] == "co-mentioned"
    assert row["evidence_sentence"] == "D27a directly represses BRC1 (co-mentioned)."

    # Without the network's composite members, the same edge is exported ungrounded.
    import evidence_join
    lookup = ex._EvidenceLookup(net)
    edge = data["edges"][0]
    direct = evidence_join.match_edge(edge, lookup.by_key)          # no members= -> no record
    assert direct is None


def test_cytoscape_grounds_composite_edge_through_a_members_record(tmp_path):
    """Same composite-through-members grounding, for network_to_cytoscape's GraphML export:
    the edge_evidence attribute must carry the member's sentence."""
    import evidence_join
    import network_to_cytoscape as ntc

    network = {"nodes": [{"id": "D27_FAMILY", "type": "GENE", "members": ["D27a", "D27b"]},
                         {"id": "BRC1", "type": "GENE"}],
              "edges": [{"source": "D27_FAMILY", "target": "BRC1", "sign": -1}]}
    evidence_index = evidence_join.index_edges({
        "edges": [{"s": "D27a", "t": "BRC1", "x": -1, "doi": "10.1111/member",
                  "verification": "co-mentioned",
                  "evidence": "D27a directly represses BRC1 (co-mentioned)."}]})

    out = tmp_path / "network.graphml"
    ntc.export_graphml(network, out, evidence_index)
    xml = out.read_text(encoding="utf-8")
    assert "D27a directly represses BRC1 (co-mentioned)." in xml

    # Without members=, the join finds nothing for the composite edge.
    edge = network["edges"][0]
    assert evidence_join.match_edge(edge, evidence_index) is None


def test_composite_members_come_from_the_best_iterations_network_not_the_baseline(tmp_path, shared_dir):
    """The composite node's ``mb`` is present ONLY in the best iteration's
    network_snapshot.json, not in network/network.json (the baseline never learned the
    membership refinement recorded). main() must ground Table S1's composite edge through
    the SAME best_model() result every other table uses -- not the hard-coded baseline."""
    net = tmp_path / "CompositeFromIteration"
    (net / "data").mkdir(parents=True)
    (net / "network").mkdir(parents=True)
    (net / "refinement" / "iteration_1").mkdir(parents=True)

    curated = {"metadata": {}, "nodes": {"D27_FAMILY": "GENE", "BRC1": "GENE"},
              "edges": [{"eid": "E001", "s": "D27_FAMILY", "t": "BRC1", "x": -1}]}
    (net / "data" / "curated_edges.json").write_text(json.dumps(curated), encoding="utf-8")

    ev = {"metadata": {}, "summary": {}, "papers": {},
         "edges": [{"s": "D27a", "t": "BRC1", "x": -1, "doi": "10.1111/member",
                    "verification": "co-mentioned",
                    "evidence": "D27a directly represses BRC1 (co-mentioned)."}],
         "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(ev), encoding="utf-8")

    # Baseline network: the composite node exists but carries NO members.
    baseline_net = {"metadata": {"phenotype": "test", "species": "Pisum sativum"},
                    "nodes": [{"id": "D27_FAMILY", "ty": "G"}, {"id": "BRC1", "ty": "G"}],
                    "edges": []}
    (net / "network" / "network.json").write_text(json.dumps(baseline_net), encoding="utf-8")

    # Best iteration's own network snapshot: the composite node DOES carry members.
    iter_net = {"metadata": {"phenotype": "test", "species": "Pisum sativum"},
               "nodes": [{"id": "D27_FAMILY", "ty": "G", "mb": ["D27a", "D27b"]},
                         {"id": "BRC1", "ty": "G"}],
               "edges": []}
    (net / "refinement" / "iteration_1" / "network_snapshot.json").write_text(
        json.dumps(iter_net), encoding="utf-8")
    (net / "refinement" / "iteration_1" / "algebraic_validation_results.json").write_text(
        json.dumps({"metrics": {"overall_accuracy": 90.0}}), encoding="utf-8")

    assert best_model.best_model(net).label == "iteration_1"        # sanity: refinement wins

    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert "Model: iteration_1" in r.stdout
    s1 = {row["source"]: row for row in _rows(net / "supplementary" / "Table_S1_edges.csv")}
    assert s1["D27_FAMILY"]["verification"] == "co-mentioned"
    assert s1["D27_FAMILY"]["evidence_sentence"] == "D27a directly represses BRC1 (co-mentioned)."


# --------------------------------------------------------------------------- controller ruling: S5 from the iteration's own ODE file
def test_s5_prefers_the_iterations_own_ode_equations_file(net_copy, shared_dir):
    """Task 3's ode_validator --iteration N writes ode_equations.json into the iteration's
    OWN results folder -- the Hill formulas actually simulated there -- and that file must
    be used even when the algebraic regulators changed (which would otherwise skip S5
    entirely under the _same_regulators fallback)."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    paths = best_model.best_model(net)
    eqs = _load(paths.equations)
    q = next(q for q in eqs["equations"] if q.get("a"))
    q["a"] = q["a"][1:] + ["Decapitation"]            # break _same_regulators
    _save(paths.equations, eqs)

    iter_ode = {"metadata": {"method": "ODE_Hill"},
               "equations": [{"node": "Decapitation", "activators": [], "inhibitors": [],
                              "formula": "ITERATION_OWN_ODE_MARKER"}]}
    (paths.results_dir / "ode_equations.json").write_text(json.dumps(iter_ode), encoding="utf-8")

    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert "Table S5 skipped" not in r.stdout
    s5 = _rows(net / "supplementary" / "Table_S5_ode_equations.csv")
    assert any("ITERATION_OWN_ODE_MARKER" in x["formula"] for x in s5)


def test_s5_falls_back_to_same_regulators_check_when_no_iteration_ode_file(net_copy, shared_dir):
    """The fallback branch (no iteration ode_equations.json): unchanged from before this
    fix round -- network/ode_equations.json is used only while the regulators match."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    paths = best_model.best_model(net)
    assert not (paths.results_dir / "ode_equations.json").exists()
    eqs = _load(paths.equations)
    q = next(q for q in eqs["equations"] if q.get("a"))
    q["a"] = q["a"][1:] + ["Decapitation"]            # break _same_regulators
    _save(paths.equations, eqs)

    r = _run(shared_dir, "export_supplementary.py", net, cwd=net.parent)
    assert not (net / "supplementary" / "Table_S5_ode_equations.csv").exists()
    assert "Table S5 skipped" in r.stdout


# --------------------------------------------------------------------------- legacy: no baseline network
def test_export_without_a_network_directory_fails_clearly_not_with_a_traceback(tmp_path, shared_dir):
    """A legacy run folder that has no network/network.json at all (never built, or built
    and later pruned) must fail clearly — exit 1 with a message naming the missing file —
    never exit 0 claiming success, and never with a traceback."""
    net = tmp_path / "NoNetwork"
    (net / "data").mkdir(parents=True)
    (net / "data" / "curated_edges.json").write_text(
        json.dumps({"metadata": {}, "nodes": {}, "edges": []}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(shared_dir / "export_supplementary.py"), str(net)],
                       capture_output=True, text=True, cwd=str(net.parent), timeout=600)
    assert "Traceback" not in r.stderr, r.stdout + r.stderr
    assert r.returncode == 1
    assert "no network file" in r.stderr and str(net / "network" / "network.json") in r.stderr
