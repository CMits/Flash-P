"""Task 4 — shared scoring: thresholds, Gorodkin MCC, new metrics keys,
inf serialisation, DOI/baseline loading, degenerate kappa strata."""
import inspect
import json
import math
import random

import pytest

import validation_common as vc
from validation_common import (
    DIRECTION_THRESHOLD, REFERENCE_THRESHOLD, TestResult,
    calculate_metrics, classify_direction, collect_unknown_modifier_nodes,
    format_detailed_result, load_perturbations, normalise_comparison_baseline,
)

TestResult.__test__ = False  # stop pytest trying to collect the dataclass


def _res(test_id, expected, ratio, threshold=DIRECTION_THRESHOLD):
    """A TestResult whose prediction is derived from `ratio`, as the validators do."""
    predicted = classify_direction(ratio, threshold)
    return TestResult(
        test_id=test_id, gene="G", perturbation_type="knockout",
        gene_modifier=0.0, wt_value=1.0,
        perturbed_value=ratio if math.isfinite(ratio) else 1.0,
        comparison_baseline="WT", comparison_baseline_value=1.0,
        ratio=ratio, log2_fold_change=math.log2(ratio) if 0 < ratio < math.inf else math.inf,
        direction_threshold=threshold, predicted_direction=predicted,
        expected_direction=expected, correct=(predicted == expected),
        phenotype_node="P", converged=True, iterations=5,
    )


def _hand_example():
    # 5 increased, all correct; 3 decreased, all correct;
    # 2 expected unchanged but ratio 1.03 -> predicted increased at 0.01.
    return ([_res(f"up{i}", "increased", 2.0) for i in range(5)]
            + [_res(f"dn{i}", "decreased", 0.5) for i in range(3)]
            + [_res(f"nc{i}", "unchanged", 1.03) for i in range(2)])


# ---------------------------------------------------------------- thresholds

def test_threshold_constants():
    assert DIRECTION_THRESHOLD == 0.01
    assert REFERENCE_THRESHOLD == 0.05
    default = inspect.signature(classify_direction).parameters["threshold"].default
    assert default == DIRECTION_THRESHOLD


def test_classify_direction_uses_one_percent_by_default():
    assert classify_direction(1.02) == "increased"
    assert classify_direction(0.98) == "decreased"
    assert classify_direction(1.005) == "unchanged"
    assert classify_direction(1.02, REFERENCE_THRESHOLD) == "unchanged"
    assert classify_direction(math.inf) == "increased"


# ---------------------------------------------------------------- MCC

def test_gorodkin_mcc_hand_computed():
    m = calculate_metrics(_hand_example())
    assert m["overall_accuracy"] == 80.0
    assert m["confusion_matrix"]["matrix"] == [[5, 0, 0], [0, 3, 0], [2, 0, 0]]
    # t = (5,3,2), p = (7,3,0), c = 8, s = 10:
    # (8*10 - 44) / sqrt((100 - 58) * (100 - 38)) = 36 / sqrt(2604) = 0.705476
    assert m["mcc"] == pytest.approx(36 / math.sqrt(2604), abs=1e-4)
    assert m["mcc"] == 0.7055
    assert round(36 / math.sqrt(2604), 3) == 0.705
    # the old mean-of-one-vs-rest value was 0.8273 (unchanged class dropped)
    assert m["mcc"] != pytest.approx(0.8273, abs=1e-3)
    assert m["cohens_kappa"] == pytest.approx(0.6429, abs=1e-4)


def _gorodkin_from_one_hot(pairs, labels=("increased", "decreased", "unchanged")):
    """Independent R_K: covariance of one-hot matrices, each column centred on
    its own mean, summed over classes (Gorodkin 2004, eq. 8)."""
    n = len(pairs)
    X = [[1.0 if e == l else 0.0 for l in labels] for e, _ in pairs]
    Y = [[1.0 if p == l else 0.0 for l in labels] for _, p in pairs]

    def cov(A, B):
        total = 0.0
        for k in range(len(labels)):
            ma = sum(row[k] for row in A) / n
            mb = sum(row[k] for row in B) / n
            total += sum((A[i][k] - ma) * (B[i][k] - mb) for i in range(n))
        return total

    den = math.sqrt(cov(X, X) * cov(Y, Y))
    return cov(X, Y) / den if den > 0 else 0.0


def test_gorodkin_mcc_matches_one_hot_covariance_on_random_sets():
    rng = random.Random(7)
    ratios = {"increased": 2.0, "decreased": 0.5, "unchanged": 1.0}
    labels = list(ratios)
    for _ in range(25):
        results = []
        for i in range(rng.randint(6, 40)):
            exp = rng.choice(labels)
            results.append(_res(f"t{i}", exp, ratios[rng.choice(labels)]))
        pairs = [(r.expected_direction, r.predicted_direction) for r in results]
        assert calculate_metrics(results)["mcc"] == pytest.approx(
            _gorodkin_from_one_hot(pairs), abs=1e-4)


def test_mcc_zero_when_undefined():
    results = [_res(f"t{i}", "increased", 2.0) for i in range(4)]
    assert calculate_metrics(results)["mcc"] == 0.0


# ---------------------------------------------------------------- new keys

def test_reference_and_direction_only_fit():
    m = calculate_metrics(_hand_example())
    # at 0.05 the two ratio-1.03 tests become 'unchanged' -> all 10 correct
    assert m["fit_at_reference_threshold"] == 100.0
    # 8 up/down tests, all move the right way; unchanged tests excluded
    assert m["direction_only_fit"] == 100.0


def test_direction_only_fit_ignores_threshold():
    results = [
        _res("a", "increased", 1.005),   # below 1% -> predicted unchanged, but moved up
        _res("b", "decreased", 1.2),     # wrong way
        _res("c", "increased", math.inf),
        _res("d", "unchanged", 1.0),     # excluded
    ]
    m = calculate_metrics(results)
    assert m["overall_accuracy"] == 50.0          # c and d correct
    assert m["direction_only_fit"] == pytest.approx(66.7)   # a, c of a, b, c
    assert m["fit_at_reference_threshold"] == 50.0


def test_direction_only_fit_none_without_directional_tests():
    m = calculate_metrics([_res("d", "unchanged", 1.0)])
    assert m["direction_only_fit"] is None


def test_reference_threshold_can_be_disabled():
    m = calculate_metrics(_hand_example(), reference_threshold=None)
    assert m["fit_at_reference_threshold"] is None


def test_skipped_and_unknown_default_and_passthrough():
    m = calculate_metrics(_hand_example())
    assert m["skipped_tests"] == [] and m["unknown_modifier_nodes"] == {}
    m = calculate_metrics(_hand_example(), skipped_tests=["T9"],
                          unknown_modifier_nodes={"up0": ["NOPE"]})
    assert m["skipped_tests"] == ["T9"]
    assert m["unknown_modifier_nodes"] == {"up0": ["NOPE"]}


def test_build_validation_report_carries_new_keys():
    rep = vc.build_validation_report(
        network_name="n", phenotype="p", species="s", method="Algebraic",
        parameters={}, results=_hand_example(), total_perturbations=11,
        skipped=1, skipped_tests=["T11"], unknown_modifier_nodes={"up1": ["X"]})
    for key in ("fit_at_reference_threshold", "direction_only_fit",
                "skipped_tests", "unknown_modifier_nodes"):
        assert key in rep["metrics"]
    assert rep["metrics"]["skipped_tests"] == ["T11"]


def test_collect_unknown_modifier_nodes():
    mk = lambda tid, mods, exo=None: vc.Perturbation(
        test_id=tid, gene="A", network_gene="A", perturbation_type="knockout",
        gene_modifiers=mods, exogenous_supply=exo or {},
        expected_direction="increased", phenotype_node="P",
        comparison_baseline="WT", in_network=True)
    perts = [mk("T1", {"A": 0.0, "Z": 0.0}), mk("T2", {"A": 0.0}),
             mk("T3", {"Q": 0.0}), mk("T4", {"A": 0.0}, {"SL": 1.0})]
    results = [_res("T1", "increased", 2.0), _res("T2", "increased", 2.0),
               _res("T4", "increased", 2.0)]          # T3 was skipped
    assert collect_unknown_modifier_nodes(perts, results, {"A", "P"}) == {
        "T1": ["Z"], "T4": ["SL"]}


# ---------------------------------------------------------------- inf -> null

def test_infinite_ratio_serialises_as_null():
    r = _res("inf", "increased", math.inf)
    d = format_detailed_result(r)
    assert d["ratio"] is None and d["log2_fold_change"] is None
    json.dumps(d, allow_nan=False)   # raises if any inf/nan survived
    from schemas.validation import DetailedResult
    DetailedResult.model_validate(d)


def test_schema_default_threshold_matches_constant():
    from schemas.validation import DetailedResult
    assert DetailedResult.model_fields["direction_threshold"].default == DIRECTION_THRESHOLD


# ---------------------------------------------------------------- loading

def test_evidence_doi_from_flat_doi(net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")
    perts = load_perturbations(str(net / "data" / "reconciled_perturbation_dataset.json"))
    by_id = {p.test_id: p for p in perts}
    assert by_id["T001"].evidence_doi == "10.1104/pp.109.135475"
    assert all(p.evidence_doi for p in perts)


def _write_recon(tmp_path, perts):
    path = tmp_path / "reconciled_perturbation_dataset.json"
    path.write_text(json.dumps({"metadata": {"phenotype_node": "P"},
                                "perturbations": perts}))
    return str(path)


def test_legacy_evidence_object_still_read(tmp_path):
    path = _write_recon(tmp_path, [{
        "id": "L1", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0},
        "cb": "WT", "evidence": {"source": {"doi": "10.1/legacy"},
                                  "evidence_sentence": "A mutants branch."}}])
    (p,) = load_perturbations(path)
    assert p.evidence_doi == "10.1/legacy"
    assert p.evidence_sentence == "A mutants branch."


@pytest.mark.parametrize("raw, expected", [
    ("WT", "WT"), ("wt", "WT"), (" Wt ", "WT"), ("wild_type", "WT"),
    ("Wild_Type", "WT"), ("wild-type", "WT"), ("", "WT"), (None, "WT"),
    ("Mutant", "mutant"), (" EPISTASIS ", "epistasis"),
])
def test_normalise_comparison_baseline(raw, expected):
    assert normalise_comparison_baseline(raw) == expected


def test_load_perturbations_normalises_baseline(tmp_path):
    path = _write_recon(tmp_path, [
        {"id": "B1", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"],
         "m": {"A": 0.0}, "cb": "wild_type"},
        {"id": "B2", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"],
         "m": {"A": 0.0, "B": 0.0}, "cb": "Epistasis",
         "baseline_modifiers": {"B": 0.0}},
    ])
    b1, b2 = load_perturbations(path)
    assert b1.comparison_baseline == "WT"
    assert b2.comparison_baseline == "epistasis"
    assert b2.baseline_modifiers == {"B": 0.0}


# ---------------------------------------------------------------- rigor_score

def test_stratified_kappa_none_for_degenerate_stratum():
    from rigor_score import compute_stratified_metrics
    labels = ([("increased", "increased", 1)] * 6          # easy: one expected label
              + [("increased", "increased", 2)] * 3
              + [("decreased", "decreased", 2)] * 3)       # medium: two labels
    s = compute_stratified_metrics(labels)
    assert s["easy"]["accuracy_pct"] == 100.0
    assert s["easy"]["cohens_kappa"] is None
    assert "degenerate" in s["easy"]["kappa_note"]
    assert s["medium"]["cohens_kappa"] == 1.0 and s["medium"]["kappa_note"] is None
    assert s["hard"]["kappa_note"] == "no tests in stratum"


def test_stratified_kappa_none_when_single_predicted_label():
    from rigor_score import compute_stratified_metrics
    labels = ([("increased", "increased", 1)] * 3 + [("decreased", "increased", 1)] * 3)
    s = compute_stratified_metrics(labels)
    assert s["easy"]["cohens_kappa"] is None
    assert "predicted" in s["easy"]["kappa_note"]


def test_kappa_bands_have_no_unreachable_row():
    from rigor_score import KAPPA_BANDS, kappa_band_label
    assert all(label != "poor" for _, label in KAPPA_BANDS)
    assert kappa_band_label(0.0) == "slight"
    assert kappa_band_label(0.1) == "slight"
    assert kappa_band_label(-0.01) == "below-chance"
    assert kappa_band_label(0.85) == "almost perfect"
