"""Run folders: every run writes into its own folder,
`networks/<Phenotype_Slug>_<Sp>__<mode>_<YYYYMMDD-HHMM>/`, so runs of one trait coexist and the
Studio shows each, labelled by the part after `__`."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

import run_folder

ROOT = Path(__file__).resolve().parent.parent
WHEN = datetime(2026, 10, 8, 15, 32)


@pytest.mark.parametrize("species, code", [
    ("Oryza sativa", "Osa"),
    ("Sorghum bicolor", "Sbi"),
    ("Arabidopsis thaliana", "Ath"),
    ("Solanum lycopersicum", "Sly"),
    ("Zea mays", "Zma"),
    ("oryza sativa", "Osa"),
    ("Oryza sativa subsp. japonica", "Osa"),
    ("Pisum sativum L.", "Psa"),
    ("Brassica × napus", "Bna"),
    ("Brassica x napus", "Bna"),
    ("  Triticum   aestivum ", "Tae"),
    ("Sorghum", "Sor"),
])
def test_species_code(species, code):
    assert run_folder.species_code(species) == code


@pytest.mark.parametrize("species", ["", "  ", "123"])
def test_species_code_refuses_a_missing_species(species):
    with pytest.raises(ValueError):
        run_folder.species_code(species)


def test_folder_name():
    assert (run_folder.folder_name("Grain_Size", "Oryza sativa", "trim", WHEN)
            == "Grain_Size_Osa__trim_20261008-1532")


@pytest.mark.parametrize("slug", ["grain_size", "Grain__Size", "Grain Size", "", "Grain_Size_"])
def test_folder_name_refuses_a_bad_slug(slug):
    with pytest.raises(ValueError):
        run_folder.folder_name(slug, "Oryza sativa", "max", WHEN)


def test_folder_name_refuses_a_bad_mode():
    with pytest.raises(ValueError):
        run_folder.folder_name("Grain_Size", "Oryza sativa", "fast", WHEN)


@pytest.mark.parametrize("name, parts", [
    ("Grain_Size_Osa__trim_20261008-1532", ("Grain_Size", "Osa", "trim_20261008-1532")),
    ("Grain_Size_Osa__trim_20261008-1532-2", ("Grain_Size", "Osa", "trim_20261008-1532-2")),
    ("Grain_Size__rice_grain_size_pro_1", ("Grain_Size", "", "rice_grain_size_pro_1")),
    ("Grain_Size", ("Grain_Size", "", "")),
    ("Bud_Outgrowth_In_Pea", ("Bud_Outgrowth_In_Pea", "", "")),
])
def test_parse_new_and_old_names(name, parts):
    p = run_folder.parse(name)
    assert (p.trait, p.species_code, p.run_id) == parts


def test_create_makes_the_folder_and_records_mode_phenotype_and_species(tmp_path):
    net = run_folder.create(tmp_path, "Grain_Size", "Oryza sativa", "trim", WHEN)
    assert net == tmp_path / "Grain_Size_Osa__trim_20261008-1532"
    assert (net / "data").is_dir()
    m = json.loads((net / "pipeline_manifest.json").read_text())
    assert m["run_mode"] == "trim"
    assert m["metadata"]["species"] == "Oryza sativa"
    assert m["metadata"]["phenotype"] == "Grain_Size"


def test_create_never_reuses_a_folder(tmp_path):
    a = run_folder.create(tmp_path, "Grain_Size", "Oryza sativa", "max", WHEN)
    b = run_folder.create(tmp_path, "Grain_Size", "Oryza sativa", "max", WHEN)
    c = run_folder.create(tmp_path, "Grain_Size", "Oryza sativa", "max", WHEN)
    assert a.name.endswith("-1532") and b.name.endswith("-1532-2") and c.name.endswith("-1532-3")
    assert run_folder.parse(c.name).run_id == "max_20261008-1532-3"


def test_cli_prints_the_folder(tmp_path):
    r = subprocess.run([sys.executable, str(ROOT / "Agent/shared/run_folder.py"), "Grain_Size",
                        "Oryza sativa", "--mode", "max", "--root", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    last = r.stdout.strip().splitlines()[-1]
    assert last.startswith("Run folder: ") and "Grain_Size_Osa__max_" in last
    assert "NET=" not in r.stdout
    assert Path(last[len("Run folder: "):]).is_dir()
    bad = subprocess.run([sys.executable, str(ROOT / "Agent/shared/run_folder.py"), "grain size",
                          "Oryza sativa", "--mode", "max", "--root", str(tmp_path)],
                         capture_output=True, text=True)
    assert bad.returncode == 2 and "Title_Case" in (bad.stdout + bad.stderr)


def test_cli_prints_a_path_relative_to_the_project_by_default(tmp_path):
    """The orchestrator passes <NET> to scripts run from the project root and to subagents, so
    the default folder is `networks/...` (relative), as before."""
    r = subprocess.run([sys.executable, str(ROOT / "Agent/shared/run_folder.py"), "Grain_Size",
                        "Oryza sativa", "--mode", "trim", "--dry-run"],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0, r.stderr
    last = r.stdout.strip().splitlines()[-1]
    assert last.startswith("Run folder: networks/Grain_Size_Osa__trim_")
    assert not (ROOT / last[len("Run folder: "):]).exists()


def test_a_manifest_without_species_takes_the_trait_from_a_new_style_folder(tmp_path):
    import record_provenance
    net = tmp_path / "Grain_Size_Osa__trim_20261008-1532"
    (net / "data").mkdir(parents=True)
    record_provenance.record_mode(net, "trim")
    m = json.loads((net / "pipeline_manifest.json").read_text())
    assert m["metadata"]["phenotype"] == "Grain_Size"


def _new_style_copy(net_copy, drop_phenotype=False):
    import shutil
    src = net_copy("Stay_Green_In_Sorghum")
    net = src.parent / "Stay_Green_Sbi__max_20261008-1532"
    shutil.move(str(src), str(net))
    if drop_phenotype:
        for rel in ("network/network.json",) + tuple(
                str(p.relative_to(net)) for p in net.glob("refinement/iteration_*/network_snapshot.json")):
            f = net / rel
            d = json.loads(f.read_text())
            d.get("metadata", {}).pop("phenotype", None)
            f.write_text(json.dumps(d))
    return net


def test_studio_and_export_labels_fall_back_to_the_trait(net_copy, tmp_path):
    import export_supplementary as ex
    import network_to_visual as viz
    net = _new_style_copy(net_copy, drop_phenotype=True)
    meta = viz.build_payload(net)["meta"]
    assert meta["slug"] == "Stay_Green_Sbi__max_20261008-1532"
    assert meta["phenotype"] == "Stay_Green"
    out = tmp_path / "master.csv"
    ex.export_master_test_level(net, out)
    import csv
    labels = {r["network"] for r in csv.DictReader(out.open())}
    assert labels == {"Stay Green"}, labels


def test_studio_also_takes_run_folders_from_elsewhere(tmp_path):
    import network_to_studio as studio
    for rel in ("networks/Grain_Size_Osa__trim_20261008-1532/network",
                "archive/Grain_Size__rice_grain_size_pro_1/network",
                "archive/Grain_Size__rice_grain_size_type1_1/network",
                "archive/Tiller_Number__sorghum_tiller_1/network"):
        (tmp_path / rel).mkdir(parents=True)
        (tmp_path / rel / "network.json").write_text("{}", encoding="utf-8")
    runs = studio.collect_runs(tmp_path / "networks",
                               [tmp_path / "archive/Grain_Size__rice_grain_size_pro_1",
                                tmp_path / "archive/Grain_Size__rice_grain_size_type1_1",
                                tmp_path / "archive/Grain_Size__rice_grain_size_pro_1"])
    assert [r.name for r in runs] == ["Grain_Size_Osa__trim_20261008-1532",
                                      "Grain_Size__rice_grain_size_pro_1",
                                      "Grain_Size__rice_grain_size_type1_1"]
    every = studio.collect_runs(tmp_path / "networks", [tmp_path / "archive"])
    assert len(every) == 4


def test_no_instruction_states_the_one_folder_per_trait_rule():
    """The old rule `networks/<Phenotype_Slug>/` made every run of a trait overwrite the last."""
    import sys as _s
    _s.path.insert(0, str(ROOT / "tests" / "instruction_lint"))
    import lint
    stale = [rel for rel in lint.INSTRUCTION_FILES + getattr(lint, "ADDED_FILES", [])
             if "<Phenotype_Slug>" in (ROOT / rel).read_text(encoding="utf-8")]
    assert stale == [], stale
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "Agent/shared/run_folder.py" in text and "_Osa__trim_" in text


def test_cheap_is_a_run_mode(tmp_path):
    """/run-flashp-cheap (2026-10-22): its folders and manifests say cheap."""
    net = run_folder.create(tmp_path, "Hypocotyl_Length", "Arabidopsis thaliana", "cheap", WHEN)
    assert net.name == "Hypocotyl_Length_Ath__cheap_20261008-1532"
    assert json.loads((net / "pipeline_manifest.json").read_text())["run_mode"] == "cheap"
    assert run_folder.parse(net.name).run_id == "cheap_20261008-1532"


def _source_run(tmp_path, additions, edges, snapshot=1, judge=1):
    src = tmp_path / "networks" / "Stay_Green_Sbi__trim_20261015-0427"
    (src / "data" / "fulltext").mkdir(parents=True)
    (src / "data" / "fulltext" / "p.txt").write_text("text")
    (src / "pipeline_manifest.json").write_text(json.dumps({"metadata": {"species": "Sorghum bicolor"}}))
    (src / "data" / "curated_edges.json").write_text(json.dumps({"metadata": {}, "nodes": {}, "edges": edges}))
    (src / "data" / "evidence.json").write_text(json.dumps({"edges": [{"eid": e["eid"]} for e in edges], "perturbations": []}))
    (src / "data" / "perturbation_dataset.json").write_text("{}")
    (src / "data" / "holdout.json").write_text(json.dumps({"held_out": ["T001"]}))
    (src / "data" / "_step1_snapshot").mkdir()
    (src / "data" / "_step1_snapshot" / "curated_edges.json").write_text(json.dumps({"edges": edges[:snapshot]}))
    (src / "data" / "literature_judge_report.json").write_text(json.dumps({"added_summary": {"edges": judge}}))
    (src / "data" / "reconciled_perturbation_dataset.json").write_text("{}")
    it = src / "refinement" / "iteration_1"
    it.mkdir(parents=True)
    it.joinpath("fixes_applied.json").write_text(json.dumps({"fixes": [
        {"action": "edge_addition", "source": s, "target": t, "sign": x} for s, t, x in additions]}))
    return src


def test_rebuild_copies_step1_data_and_leaves_out_refinement_edges(tmp_path):
    edges = [{"eid": "E1", "s": "A", "t": "B", "x": 1}, {"eid": "E2", "s": "B", "t": "P", "x": -1},
             {"eid": "E3", "s": "C", "t": "P", "x": 1}]
    # E1 from Step 1, E2 appended by the judge (and reused by REFINEMENT), E3 appended by REFINEMENT
    src = _source_run(tmp_path, [("B", "P", -1), ("C", "P", 1)], edges, snapshot=1, judge=1)
    net = run_folder.rebuild(tmp_path / "networks", src, "trim", WHEN)
    assert net.name == "Stay_Green_Sbi__trim_20261008-1532"
    data = net / "data"
    assert (data / "holdout.json").exists() and (data / "fulltext" / "p.txt").exists()
    assert not (data / "reconciled_perturbation_dataset.json").exists()
    assert [e["eid"] for e in json.loads((data / "curated_edges.json").read_text())["edges"]] == ["E1", "E2"]
    assert [e["eid"] for e in json.loads((data / "evidence.json").read_text())["edges"]] == ["E1", "E2"]
    meta = json.loads((net / "rebuilt_from.json").read_text())
    assert meta["refinement_edges_left_out"] == ["E3"] and meta["start_step"] == 2
    assert json.loads((net / "pipeline_manifest.json").read_text())["run_mode"] == "trim"


def test_rebuild_refuses_a_source_without_step_1_6(tmp_path):
    src = tmp_path / "networks" / "Stay_Green_Sbi__trim_20261015-0427"
    (src / "data").mkdir(parents=True)
    with pytest.raises(ValueError):
        run_folder.rebuild(tmp_path / "networks", src, "trim", WHEN)
