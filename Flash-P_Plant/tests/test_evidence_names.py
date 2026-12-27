"""Evidence reader names (2026-10-13): a script checks that the words a reader gives for a name are
in the passage it was shown, and Step 1 gives each node's full name (``fn`` in curated_edges.json),
which reaches the reader as ``full_names``.

Motivation: in the peppermint menthol runs one reader filled IPP with "isopentenyl diphosphate"
for a sentence about "terpenoid precursors" (the edge DXR -> IPP was judged supported) while
another, given the same item, found neither name. The reader was given only node symbols, so
whether it recognised a name depended on its recall.
"""
import json

import pytest

import evidence_compare as ec
import evidence_prepare as ep
import light_io
import merge_step1_parts as msp
import step1_edit as se
from provenance import Config, Store, judge
from provenance.litapi import PaperRecord
from test_evidence_compare import GOOD, _outs, prepared  # noqa: F401  (fixture)
from test_evidence_prepare import ABS, _net
from test_merge_step1_parts import _net as _merge_net, _part
from test_step1_finish_tools import _net as _finish_net

DXR_CONTEXT = ("These experiments demonstrate that essential oil quantity and quality can be "
               "regulated by metabolic engineering. [[Thus, alteration of the committed step of the "
               "mevalonate-independent pathway for supply of terpenoid precursors improves flux "
               "through the pathway that leads to increased monoterpene production.]]")


def _item(context, names, title="", full=None, pheno="Menthol_Content"):
    return {"kind": "edge", "id": "E002", "names": names, "context": context, "title": title,
            "full_names": full or {}, "phenotype": {"name": pheno, "definition": ""}}


def _edge(found):
    return {"kind": "edge", "id": "E002", "found": found, "effect": "activates",
            "orientation": "as_given", "species": "", "own_result": True, "note": ""}


# --- the check --------------------------------------------------------------------------
def test_a_name_supplied_from_memory_is_cleared():
    item = _item(DXR_CONTEXT, ["DXR", "IPP"])
    out = _edge({"DXR": "committed step of the mevalonate-independent pathway",
                 "IPP": "isopentenyl diphosphate"})
    checked, cleared = judge.check_found(item, out, "Menthol_Content")
    assert cleared == ["IPP"]
    assert checked["found"] == {"DXR": "committed step of the mevalonate-independent pathway",
                                "IPP": None}
    assert out["found"]["IPP"] == "isopentenyl diphosphate"          # the reader's record is kept
    assert judge.judge_edge({"s": "DXR", "t": "IPP", "x": 1}, checked)[0] == judge.UNSUPPORTED


@pytest.mark.parametrize("context, value", [
    ("RCAL knockdown and knockout plants did not show yield loss", "RCAL knockout"),  # condensed
    ("titanium dioxide nanoparticles (TiO<sub>2</sub> NPs; 150 mg)", "TiO2 NPs"),     # markup
    ("rescue the high-tillering phenotype of the d3<sup>s2-215</sup> mutant", "d3 s2-215"),
    ("the small and round seed phenotype of srs3", "OsSRS3"),                          # prefix
    ("directly regulate dense and erect panicle1, a gene", "dense and erect panicle 1"),
    ("significant (P < 0.0001), and under SD the gap was (>66 d) larger", "SD"),       # not a tag
    ("the dwarfing alleles were later heading in all environments", "the mutant lines"),
])
def test_words_the_passage_holds_pass(context, value):
    assert judge.words_absent(value, context) == []


def test_the_full_name_in_the_passage_keeps_an_abbreviated_value():
    # The reader wrote the node's symbol; the passage spells it out.
    ctx = "[[pgl showed more reactive oxygen species accumulation than wild type.]]"
    out = _edge({"OsCAO1": "pgl", "ROS": "ROS"})
    assert judge.check_found(_item(ctx, ["OsCAO1", "ROS"]), out, "X")[1] == ["ROS"]
    item = _item(ctx, ["OsCAO1", "ROS"], full={"ROS": "reactive oxygen species"})
    checked, cleared = judge.check_found(item, out, "X")
    assert cleared == [] and checked is out


def test_a_name_from_the_title_passes_and_the_trait_entry_is_never_checked():
    item = _item("[[The transgenic plants accumulated more oil.]]", ["DXR", "Menthol_Content"],
                 title="Altering deoxyxylulose phosphate reductoisomerase in mint")
    out = _edge({"DXR": "deoxyxylulose phosphate reductoisomerase",
                 "Menthol_Content": "menthol share of the oil"})
    assert judge.check_found(item, out, "Menthol_Content")[1] == []


# --- evidence_compare -------------------------------------------------------------------
def test_compare_flags_and_unsupports_a_name_not_in_the_passage(prepared):  # noqa: F811
    net, cache = prepared
    out = json.loads(json.dumps(GOOD))
    out[0]["found"]["TB1"] = "teosinte branched 1"     # the passage says SbTB1: TB1 is named
    out[1]["found"]["GR24"] = "rac-GR24 analogue"      # the passage never mentions GR24
    _outs(net, out)
    _, ev = ec.compare_network(str(net), cache=cache)
    edge = {r["eid"]: r for r in ev["edges"]}["E001"]
    assert edge["judgement"] == judge.SUPPORTED and not edge["flags"]
    row = {r["id"]: r for r in ev["perturbations"]}["T001"]
    assert row["judgement"] == judge.UNSUPPORTED
    assert row["judgement_reason"] == "not named in the text: GR24"
    assert f"{judge.FOUND_NOT_IN_TEXT}:GR24" in row["flags"]
    assert row["reader"]["found"]["GR24"] == "rac-GR24 analogue"


# --- full names: Step 1 file, merge, edit, prepare ---------------------------------------
def test_full_names_round_trip_and_an_empty_map_is_not_written(tmp_path):
    meta = {"phenotype": "p", "species": "s", "phenotype_node": "P", "phenotype_up": "up"}
    body = {"metadata": meta, "nodes": {"DXR": "G", "P": "P"},
            "edges": [{"eid": "E001", "s": "DXR", "t": "P", "x": 1, "d": "10.1111/a"}]}
    path = tmp_path / "curated_edges.json"
    light_io.dump_slim(str(path), {**body, "fn": {"DXR": "1-deoxy-D-xylulose 5-phosphate reductoisomerase"}},
                       "curated_edges")
    assert json.loads(path.read_text())["fn"] == {"DXR": "1-deoxy-D-xylulose 5-phosphate reductoisomerase"}
    light_io.dump_slim(str(path), body, "curated_edges")
    assert "fn" not in json.loads(path.read_text())


def test_merge_adds_a_parts_full_names_without_overwriting(tmp_path):
    net = _merge_net(tmp_path)
    cur_path = net / "data" / "curated_edges.json"
    cur = json.loads(cur_path.read_text())
    cur["fn"] = {"MOC1": "MONOCULM 1"}
    cur_path.write_text(json.dumps(cur))
    _part(net, "upstream_1", {"nodes": {"TB1": "GENE"}, "fn": {"TB1": "TEOSINTE BRANCHED 1", "MOC1": "other"},
                              "edges": [{"ref": "e1", "s": "TB1", "t": "MOC1", "x": -1, "d": "10.1111/c", "qt": "q"}]})
    assert msp.main([str(net)]) == 0
    assert json.loads(cur_path.read_text())["fn"] == {"MOC1": "MONOCULM 1", "TB1": "TEOSINTE BRANCHED 1"}


def test_removing_a_node_removes_its_full_name(tmp_path):
    net = _finish_net(tmp_path)
    cur_path = net / "data" / "curated_edges.json"
    cur = json.loads(cur_path.read_text())
    cur["fn"] = {"TB1": "TEOSINTE BRANCHED 1", "MOC1": "MONOCULM 1"}
    cur_path.write_text(json.dumps(cur))
    edits = net / "edits.json"
    edits.write_text(json.dumps({"remove_edges": ["E006"], "remove_nodes": ["TB1"],
                                 "remove_tests": ["T003"]}))
    assert se.main([str(net), str(edits)]) == 0
    assert json.loads(cur_path.read_text())["fn"] == {"MOC1": "MONOCULM 1"}


def test_full_names_for_matches_test_labels_by_their_gene():
    full = {"D14": "DWARF 14", "ccd8": "CAROTENOID CLEAVAGE DIOXYGENASE 8"}
    got = ep.full_names_for(["D14 ko", "CCD8 (D10) oe", "GR24", "Tiller_Number"], full)
    assert got == {"D14 ko": "DWARF 14", "CCD8 (D10) oe": "CAROTENOID CLEAVAGE DIOXYGENASE 8"}


def test_prepared_items_carry_the_full_names(tmp_path):
    cache = str(tmp_path / "c.db")
    with Store(cache) as st:
        rec = PaperRecord.empty("10.1000/a")
        rec.update({"title": "Tillering in rice", "year": 2009, "abstract": ABS})
        st.put(rec)
    net = _net(tmp_path)
    path = net / "data" / "curated_edges.json"
    cur = light_io.read_raw(str(path), "curated_edges")
    cur["fn"] = {"PHYB": "PHYTOCHROME B", "TB1": "TEOSINTE BRANCHED 1"}
    light_io.dump_slim(str(path), cur, "curated_edges")
    ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache)
    batch = json.loads((net / "data" / "evidence_batches" / "batch_01.json").read_text())
    items = {(i["kind"], i["id"]): i for i in batch["items"]}
    assert items[("edge", "E001")]["full_names"] == {"PHYB": "PHYTOCHROME B", "TB1": "TEOSINTE BRANCHED 1"}
    assert items[("test", "T001")]["full_names"] == {}


# --- instructions -----------------------------------------------------------------------
def _read(rel):
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / rel).read_text(encoding="utf-8")


def test_step1_and_the_judge_write_full_names_and_the_reader_is_told_of_them():
    step1 = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert '`fn` in `curated_edges.json`: each node\'s full name' in step1
    assert '"fn": {"OsWOX13": "WUSCHEL-RELATED HOMEOBOX 13"}' in step1
    assert "never guess one" in step1
    assert "and to `fn` with its full name" in _read("Agent/LITERATURE_REVIEW_JUDGE_AGENT.md")
    reader = _read("Agent/EVIDENCE_READER_AGENT.md")
    assert "`full_names` (the full name of some of the `names`" in reader
    assert "a script checks that they are in the context or the" in reader
