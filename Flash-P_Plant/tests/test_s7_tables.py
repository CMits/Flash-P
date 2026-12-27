"""Table S7 copies the validators' per-test CSVs of the reported model. When refinement keeps
the baseline (best_iteration 0) the reported model is refinement/iteration_0/, which holds byte
copies of the baseline's JSON results but no CSVs: the CSVs then come from validation/, whose
results iteration_0 copies (rice_grain_size_trim_2 and _trim_4 had no Table S7a–c)."""
import json

import best_model
import export_supplementary as ex

NAMES = ("validation_results.csv", "ode_validation_results.csv", "rwr_validation_results.csv")


def _best(net, n):
    rp = net / "refinement" / "refinement_report.json"
    d = json.loads(rp.read_text())
    d.setdefault("metadata", {})["best_iteration"] = n
    rp.write_text(json.dumps(d))


def _csvs(folder, tag):
    for name in NAMES:
        (folder / name).write_text(f"test_id,{tag}\n")


def test_best_iteration_0_takes_the_csvs_from_validation(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    _best(net, 0)
    _csvs(net / "validation", "baseline")
    paths = best_model.best_model(net)
    assert paths.iteration == 0
    srcs = ex.validation_csv_sources(net, paths)
    assert [s.parent.name if s else None for s, _ in srcs] == ["validation"] * 3
    assert [d for _, d in srcs] == ["Table_S7a_algebraic_results.csv", "Table_S7b_ode_results.csv",
                                    "Table_S7c_rwr_results.csv"]


def test_iteration_0_csvs_win_when_present(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    _best(net, 0)
    _csvs(net / "validation", "baseline")
    _csvs(net / "refinement" / "iteration_0", "it0")
    srcs = ex.validation_csv_sources(net, best_model.best_model(net))
    assert all(s.parent.name == "iteration_0" for s, _ in srcs)


def test_a_later_iteration_never_takes_the_baseline_csvs(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    _best(net, 1)
    _csvs(net / "validation", "baseline")
    for name in NAMES:
        (net / "refinement" / "iteration_1" / name).unlink(missing_ok=True)
    srcs = ex.validation_csv_sources(net, best_model.best_model(net))
    assert [s for s, _ in srcs] == [None, None, None]
