"""environment_zero: an ENVIRONMENT node encoded at 0 (PIPELINE_REFERENCE -> Inhibitors and agonists).

The validators simulate 0 as 0.01, a hundredfold drop, so a condition's absence written as 0 inflates every size the
model reports for that condition (wild type's response, the Studio, interaction size); the encoding checklist flags
it in m and in bm, and Step 3 re-encodes it (0.5, or 0.25 beside a partial reduction at 0.5)."""
import encoding_checklist as ec

ENV = {"Light", "Cold_Acclimation"}


def _t(tid, **kw):
    base = {"id": tid, "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0},
            "exo": {}, "cb": "WT", "rt": "em", "d": "10.1000/p1"}
    base.update(kw)
    return base


def _run(tests, environment=ENV):
    found = ec.apply_checklist(tests, None, None, environment=environment)
    return found, {t["id"]: t.get("fl", []) for t in tests}


def test_environment_node_at_zero_in_m_or_bm_is_flagged():
    tests = [_t("T001", g="Darkness", m={"Light": 0.0}, ng=[]),
             _t("T002", g="PHYB + Darkness", m={"A": 0.0, "Light": 0.0}, cb="condition"),
             _t("T003", g="hos1 + Non_Acclimated vs hos1", m={"A": 0.0, "Cold_Acclimation": 0.0},
                cb="epistasis", bm={"A": 0.0, "Cold_Acclimation": 0.0})]
    found, fl = _run(tests)
    assert found["environment_zero"] == ["T001", "T002", "T003"]
    assert all("environment_zero" in fl[t] for t in fl)


def test_gene_knockouts_and_nonzero_environment_levels_are_not_flagged():
    tests = [_t("T001"),                                                    # a gene at 0
             _t("T002", g="Low_Light", m={"Light": 0.5}, ng=[]),
             _t("T003", g="Darkness", m={"Light": 0.25}, ng=[]),
             _t("T004", g="High_Light", m={"Light": 2.0}, ng=[])]
    found, fl = _run(tests)
    assert found["environment_zero"] == []
    assert not any("environment_zero" in f for f in fl.values())


def test_without_environment_nodes_nothing_is_flagged():
    found, _ = _run([_t("T001", m={"Light": 0.0})], environment=set())
    assert found["environment_zero"] == []


def test_environment_zero_is_recomputed_and_cleared_after_reencoding():
    t = _t("T001", g="Darkness", m={"Light": 0.0}, ng=[], fl=["polarity_suspect"])
    _run([t])
    assert t["fl"] == ["polarity_suspect", "environment_zero"]
    t["m"] = {"Light": 0.5}
    _run([t])
    assert t["fl"] == ["polarity_suspect"]                                  # agent flag kept


def test_environment_zero_is_a_script_info_flag_counted_by_the_structure_check():
    import check_network_structure as cns
    import export_supplementary as ex
    assert "environment_zero" in ec.FLAG_TYPES and "environment_zero" in ec.SCRIPT_FLAGS
    assert "environment_zero" in cns.ENCODING_FLAG_TYPES
    # the level changes sizes, not the predicted direction: it does not drop the test from fit_excluding_flagged
    assert not ex._is_warning_flag("environment_zero")
