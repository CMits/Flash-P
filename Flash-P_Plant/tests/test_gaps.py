"""Self-review gap closers (Task 12)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parent.parent / "Agent" / "shared"


def test_atlas_node_types_reads_toon(net_copy):
    import light_io
    from provenance.atlas_out import _node_types
    net = net_copy("Stay_Green_In_Sorghum")               # JSON curated file
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    from toon_helpers import write_toon
    write_toon(net / "data" / "curated_edges.json", cur, "curated_edges")
    assert (net / "data" / "curated_edges.json").read_text().startswith("#meta")
    types = _node_types(str(net))
    assert types and all(isinstance(v, str) for v in types.values())


def test_pipeline_inputs_accepts_toon(net_copy):
    import light_io
    net = net_copy("Stay_Green_In_Sorghum")
    for rel, kind in (("data/curated_edges.json", "curated_edges"), ("data/perturbation_dataset.json", "perturbation_dataset")):
        data = light_io.load(str(net / rel))
        from toon_helpers import write_toon
        write_toon(net / rel, data, kind)
        assert (net / rel).read_text().startswith("#meta")
    for step in ("2", "3"):
        p = subprocess.run([sys.executable, str(SHARED / "validate_pipeline_inputs.py"), str(net), "--step", step],
                           cwd=str(net.parent), capture_output=True, text=True, timeout=120)
        assert "INVALID JSON" not in p.stdout, p.stdout
        assert p.returncode == 0, p.stdout[-1500:]


def test_schema_threshold_defaults_match_validation_common():
    from validation_common import DIRECTION_THRESHOLD
    from schemas import network as sn, perturbation as sp, validation as sv
    defaults = []
    for mod in (sn, sp, sv):
        for obj in vars(mod).values():
            fields = getattr(obj, "model_fields", None) or {}
            if "direction_threshold" in fields:
                defaults.append((f"{mod.__name__}.{obj.__name__}", fields["direction_threshold"].default))
    assert defaults, "expected at least one schema with a direction_threshold field"
    for name, d in defaults:
        assert d == DIRECTION_THRESHOLD, f"{name} default {d} != {DIRECTION_THRESHOLD}"


def test_fit_original_labels_column(net_copy):
    import best_model
    import export_supplementary as ex
    import light_io
    assert "fit_original_labels" in ex.FIT_COLUMNS
    assert ex.FIT_COLUMNS.index("fit_original_labels") == ex.FIT_COLUMNS.index("tests_excluded") + 1
    net = net_copy("Stay_Green_In_Sorghum")
    base = ex.fit_columns(net)
    # Sorghum's refinement relabelled T101-T103 (dn -> up, no ed0; found against iteration_0,
    # as structure check 8 does): the reported method (ODE) fits 93 of 97 tests, and scored
    # against the original labels those three are wrong, so fit on original labels is 90 / 97.
    assert base["fit_post_refinement"] == 95.9
    assert base["fit_original_labels"] == round(100.0 * 90 / 97, 1)
    # Simulate one refinement relabel that the model now fits: original-label fit must drop.
    # The relabel is written where REFINEMENT writes it: the best iteration's tests (R14).
    paths = best_model.best_model(net)
    raw = light_io.read_raw(str(paths.tests), "reconciled")
    results = best_model.results_in(paths.results_dir)
    res = results[best_model.reported_method(results)]
    hit = next(r for r in res["detailed_results"] if r["correct"] and r["expected_direction"] in ("increased", "decreased"))
    rec = next(p for p in raw["perturbations"] if p["id"] == hit["test_id"])
    rec["ed0"] = "dn" if hit["expected_direction"] == "increased" else "up"
    paths.tests.write_text(json.dumps(raw))
    after = ex.fit_columns(net)
    assert after["fit_original_labels"] < base["fit_original_labels"]


def test_legacy_network_without_evidence_or_refinement(net_copy):
    """Older networks never ran Step 1.6 or refinement: structure check, export and fit columns
    must still work (check 7 skipped, evidence counts zero, pre == post fit)."""
    import export_supplementary as ex
    net = net_copy("Bud_Outgrowth_In_Pea")
    (net / "data" / "evidence.json").unlink()
    shutil.rmtree(net / "refinement")
    p = subprocess.run([sys.executable, str(SHARED / "check_network_structure.py"), str(net), "--dry-run"],
                       cwd=str(net.parent), capture_output=True, text=True, timeout=300)
    assert p.returncode in (0, 1) and "Traceback" not in p.stderr, p.stderr[-1500:]
    assert "skipped" in p.stdout.lower()          # check 7 notes that no checksum is recorded
    cols = ex.fit_columns(net)
    assert cols["fit_pre_refinement"] == cols["fit_post_refinement"]
    assert cols["evidence_co_mentioned"] == cols["evidence_ungrounded"] == 0
    p = subprocess.run([sys.executable, str(SHARED / "export_supplementary.py"), str(net)],
                       cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert p.returncode == 0, p.stderr[-1500:]


@pytest.mark.parametrize("script", ["ode_validator.py", "rwr_validator.py"])
def test_cli_resolves_relative_path_from_cwd(net_copy, script):
    net = net_copy("Bud_Outgrowth_In_Pea")
    p = subprocess.run([sys.executable, str(SHARED / script), net.name],
                       cwd=str(net.parent), capture_output=True, text=True, timeout=900)
    assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-1500:]
    out = "ode_validation_results.json" if script.startswith("ode") else "rwr_validation_results.json"
    assert "metrics" in json.loads((net / "validation" / out).read_text())


@pytest.mark.parametrize("script", ["ode_validator.py", "rwr_validator.py"])
def test_cli_missing_dir_exits_nonzero(tmp_path, script):
    p = subprocess.run([sys.executable, str(SHARED / script), "no_such_network"],
                       cwd=str(tmp_path), capture_output=True, text=True, timeout=120)
    assert p.returncode != 0


@pytest.mark.parametrize("script,out", [("ode_validator.py", "ode_validation_results.json"),
                                        ("rwr_validator.py", "rwr_validation_results.json")])
def test_cli_error_does_not_overwrite_results(net_copy, script, out):
    net = net_copy("Bud_Outgrowth_In_Pea")
    before = (net / "validation" / out).read_text()
    # Break the network so validate_network returns {"error": ...}
    for f in ("network/algebraic_equations.json", "network/network.json"):
        (net / f).unlink()
    p = subprocess.run([sys.executable, str(SHARED / script), str(net)],
                       cwd=str(net.parent), capture_output=True, text=True, timeout=300)
    assert p.returncode != 0
    assert (net / "validation" / out).read_text() == before
