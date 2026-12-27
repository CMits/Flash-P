"""Plan 4 Task 3: Table S8's Algebraic 'parameters' is never blank (addendum §2 item 1)."""

import csv

import best_model
import export_supplementary as ex
import refined_fixture as rf


def _params(path):
    with open(path, newline="", encoding="utf-8") as f:
        return {r["method"]: r["parameters"] for r in csv.DictReader(f)}


def test_constant():
    assert ex.ALGEBRAIC_PARAMETERS == "fixed (no tuned parameters)"


def test_a_blank_algebraic_entry_in_method_comparison_is_filled(net_copy, tmp_path):
    net = net_copy("Stay_Green_In_Sorghum")          # its method_comparison.json has "" here
    out = tmp_path / "s8.csv"
    ex.export_method_comparison(net, out, paths=best_model.baseline_paths(net))
    p = _params(out)
    assert p["Algebraic"] == ex.ALGEBRAIC_PARAMETERS
    assert p["ODE"] == "K=1.0, n=1"


def test_a_written_algebraic_description_is_kept(net_copy, tmp_path):
    net = net_copy("Bud_Outgrowth_In_Pea")
    out = tmp_path / "s8.csv"
    ex.export_method_comparison(net, out, paths=best_model.baseline_paths(net))
    assert _params(out)["Algebraic"].startswith("fixed (geometric-mean")


def test_an_iteration_without_method_comparison_describes_the_algebraic_method(tmp_path):
    net = rf.build_refined_pea(tmp_path)
    assert not (net / "refinement" / "iteration_1" / "method_comparison.json").exists()
    out = tmp_path / "s8.csv"
    ex.export_method_comparison(net, out)
    p = _params(out)
    assert p["Algebraic"] == ex.ALGEBRAIC_PARAMETERS
    assert p["ODE"].startswith("K=")
