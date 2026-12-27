"""reference_line: a multi-gene test encoded against wild type (or a condition) when the paper compared it with a
mutant or line. Rows and reader comparisons are copied from the development runs (encoding audit, 2026-11-02)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import encoding_checklist as ec

PEA = "Bud_Outgrowth_In_Pea"
RECON = Path("data") / "reconciled_perturbation_dataset.json"
ENV = {"Photoperiod", "Light", "Phosphate"}


def _row(tid, m, cb, pt, g="", fl=None):
    t = {"id": tid, "g": g or " + ".join(m), "pt": pt, "ed": "up", "ng": sorted(m), "m": dict(m), "exo": {},
         "cb": cb, "rt": "em", "d": "10.1000/p1"}
    if fl is not None:
        t["fl"] = list(fl)
    return t


def _evidence(tid, comparisons=None, quote=""):
    row = {"id": tid, "quote": quote}
    if comparisons is not None:
        row["reader"] = {"kind": "test", "id": tid,
                         "comparisons": [{"compared_with": c, "direction": d} for c, d in comparisons]}
    return {"perturbations": [row]}


def _flags(test, evidence=None, raw=None):
    ec.apply_checklist([test], evidence, raw, environment=ENV)
    return test.get("fl", [])


FIRES = [
    ("T426", {"DET1": 0.0, "FT": 0.0}, "WT", "epistasis", [("det1-1", "up")]),
    ("T070", {"FT": 2.0, "FRI": 2.0}, "WT", "combined", [("winter-annual background", "down")]),
    ("T497", {"Photoperiod": 0.5, "FLC": 0.0, "SIZ1": 0.0}, "condition", "epistasis",
     [("siz1-2 plants", "unchanged")]),
    ("T117", {"VIL2": 0.0, "TB1": 0.0}, "WT", "double_mutant", [("ostb1", "unchanged")]),
    ("T198", {"BHLH7": 0.0, "PDH_E1B1": 0.0}, "WT", "double_knockout", [("bhlh7-2", "down"), ("Col-0", "up")]),
    ("T020", {"BHLH47": 2.0, "SNRK2.9": 0.0}, "WT", "combined", [("zmsnrk2.9 mutant", "unchanged")]),
]

QUIET = [
    ("T429", {"PRR9": 0.0, "ORE1": 0.0}, "WT", "double_mutant", [("wild-type leaves", "up")]),
    ("C01", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("control (implied)", "down")]),
    ("C02", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("Nipponbare", "down")]),
    ("C03", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("Col-0 plants", "down")]),
    ("C04", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("B73", "down")]),
    ("C05", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("Ler", "down")]),
    ("C09", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant", [("wild‐type plants", "down")]),
    ("C06", {"DET1": 0.0, "FT": 0.0}, "epistasis", "epistasis", [("det1-1", "up")]),
    ("C07", {"DET1": 0.0}, "WT", "ko", [("det1-1", "up")]),
    ("C08", {"DET1": 0.0, "Photoperiod": 0.5}, "WT", "combined", [("det1-1", "up")]),
]


@pytest.mark.parametrize("tid,m,cb,pt,comparisons", FIRES, ids=[r[0] for r in FIRES])
def test_fires_when_the_reader_names_a_mutant_or_line(tid, m, cb, pt, comparisons):
    assert "reference_line" in _flags(_row(tid, m, cb, pt), _evidence(tid, comparisons))


@pytest.mark.parametrize("tid,m,cb,pt,comparisons", QUIET, ids=[r[0] for r in QUIET])
def test_quiet_for_wild_type_control_cultivar_epistasis_single_and_gene_with_condition(tid, m, cb, pt, comparisons):
    assert "reference_line" not in _flags(_row(tid, m, cb, pt), _evidence(tid, comparisons))


def test_pt_epistasis_fires_without_a_reader():
    assert "reference_line" in _flags(_row("E1", {"AA1": 0.0, "BB2": 0.0}, "WT", "epistasis"), _evidence("E1"))
    assert "reference_line" in _flags(_row("E2", {"AA1": 0.0, "BB2": 0.0}, "WT", "ep"), None)


def test_word_cue_fires_without_a_reader():
    ev = _evidence("W1", None, "ft-1 almost abolished the early flowering of det1-1 in long days")
    assert "reference_line" in _flags(_row("W1", {"DET1": 0.0, "FT": 0.0}, "WT", "double_mutant"), ev)


def test_word_cue_reads_allele_and_species_prefix_forms():
    ev = _evidence("W2", None, "the double mutant headed later than oswrky72 single mutants")
    assert "reference_line" in _flags(_row("W2", {"OsMAPK6": 2.0, "OsWRKY72": 0.0}, "WT", "combined"), ev)
    ev = _evidence("W3", None, "flowering of flc-3 siz1-2 was similar to that of siz1-2")
    assert "reference_line" in _flags(_row("W3", {"FLC": 0.0, "SIZ1": 0.0}, "WT", "double_mutant"), ev)


def test_no_reader_and_no_cue_is_quiet_and_does_not_crash():
    plain = "the double mutant flowered later"
    for ev in (None, _evidence("N1"), _evidence("N1", [], plain), {"perturbations": [{"id": "N1", "reader": None}]}):
        assert "reference_line" not in _flags(_row("N1", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant"), ev)


def test_reference_checked_suppresses_the_flag_and_is_kept():
    t = _row("K1", {"DET1": 0.0, "FT": 0.0}, "WT", "epistasis", fl=["reference_checked"])
    ev = _evidence("K1", [("det1-1", "up")])
    ec.apply_checklist([t], ev, None, environment=ENV)
    ec.apply_checklist([t], ev, None, environment=ENV)
    assert t["fl"] == ["reference_checked"]


def test_registered_as_script_flag_structure_type_and_warning():
    import check_network_structure as cns
    import export_supplementary as ex
    assert "reference_line" in ec.SCRIPT_FLAGS and "reference_line" in ec.FLAG_TYPES
    assert "reference_line" in cns.ENCODING_FLAG_TYPES
    assert ex._is_warning_flag("reference_line")
    assert not ex._is_warning_flag("reference_checked")      # a resolved test, not a warning
    assert "reference_checked" not in ec.SCRIPT_FLAGS


def test_cli_prints_the_readers_comparison(shared_dir, net_copy):
    net = net_copy(PEA)
    rec = json.loads((net / RECON).read_text())
    genes = [n["id"] for n in json.loads((net / "network" / "network.json").read_text())["nodes"]
             if n.get("ty") in ("G", "GENE")][:2]
    t = rec["perturbations"][0]
    t.update(m={genes[0]: 0.0, genes[1]: 0.0}, ng=sorted(genes), cb="WT", pt="double_mutant")
    (net / RECON).write_text(json.dumps(rec))
    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text())
    row = next(r for r in ev["perturbations"] if r["id"] == t["id"])
    row["reader"] = {"comparisons": [{"compared_with": f"{genes[0].lower()}-1", "direction": "up"}]}
    ev_path.write_text(json.dumps(ev))
    proc = subprocess.run([sys.executable, str(shared_dir / "encoding_checklist.py"), str(net)],
                          cwd=net.parent, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert "  reference_line: 1" in proc.stdout
    assert f"{genes[0].lower()}-1 → up" in proc.stdout


def test_a_reader_that_says_wild_type_decides_over_label_and_words():
    ev = _evidence("R1", [("wild type", "up")],
                   "Disease resistance is enhanced in the wrky38 and wrky62 single mutants and more in the double")
    assert "reference_line" not in _flags(_row("R1", {"WRKY38": 0.0, "WRKY62": 0.0}, "WT", "double_mutant"), ev)


ROOT = Path(__file__).resolve().parents[1]


def test_instructions_name_the_flag():
    for f in ("Agent/PERTURBATION_AGENT.md", "Agent/shared/PIPELINE_REFERENCE.md", "Agent/REFINEMENT_AGENT.md",
              "Agent/LITERATURE_REVIEW_AGENT.md", "CHANGELOG_trim3.md"):
        assert "reference_line" in (ROOT / f).read_text(), f
    assert "reference_checked" in (ROOT / "Agent/PERTURBATION_AGENT.md").read_text()
    lit = (ROOT / "Agent/LITERATURE_REVIEW_AGENT.md").read_text()
    direction = lit[lit.index("### Direction of a test"):][:1500]
    assert "another mutant or a background line" in direction


LINE_WITH_BACKGROUND = [
    ("det1-1 (Col-0)", {"DET1": 0.0, "FT": 0.0}),
    ("FRI-Col plants", {"FT": 2.0, "FRI": 2.0}),
    ("ft-1 (Ler)", {"DET1": 0.0, "FT": 0.0}),
    ("osvil2 in Nipponbare background", {"VIL2": 0.0, "TB1": 0.0}),
    ("untreated det1-1", {"DET1": 0.0, "FT": 0.0}),
    ("det1-1 mutant (control)", {"DET1": 0.0, "FT": 0.0}),
    ("OE-FLC::WT", {"FLC": 2.0, "ABI4": 0.0}),
    ("single mutants or wild\u2010type plants", {"AA1": 0.0, "BB2": 0.0}),
    ("wild type or aitr256 parent (implied)", {"AA1": 0.0, "BB2": 0.0}),
]


@pytest.mark.parametrize("ref,m", LINE_WITH_BACKGROUND, ids=[r[0] for r in LINE_WITH_BACKGROUND])
def test_a_line_named_with_its_background_or_beside_wild_type_is_a_line(ref, m):
    ev = _evidence("L1", [(ref, "up")])
    assert "reference_line" in _flags(_row("L1", m, "WT", "double_mutant"), ev)


@pytest.mark.parametrize("ref", ["wild type (implied)", "the wild type", "control plants", "Col-0 plants",
                                 "WT seedlings", "plants grown under control conditions", "Nipponbare background",
                                 "WT under warm conditions", "wild type fruits", "Col\u20110 controls",
                                 "empty vectors as control", "wild type treated with ABA (implied)",
                                 "wild-type (cv. Wuyunjing 7, WT)", "RNAi\u2010Empty Vector (EV) + OE\u2010EV"])
def test_wild_type_with_condition_tissue_or_control_words_is_wild_type(ref):
    ev = _evidence("L2", [(ref, "up")])
    assert "reference_line" not in _flags(_row("L2", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant"), ev)


def test_epistasis_label_flags_even_when_the_reader_says_wild_type():
    # after the Step 1 change pt: epistasis means ed is against another mutant or line, so cb: WT contradicts it
    ev = _evidence("R2", [("wild-type leaves", "up")])
    assert "reference_line" in _flags(_row("R2", {"PRR9": 0.0, "ORE1": 0.0}, "WT", "epistasis"), ev)


def test_step3_keeps_wild_type_only_when_it_is_the_only_comparison_and_picks_one_of_several_lines():
    text = (ROOT / "Agent/PERTURBATION_AGENT.md").read_text()
    assert "only comparison the sentence makes" in text
    assert "several" in text and "resembles" in text
    assert "`pt: epistasis`" in text and "`cb: epistasis`" in text


CULTIVARS = ["TP309", "LJ11 plants", "Dongjin", "Kasalath", "9311", "Ws-2", "Wassilewskija", "C24", "M82",
             "W22", "Mo17", "Kronos", "Cadenza", "null segregants", "azygous controls", "negative transgenic plants"]


@pytest.mark.parametrize("ref", CULTIVARS)
def test_common_wild_type_cultivars_and_null_segregants_are_wild_type(ref):
    ev = _evidence("V1", [(ref, "up")])
    assert "reference_line" not in _flags(_row("V1", {"AA1": 0.0, "BB2": 0.0}, "WT", "double_mutant"), ev)


def test_a_cultivar_named_with_the_tests_own_gene_is_still_a_line():
    ev = _evidence("V2", [("9311‐IPA1", "unchanged")])
    assert "reference_line" in _flags(_row("V2", {"IPA1": 2.0, "GRF4": 2.0}, "WT", "combined"), ev)


def test_only_the_kept_test_of_a_duplicate_pair_is_flagged():
    a = _row("T008", {"DET1": 0.0, "FT": 0.0}, "WT", "double_mutant")
    b = dict(_row("T560", {"DET1": 0.0, "FT": 0.0}, "WT", "double_mutant"))
    ev = {"perturbations": [
        {"id": i, "reader": {"comparisons": [{"compared_with": "det1-1", "direction": "up"}]}} for i in ("T008", "T560")]}
    found = ec.apply_checklist([a, b], ev, None, environment=ENV)
    assert found["reference_line"] == ["T008"]
    assert "duplicate_of:T008" in b["fl"] and "reference_line" not in b["fl"]


def test_step3_gives_duplicates_the_same_resolution():
    text = (ROOT / "Agent/PERTURBATION_AGENT.md").read_text()
    para = text[text.index("`reference_line`, a multi-gene test"):][:2500]
    assert "duplicate_of:" in para


def test_word_cue_does_not_run_across_the_sentence_and_the_label():
    # "... than wild type." followed by the label's gene names used to read as "than PIF4"
    ev = _evidence("J1", None, "the double mutant flowered later than wild type.")
    assert "reference_line" not in _flags(_row("J1", {"PIF4": 0.0, "PIF5": 0.0}, "WT", "double_mutant",
                                                g="PIF4 PIF5 dko"), ev)


def test_label_filler_words_are_not_gene_names():
    ev = _evidence("J2", None, "pif4 pif5 flowered later than Col-0 in long days")
    assert "reference_line" not in _flags(_row("J2", {"PIF4": 0.0, "PIF5": 0.0}, "WT", "double_mutant",
                                                g="pif4 pif5 in Col-0"), ev)
    assert "col" not in ec.gene_forms(_row("J3", {"PIF4": 0.0, "PIF5": 0.0}, "WT", "x", g="pif4 pif5 in Col-0"), {})


def test_species_prefix_is_stripped_only_when_three_characters_remain():
    assert "z1" not in ec._name_forms("siz1") and "c1" not in ec._name_forms("tac1")
    assert "tb1" in ec._name_forms("ostb1") and "wrky72" in ec._name_forms("oswrky72")


def _pea_with_multi_gene_test(net, node_key="ty", comparisons=None):
    """Pea fixture copy: T001 becomes a gene + condition test (or two genes) with a reader comparison."""
    nw_path = net / "network" / "network.json"
    nw = json.loads(nw_path.read_text())
    genes = [n["id"] for n in nw["nodes"] if n.get("ty") in ("G", "GENE")]
    nw["nodes"].append({"id": "Cold_Test", "ty": "E"})
    if node_key != "ty":
        for n in nw["nodes"]:
            n[node_key] = {"G": "GENE", "E": "ENVIRONMENT"}.get(n.get("ty"), n.get("ty"))
            n.pop("ty", None)
    nw_path.write_text(json.dumps(nw))
    rec = json.loads((net / RECON).read_text())
    t = rec["perturbations"][0]
    (net / RECON).write_text(json.dumps(rec))
    ev_path = net / "data" / "evidence.json"
    ev = json.loads(ev_path.read_text())
    row = next(r for r in ev["perturbations"] if r["id"] == t["id"])
    row["reader"] = {"comparisons": comparisons or [{"compared_with": f"{genes[0].lower()}-1", "direction": "up"}]}
    ev_path.write_text(json.dumps(ev))
    return rec, t, genes


def _run_cli(shared_dir, net):
    return subprocess.run([sys.executable, str(shared_dir / "encoding_checklist.py"), str(net)],
                          cwd=net.parent, capture_output=True, text=True)


def test_cli_reads_environment_nodes_written_with_the_long_type_key(shared_dir, net_copy):
    net = net_copy(PEA)
    rec, t, genes = _pea_with_multi_gene_test(net, node_key="type")
    t.update(m={genes[0]: 0.0, "Cold_Test": 0.5}, ng=[genes[0]], cb="WT", pt="combined")
    (net / RECON).write_text(json.dumps(rec))
    proc = _run_cli(shared_dir, net)
    assert proc.returncode == 0, proc.stderr
    assert "  reference_line: 0" in proc.stdout          # one gene and a condition is not a multi-gene test


def test_cli_prints_an_empty_comparison_as_blank_not_none(shared_dir, net_copy):
    net = net_copy(PEA)
    rec, t, genes = _pea_with_multi_gene_test(
        net, comparisons=[{"compared_with": None, "direction": "up"}, {"compared_with": "line-1", "direction": "up"}])
    t.update(m={genes[0]: 0.0, genes[1]: 0.0}, ng=sorted(genes[:2]), cb="WT", pt="double_mutant")
    (net / RECON).write_text(json.dumps(rec))
    proc = _run_cli(shared_dir, net)
    assert "  reference_line: 1" in proc.stdout and "None" not in proc.stdout


def test_structure_check_counts_reference_checked_and_docstring_names_it():
    import check_network_structure as cns
    assert "reference_checked" in cns.ENCODING_FLAG_TYPES
    doc = ec.__doc__
    assert "reference_checked" in doc[doc.index("Every other flag"):][:200]
