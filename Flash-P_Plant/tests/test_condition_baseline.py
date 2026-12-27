"""cb: condition — mutant vs wild type, both under the test's own condition (exo).

The baseline is wild type under the same exo (the gene modifiers removed), the mirror of
cb: mutant (the treatment removed). Before, a gene + condition test could only be scored
against the mutant alone (the automatic rescue switch) or with its condition dropped, which
is what Step 3 did in the Stay Green and Electron Transport Rate runs.
"""
import json
import subprocess
import sys

import pytest

import encoding_checklist as ec
import validation_common as vc

SG = "Stay_Green_In_Sorghum"      # Darkness -| PHYB in the fixture network
RESULTS = {"flashp_validator.py": "script_validation_results.json",
           "ode_validator.py": "ode_validation_results.json",
           "rwr_validator.py": "rwr_validation_results.json"}


def _tests_file(path, rows):
    path.write_text(json.dumps({"metadata": {"phenotype_node": "Stay_Green"},
                                "perturbations": rows}), encoding="utf-8")
    return path


def _row(tid, g, pt, m, exo, cb, ed="dn"):
    return {"id": tid, "g": g, "pt": pt, "ed": ed, "ng": sorted(set(m) | set(exo)),
            "m": m, "exo": exo, "cb": cb, "rt": "em", "d": "10.1111/t"}


CONDITION = _row("T001", "PHYB + Darkness", "cmb", {"PHYB": 0.0}, {"Darkness": 1.0}, "condition")
DARK_ONLY = _row("T002", "Darkness", "trt", {}, {"Darkness": 1.0}, "WT")
MUTANT_ONLY = _row("T003", "PHYB", "ko", {"PHYB": 0.0}, {}, "WT")
AUTO_RESCUE = _row("T004", "PHYB + Darkness", "cmb", {"PHYB": 0.0}, {"Darkness": 1.0}, "WT")
# A deficiency is m < 1 on its ENVIRONMENT node (exo is additive), so a shared deficiency
# is part of the condition: the baseline is wild type under the same deficiency.
LOW_N_CONDITION = _row("T005", "PHYB + Low nitrogen", "cmb",
                       {"PHYB": 0.0, "Nitrogen_Supply": 0.5}, {}, "condition")
LOW_N_ONLY = _row("T006", "Low nitrogen", "trt", {"Nitrogen_Supply": 0.5}, {}, "WT")
LOW_N_MUTANT = _row("T007", "PHYB + Low nitrogen", "cmb",
                    {"PHYB": 0.0, "Nitrogen_Supply": 0.5}, {}, "WT")


def test_loader_keeps_condition_and_uses_the_tests_exo_as_the_baseline(tmp_path):
    perts = vc.load_perturbations(str(_tests_file(tmp_path / "reconciled_perturbation_dataset.json", [CONDITION, AUTO_RESCUE])))
    cond, rescue = perts
    assert cond.comparison_baseline == "condition"          # not switched to 'mutant'
    assert cond.baseline_modifiers == {} and cond.baseline_exogenous == {"Darkness": 1.0}
    assert rescue.comparison_baseline == "mutant"            # unchanged automatic switch
    assert vc.normalise_comparison_baseline(" Condition ") == "condition"


def test_environment_modifiers_are_part_of_the_condition(tmp_path):
    f = _tests_file(tmp_path / "reconciled_perturbation_dataset.json", [LOW_N_CONDITION, LOW_N_MUTANT])
    cond, wt = vc.load_perturbations(str(f), environment_nodes={"Nitrogen_Supply", "Darkness"})
    assert cond.baseline_modifiers == {"Nitrogen_Supply": 0.5} and cond.baseline_exogenous == {}
    assert wt.comparison_baseline == "WT" and wt.baseline_modifiers == {}
    # without the node types the loader cannot tell a condition from a gene
    assert vc.load_perturbations(str(f))[0].baseline_modifiers == {}


def test_environment_nodes_are_read_from_the_network_or_the_equations(shared_dir):
    net = shared_dir.parent.parent / "tests" / "fixtures" / SG / "network"
    expected = {"Post_Anthesis_Drought", "Nitrogen_Supply", "Darkness", "High_Temperature", "Leaf_Age"}
    assert vc.environment_nodes(str(net / "network.json")) == expected
    assert vc.environment_nodes(str(net / "algebraic_equations.json")) == expected


def test_condition_is_part_of_the_duplicate_key():
    assert vc.encoding_key(CONDITION) != vc.encoding_key(AUTO_RESCUE)


def _run(shared_dir, script, net):
    proc = subprocess.run([sys.executable, str(shared_dir / script), str(net)],
                          cwd=str(net.parent), capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    data = json.loads((net / "validation" / RESULTS[script]).read_text())
    return {r["test_id"]: r for r in data["detailed_results"]}


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_condition_baseline_is_wild_type_under_the_condition(shared_dir, net_copy, script):
    net = net_copy(SG)
    _tests_file(net / "data" / "reconciled_perturbation_dataset.json",
                [CONDITION, DARK_ONLY, MUTANT_ONLY, AUTO_RESCUE])
    res = _run(shared_dir, script, net)
    cond, dark, rescue = res["T001"], res["T002"], res["T004"]
    assert cond["comparison_baseline"] == "condition"
    # baseline = wild type in darkness; perturbed = the mutant in darkness
    assert cond["comparison_baseline_value"] == pytest.approx(dark["perturbed_value"])
    assert cond["perturbed_value"] == pytest.approx(rescue["perturbed_value"])
    # the automatic rescue switch compares against the mutant alone instead
    assert rescue["comparison_baseline"] == "mutant"
    assert rescue["comparison_baseline_value"] == pytest.approx(res["T003"]["perturbed_value"])


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_a_shared_deficiency_baseline_is_wild_type_under_the_deficiency(shared_dir, net_copy, script):
    net = net_copy(SG)
    _tests_file(net / "data" / "reconciled_perturbation_dataset.json",
                [LOW_N_CONDITION, LOW_N_ONLY, LOW_N_MUTANT])
    res = _run(shared_dir, script, net)
    cond, low_n, mutant = res["T005"], res["T006"], res["T007"]
    assert cond["comparison_baseline_value"] == pytest.approx(low_n["perturbed_value"])
    assert cond["perturbed_value"] == pytest.approx(mutant["perturbed_value"])
    assert mutant["comparison_baseline_value"] != pytest.approx(low_n["perturbed_value"])


# --------------------------------------------------------------------------- the detector
NODES = {"PHYB", "NAP", "Darkness", "Low_Temperature", "NDH", "Rubisco", "RAF1", "ARF2",
         "TFAM123", "Strigolactone"}
MEMBERS = {"TFAM123": ["TFAM1", "TFAM2", "TFAM3"]}


def _flagged(row):
    t = dict(row)
    ec.apply_checklist([t], None, None, network_nodes=NODES, members=MEMBERS)
    return "condition_unencoded" in (t.get("fl") or [])


@pytest.mark.parametrize("row", [
    _row("T1", "NAP + Darkness", "cmb", {"NAP": 0.0}, {}, "WT"),                  # a node, dropped
    _row("T2", "CRR6 + Low_Temperature", "cmb", {"NDH": 0.0}, {}, "WT"),          # a node, dropped
    _row("T3", "PGR5 + Fluctuating_Light", "cmb", {"PGR5": 0.0}, {}, "WT"),       # no node, dropped
    _row("T4", "PHYB (phyB-9) + Darkness (5 d)", "cmb", {"PHYB": 0.0}, {}, "WT"),
])
def test_condition_unencoded_is_flagged(row):
    assert _flagged(row)


@pytest.mark.parametrize("row", [
    CONDITION,                                                                     # encoded
    _row("T5", "RBCL + RBCS", "oe", {"Rubisco": 2.0}, {}, "WT"),                   # not a combined test
    _row("T6", "ARF2A + ARF2B", "dko", {"ARF2": 0.0}, {}, "WT"),
    _row("T7", "TMF + TFAM1 + TFAM2 + TFAM3", "cmb", {"TMF": 0.0, "TFAM123": 0.0}, {}, "WT"),
    _row("T8", "D14 + GR24", "rsc", {"D14": 0.0}, {"Strigolactone": 1.0}, "mutant"),
    _row("T9", "STM3 oe + FUL1 ko", "ep", {"STM3": 2.0, "FUL1": 0.0}, {}, "epistasis"),
])
def test_condition_unencoded_leaves_encoded_and_gene_only_tests_alone(row):
    assert not _flagged(row)


def test_condition_unencoded_is_a_warning_flag():
    import export_supplementary as ex
    import check_network_structure as cns
    assert "condition_unencoded" in ec.FLAG_TYPES and "condition_unencoded" in ec.SCRIPT_FLAGS
    assert ex._is_warning_flag("condition_unencoded")
    assert "condition_unencoded" in cns.ENCODING_FLAG_TYPES


# ``be``: the supplied nodes the baseline shares — a treatment or a rescue under a supplied
# condition. Without it a condition baseline takes the treatment too (compared with itself) and a
# mutant baseline drops the condition.
TREAT_UNDER_DARK = dict(_row("T010", "Drought + Darkness", "trt", {},
                             {"Post_Anthesis_Drought": 1.0, "Darkness": 1.0}, "condition"),
                        be={"Darkness": 1.0})
RESCUE_UNDER_DARK = dict(_row("T011", "PHYB + Drought + Darkness", "rsc", {"PHYB": 0.0},
                              {"Post_Anthesis_Drought": 1.0, "Darkness": 1.0}, "mutant"),
                         be={"Darkness": 1.0})


def test_be_is_loaded_and_part_of_the_duplicate_key(tmp_path):
    f = _tests_file(tmp_path / "reconciled_perturbation_dataset.json", [TREAT_UNDER_DARK, RESCUE_UNDER_DARK])
    treat, rescue = vc.load_perturbations(str(f))
    assert treat.comparison_baseline == "condition" and treat.baseline_exogenous == {"Darkness": 1.0}
    assert rescue.comparison_baseline == "mutant" and rescue.baseline_exogenous == {"Darkness": 1.0}
    no_be = {k: v for k, v in TREAT_UNDER_DARK.items() if k != "be"}
    assert vc.encoding_key(TREAT_UNDER_DARK) != vc.encoding_key(no_be)


@pytest.mark.parametrize("script", sorted(RESULTS))
def test_a_treatment_or_rescue_under_a_supplied_condition_keeps_only_the_condition(shared_dir, net_copy, script):
    net = net_copy(SG)
    _tests_file(net / "data" / "reconciled_perturbation_dataset.json",
                [CONDITION, DARK_ONLY, TREAT_UNDER_DARK, RESCUE_UNDER_DARK])
    res = _run(shared_dir, script, net)
    # the treatment under darkness is compared with wild type in darkness
    assert res["T010"]["comparison_baseline_value"] == pytest.approx(res["T002"]["perturbed_value"])
    # the rescue under darkness is compared with the mutant in darkness
    assert res["T011"]["comparison_baseline"] == "mutant"
    assert res["T011"]["comparison_baseline_value"] == pytest.approx(res["T001"]["perturbed_value"])
