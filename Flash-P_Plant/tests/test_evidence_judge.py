"""Evidence reader comparison rules (spec 2026-10-09 §6). Pure functions, no I/O."""
import pytest

from provenance import judge as J


def _test_out(**kw):
    out = {"found": {"D14 ko": "d14 mutant", "Tiller_Number": "tiller number"},
           "perturbation": "loss", "trait": "tiller number", "trait_match": "same",
           "comparisons": [{"compared_with": "wild type", "direction": "up"}],
           "species": "Oryza sativa", "own_result": True, "note": ""}
    out.update(kw)
    return out


REC = {"g": "D14 ko", "pt": "knockout", "ed": "up", "inv": False, "sp": "Oryza sativa"}
PH = "Tiller_Number"


def test_names_split_at_plus_and_keep_suffixes():
    assert J.test_names("D14 ko + GR24") == ["D14 ko", "GR24"]
    assert J.test_names("PHYB lof") == ["PHYB lof"]


@pytest.mark.parametrize("pt,label,want", [
    ("knockout", "D14 ko", "loss"), ("ko", "D14 ko", "loss"), ("double_knockout", "A dko", "loss"),
    ("overexpression", "IPA1 oe", "gain"), ("gof", "x", "gain"),
    ("treatment", "GR24", "treatment"), ("rescue", "htd1 ko", "combination"),
    ("knockout", "D14 ko + GR24", "combination"), ("weird", "x", "unknown")])
def test_claim_class(pt, label, want):
    assert J.claim_class(pt, label) == want


def test_all_agree_is_supported():
    assert J.judge_test(REC, PH, _test_out())[0] == J.SUPPORTED


def test_missing_name_is_unsupported():
    out = _test_out(found={"D14 ko": None, "Tiller_Number": "tillers"})
    j, why, _ = J.judge_test(REC, PH, out)
    assert j == J.UNSUPPORTED and "D14 ko" in why


def test_loss_versus_gain_is_unsupported():
    assert J.judge_test(REC, PH, _test_out(perturbation="gain"))[0] == J.UNSUPPORTED


def test_class_check_skipped_for_combination_and_unknown():
    rec = dict(REC, g="D14 ko + GR24", pt="rescue")
    out = _test_out(found={"D14 ko": "d14", "GR24": "GR24", "Tiller_Number": "tillers"},
                    perturbation="combination")
    assert J.judge_test(rec, PH, out)[0] == J.SUPPORTED


def test_different_trait_is_unsupported():
    assert J.judge_test(REC, PH, _test_out(trait_match="different"))[0] == J.UNSUPPORTED


def test_no_comparison_is_unsupported():
    assert J.judge_test(REC, PH, _test_out(comparisons=[]))[0] == J.UNSUPPORTED


def test_opposite_direction_is_contradicted():
    out = _test_out(comparisons=[{"compared_with": "wild type", "direction": "down"}])
    assert J.judge_test(REC, PH, out)[0] == J.CONTRADICTED


def test_rescue_with_two_comparisons_matches_either():
    rec = dict(REC, g="htd1 ko + GR24", pt="rescue", ed="dn")
    out = _test_out(found={"htd1 ko": "htd1", "GR24": "GR24", "Tiller_Number": "tillers"},
                    perturbation="combination",
                    comparisons=[{"compared_with": "wild type", "direction": "up"},
                                 {"compared_with": "untreated htd1", "direction": "down"}])
    assert J.judge_test(rec, PH, out)[0] == J.SUPPORTED


def test_inverse_trait_flips_the_reader_direction():
    out = _test_out(trait="bud dormancy", trait_match="inverse",
                    comparisons=[{"compared_with": "wild type", "direction": "down"}])
    assert J.judge_test(REC, PH, out)[0] == J.SUPPORTED


def test_inv_with_same_trait_is_flagged_not_rejudged():
    rec = dict(REC, inv=True)
    j, _, flags = J.judge_test(rec, PH, _test_out())
    assert j == J.SUPPORTED and "inverse_disagreement" in flags


def test_unchanged_claim():
    rec = dict(REC, ed="nc")
    out = _test_out(comparisons=[{"compared_with": "wild type", "direction": "unchanged"}])
    assert J.judge_test(rec, PH, out)[0] == J.SUPPORTED
    out2 = _test_out(comparisons=[{"compared_with": "wild type", "direction": "up"}])
    assert J.judge_test(rec, PH, out2)[0] == J.CONTRADICTED


@pytest.mark.parametrize("kw,reason", [
    ({"trait_match": "related", "trait": "tiller bud length"}, "related"),
    ({"own_result": False}, "cited"),
    ({"perturbation": "natural_variant"}, "natural variant")])
def test_partial_cases(kw, reason):
    j, why, _ = J.judge_test(REC, PH, _test_out(**kw))
    assert j == J.PARTIAL and reason in why


EDGE = {"s": "PHYB", "t": "TB1", "x": -1}


def _edge_out(**kw):
    out = {"found": {"PHYB": "phyB", "TB1": "SbTB1"}, "effect": "represses",
           "orientation": "as_given", "species": "Sorghum bicolor", "own_result": True, "note": ""}
    out.update(kw)
    return out


def test_edge_supported():
    assert J.judge_edge(EDGE, _edge_out())[0] == J.SUPPORTED


@pytest.mark.parametrize("kw", [
    {"found": {"PHYB": "phyB", "TB1": None}}, {"effect": "none"}, {"orientation": "reversed"}])
def test_edge_unsupported(kw):
    assert J.judge_edge(EDGE, _edge_out(**kw))[0] == J.UNSUPPORTED


def test_edge_opposite_sign_is_contradicted():
    assert J.judge_edge(EDGE, _edge_out(effect="activates"))[0] == J.CONTRADICTED


@pytest.mark.parametrize("kw", [{"effect": "binds"}, {"effect": "associated"}, {"own_result": False}])
def test_edge_partial(kw):
    assert J.judge_edge(EDGE, _edge_out(**kw))[0] == J.PARTIAL


def test_edge_unclear_orientation_does_not_block():
    assert J.judge_edge(EDGE, _edge_out(orientation="unclear"))[0] == J.SUPPORTED


TEST_ITEM = {"kind": "test", "id": "T1", "names": ["D14 ko", "Tiller_Number"]}
EDGE_ITEM = {"kind": "edge", "id": "E1", "names": ["PHYB", "TB1"]}


def test_validate_accepts_good_outputs():
    assert J.validate(TEST_ITEM, dict(_test_out(), kind="test", id="T1")) == []
    assert J.validate(EDGE_ITEM, dict(_edge_out(), kind="edge", id="E1")) == []


def test_validate_rejects_missing_output_and_bad_enums():
    assert J.validate(TEST_ITEM, None) == ["no output"]
    assert J.validate(TEST_ITEM, dict(_test_out(trait_match="maybe"))) != []
    assert J.validate(EDGE_ITEM, dict(_edge_out(effect="promotes"))) != []


def test_validate_rejects_found_keys_that_differ_from_names():
    out = _test_out(found={"D14": "d14", "Tiller_Number": "tillers"})
    probs = J.validate(TEST_ITEM, out)
    assert any("D14 ko" in p for p in probs)


def test_validate_rejects_more_than_three_comparisons():
    c = {"compared_with": "wt", "direction": "up"}
    assert J.validate(TEST_ITEM, _test_out(comparisons=[c, c, c, c])) != []


@pytest.mark.parametrize("cur,read,want", [
    ("Oryza sativa", "Oryza sativa L.", []), ("Oryza sativa", "Sorghum bicolor", ["species_mismatch"]),
    ("", "Sorghum bicolor", []), ("Oryza sativa", "", [])])
def test_species_flag(cur, read, want):
    assert J.species_flag(cur, read) == want


def test_loss_versus_gain_returns_the_opposite_class_flag():
    j, _, flags = J.judge_test(REC, PH, _test_out(perturbation="gain"))
    assert j == J.UNSUPPORTED and flags == ["opposite_class_cue"]


def test_no_engineered_perturbation_against_a_loss_claim_is_partial():
    j, why, _ = J.judge_test(REC, PH, _test_out(perturbation="none"))
    assert j == J.PARTIAL and "no engineered perturbation" in why


def test_strict_reader_checks_exact_comparison():
    out = _test_out(identity_match="exact", evidence_basis="experimental",
                    comparisons=[{"compared_with": "wild type", "direction": "up", "match": "matched"}])
    assert J.judge_test(REC, PH, out)[0] == J.SUPPORTED
    out["comparisons"][0]["match"] = "different"
    assert J.judge_test(REC, PH, out)[0] == J.UNSUPPORTED
    out["comparisons"][0]["match"] = "matched"
    assert J.judge_test(REC, PH, {**out, "trait_match": "related"})[0] == J.UNSUPPORTED
    assert J.judge_test(REC, PH, {**out, "species": "Oryza glaberrima"})[0] == J.UNSUPPORTED
    assert J.judge_test(REC, PH, {**out, "identity_match": "ambiguous"})[0] == J.UNSUPPORTED


def test_strict_reader_requires_signed_mechanism():
    out = _edge_out(identity_match="exact", evidence_basis="experimental")
    assert J.judge_edge(EDGE, out)[0] == J.SUPPORTED
    assert J.judge_edge(EDGE, {**out, "effect": "binds"})[0] == J.UNSUPPORTED
    assert J.judge_edge(EDGE, {**out, "orientation": "unclear"})[0] == J.UNSUPPORTED
    assert J.judge_edge(EDGE, {**out, "evidence_basis": "hypothesis"})[0] == J.UNSUPPORTED
