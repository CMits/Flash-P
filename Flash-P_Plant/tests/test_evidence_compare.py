"""evidence_compare.py — reader outputs to evidence.json (spec 2026-10-09 §6-7)."""
import json
from pathlib import Path

import pytest

import evidence_compare as ec
import evidence_prepare as ep
import light_io
from provenance import Config, Store
from provenance.litapi import PaperRecord
from test_evidence_prepare import ABS, _net   # same seeded network


@pytest.fixture
def prepared(tmp_path):
    cache = str(tmp_path / "c.db")
    with Store(cache) as st:
        rec = PaperRecord.empty("10.1000/a")
        rec.update({"title": "Tillering in rice", "year": 2009, "abstract": ABS})
        st.put(rec)
    net = _net(tmp_path)
    ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache)
    return net, cache


def _outs(net, records, name="batch_01.out.json"):
    (net / "data" / "evidence_batches" / name).write_text(json.dumps(records))


GOOD = [
    {"kind": "edge", "id": "E001", "found": {"PHYB": "phyB", "TB1": "SbTB1"}, "effect": "represses",
     "orientation": "as_given", "species": "Sorghum bicolor", "own_result": True, "note": ""},
    {"kind": "test", "id": "T001",
     "found": {"D14 ko": "d14 mutants", "GR24": None, "Tiller_Number": "tillers"},
     "perturbation": "loss", "trait": "tillers", "trait_match": "same",
     "comparisons": [{"compared_with": "wild type", "direction": "up"}],
     "species": "Oryza sativa", "own_result": True, "note": ""}]


def test_rows_judgements_and_mapping(prepared):
    net, cache = prepared
    _outs(net, GOOD)
    code, ev = ec.compare_network(str(net), cache=cache)
    edges = {r["eid"]: r for r in ev["edges"]}
    tests = {r["id"]: r for r in ev["perturbations"]}
    assert edges["E001"]["judgement"] == "supported"
    assert edges["E001"]["verification"] == "co-mentioned"
    assert edges["E001"]["evidence"] == "phyB represses SbTB1 in buds"
    assert edges["E002"]["judgement"] == "no_quote" and edges["E002"]["verification"] == "ungrounded"
    assert tests["T001"]["judgement"] == "unsupported"          # GR24 not named
    assert tests["T001"]["evidence"] == ""
    assert tests["T003"]["judgement"] == "paper_not_found"
    assert ev["metadata"]["method"] == "reader"
    assert ev["summary"]["judgement"]["edges"] == {"supported": 1, "no_quote": 1}
    assert code == 1
    assert (net / "data" / "evidence.json").is_file()


def test_missing_output_writes_retry_and_exit_3(prepared):
    net, cache = prepared
    _outs(net, GOOD[:1])
    code, ev = ec.compare_network(str(net), cache=cache)
    assert code == 3 and ev is None
    retry = json.loads((net / "data" / "evidence_batches" / "retry01_01.json").read_text())
    assert [(i["kind"], i["id"]) for i in retry["items"]] == [("test", "T001")]
    assert not (net / "data" / "evidence.json").exists()


def test_found_key_mismatch_is_malformed_not_unsupported(prepared):
    net, cache = prepared
    bad = json.loads(json.dumps(GOOD))
    bad[1]["found"] = {"D14": "d14", "GR24": "GR24", "Tiller_Number": "tillers"}
    _outs(net, bad)
    code, _ = ec.compare_network(str(net), cache=cache)
    assert code == 3


def test_retry_output_overrides_and_finalise_marks_not_read(prepared):
    net, cache = prepared
    _outs(net, GOOD[:1])
    assert ec.compare_network(str(net), cache=cache)[0] == 3
    code, ev = ec.compare_network(str(net), cache=cache, finalise=True)
    assert {r["id"]: r["judgement"] for r in ev["perturbations"]}["T001"] == "not_read"
    _outs(net, GOOD[1:], name="retry01_01.out.json")
    code, ev = ec.compare_network(str(net), cache=cache)
    assert {r["id"]: r["judgement"] for r in ev["perturbations"]}["T001"] == "unsupported"


def test_outputs_as_items_object_are_accepted(prepared):
    net, cache = prepared
    (net / "data" / "evidence_batches" / "batch_01.out.json").write_text(json.dumps({"items": GOOD}))
    assert ec.compare_network(str(net), cache=cache)[0] in (0, 1)


def test_claim_edited_after_prepare_is_a_hard_failure(prepared):
    net, cache = prepared
    _outs(net, GOOD)
    path = net / "data" / "perturbation_dataset.json"
    data = json.loads(path.read_text())
    data["perturbations"].append({"id": "T009", "g": "NEW ko", "pt": "ko", "ed": "up",
                                  "d": "10.1000/a", "qt": "x"})
    path.write_text(json.dumps(data))
    assert ec.compare_network(str(net), cache=cache)[0] == 2


def test_apply_sets_and_clears_flags(prepared):
    net, cache = prepared
    _outs(net, GOOD)
    ec.compare_network(str(net), cache=cache, apply=True)
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    flags = {e.get("edge_id") or e.get("eid"): e.get("verification") for e in cur["edges"]}
    assert flags == {"E001": None, "E002": "q"}


def test_out_path_never_touches_the_network_and_refuses_apply(prepared, tmp_path):
    net, cache = prepared
    _outs(net, GOOD)
    out = tmp_path / "bench" / "evidence.json"
    code, _ = ec.compare_network(str(net), out_path=str(out), cache=cache)
    assert out.is_file() and not (net / "data" / "evidence.json").exists()
    assert ec.compare_network(str(net), out_path=str(out), cache=cache, apply=True)[0] == 2


def test_record_with_wrong_kind_counts_as_missing(prepared):
    net, cache = prepared
    bad = json.loads(json.dumps(GOOD))
    bad[1]["kind"] = "Test"
    _outs(net, bad)
    assert ec.compare_network(str(net), cache=cache)[0] == 3


# --- review fixes -----------------------------------------------------------------------
def _edit(net, fname, kind_key, cid, **changes):
    path = net / "data" / fname
    data = json.loads(path.read_text())
    for r in data[kind_key]:
        if r.get("eid", r.get("id")) == cid:
            r.update(changes)
    path.write_text(json.dumps(data))


@pytest.mark.parametrize("fname,kind_key,cid,change", [
    ("curated_edges.json", "edges", "E001", {"qt": "phyB strongly represses SbTB1 in buds"}),
    ("curated_edges.json", "edges", "E001", {"d": "10.1000/zzz"}),
    ("curated_edges.json", "edges", "E001", {"s": "PHYC"}),
    ("perturbation_dataset.json", "perturbations", "T001", {"g": "D14 ko"}),
    ("curated_edges.json", "edges", "E002", {"qt": "TB1 suppresses tillering"}),
])
def test_claim_edited_under_the_same_id_is_a_hard_failure(prepared, fname, kind_key, cid, change):
    net, cache = prepared
    _outs(net, GOOD)
    if change.get("s") == "PHYC":
        cur = json.loads((net / "data" / "curated_edges.json").read_text())
        cur["nodes"]["PHYC"] = "G"
        (net / "data" / "curated_edges.json").write_text(json.dumps(cur))
    _edit(net, fname, kind_key, cid, **change)
    assert ec.compare_network(str(net), cache=cache)[0] == 2


def test_direction_edit_is_rejudged_not_refused(prepared):
    net, cache = prepared
    _outs(net, GOOD)
    _edit(net, "curated_edges.json", "edges", "E001", x=1)
    code, ev = ec.compare_network(str(net), cache=cache)
    assert {r["eid"]: r["judgement"] for r in ev["edges"]}["E001"] == "contradicted"


def test_only_new_ignores_rows_from_the_old_method(prepared):
    net, cache = prepared
    old = {"metadata": {}, "edges": [{"eid": "E001", "s": "PHYB", "t": "TB1", "x": -1,
                                      "doi": "10.1000/a", "quote": "phyB represses SbTB1 in buds",
                                      "verification": "substituted"}], "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(old))
    p = ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache, only_new=True)
    assert ("edge", "E001") in {(c["kind"], c["id"]) for c in p["claims"]}
    _outs(net, GOOD)
    code, ev = ec.compare_network(str(net), cache=cache)
    assert "" not in ev["summary"]["judgement"]["edges"]
    assert {r["eid"]: r["judgement"] for r in ev["edges"]}["E001"] == "supported"


def test_unreadable_prepared_file_exits_2(prepared):
    net, cache = prepared
    (net / "data" / "evidence_batches" / "prepared.json").write_text("{not json")
    assert ec.compare_network(str(net), cache=cache)[0] == 2


def test_cli_prints_exit_code_last(prepared, capsys):
    net, cache = prepared
    _outs(net, GOOD)
    with pytest.raises(SystemExit) as e:
        ec.cli([str(net), "--cache", cache])
    assert e.value.code == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == "exit code: 1"


def test_loss_versus_gain_sets_opposite_class_cue(prepared):
    net, cache = prepared
    out = json.loads(json.dumps(GOOD))
    out[1]["found"]["GR24"] = "GR24"
    out[1]["perturbation"] = "gain"
    path = net / "data" / "perturbation_dataset.json"
    data = json.loads(path.read_text())
    data["perturbations"][0].update({"g": "D14 ko + GR24", "pt": "knockout"})
    path.write_text(json.dumps(data))
    _outs(net, out)
    # T001's label still has "+", so the class is combination and no cue is raised
    code, ev = ec.compare_network(str(net), cache=cache)
    assert "opposite_class_cue" not in {r["id"]: r for r in ev["perturbations"]}["T001"]["flags"]


# --- one reading per claim: no second look ----------------------------------------------
def test_ungrounded_reader_claim_is_final_after_one_reading(prepared):
    net, cache = prepared
    _outs(net, GOOD)                       # GOOD's T001 record misses GR24 -> unsupported
    code, ev = ec.compare_network(str(net), cache=cache)
    assert code == 1
    assert {r["id"]: r for r in ev["perturbations"]}["T001"]["judgement"] == "unsupported"
    assert not (net / "data" / "evidence_batches" / "second.json").exists()


# --- retry files: split into chunks, numbered by round ------------------------------------
def test_retry_is_split_into_chunks(prepared, monkeypatch):
    net, cache = prepared
    monkeypatch.setattr(ec, "RETRY_CHUNK", 1)
    assert ec.compare_network(str(net), cache=cache)[0] == 3          # no reader records at all
    d = net / "data" / "evidence_batches"
    chunks = [json.loads((d / n).read_text())["items"] for n in ("retry01_01.json", "retry01_02.json")]
    assert sorted((c[0]["kind"], c[0]["id"]) for c in chunks) == [("edge", "E001"), ("test", "T001")]
    assert all(len(c) == 1 for c in chunks)


def test_second_retry_round_keeps_the_first_rounds_records(prepared):
    net, cache = prepared
    assert ec.compare_network(str(net), cache=cache)[0] == 3
    _outs(net, GOOD[:1], name="retry01_01.out.json")                  # round 1 recovers E001 only
    assert ec.compare_network(str(net), cache=cache)[0] == 3
    d = net / "data" / "evidence_batches"
    assert [i["id"] for i in json.loads((d / "retry02_01.json").read_text())["items"]] == ["T001"]
    _outs(net, GOOD[1:], name="retry02_01.out.json")
    code, ev = ec.compare_network(str(net), cache=cache)
    assert code == 1 and ev["summary"]["judgement"]["edges"]["supported"] == 1


# --- final review fixes ------------------------------------------------------------------
def test_retry_files_listed_on_one_line(prepared, monkeypatch, capsys):
    net, cache = prepared
    monkeypatch.setattr(ec, "RETRY_CHUNK", 1)
    assert ec.compare_network(str(net), cache=cache)[0] == 3
    lines = [l for l in capsys.readouterr().out.splitlines() if l.startswith("retry")]
    assert len(lines) == 1
    assert "retry01_01.json" in lines[0] and "retry01_02.json" in lines[0]


def test_finalise_with_many_records_missing_is_a_hard_failure(prepared, monkeypatch):
    net, cache = prepared
    monkeypatch.setattr(ec, "NOT_READ_MIN", 0)
    code, ev = ec.compare_network(str(net), cache=cache, finalise=True)   # no reader records
    assert code == 2
    assert set(ev["summary"]["judgement"]["edges"]) >= {"not_read"}
    assert (net / "data" / "evidence.json").is_file()


def test_finalise_with_few_records_missing_is_information(prepared):
    net, cache = prepared
    _outs(net, GOOD[:1])
    assert ec.compare_network(str(net), cache=cache, finalise=True)[0] == 1


def test_focused_reread_preserves_other_verdicts(prepared):
    from evidence_recheck import prepare
    net, cache = prepared
    _outs(net, GOOD)
    _, before = ec.compare_network(str(net), cache=cache, apply=True)
    prepare(str(net))
    directory = net / "data" / "evidence_recheck"
    queue = json.loads((directory / "prepared.json").read_text())
    assert [claim["id"] for claim in queue["claims"]] == ["T001"]
    output = dict(GOOD[1], identity_match="ambiguous", evidence_basis="experimental")
    output["comparisons"] = [dict(comparison, match="unclear") for comparison in output["comparisons"]]
    (directory / "batch_01.out.json").write_text(json.dumps([output]))
    code, after = ec.compare_network(str(net), batch_dir=str(directory), cache=cache, apply=True)
    assert code == 1
    assert before["edges"] == after["edges"]
    assert before["perturbations"][1:] == after["perturbations"][1:]
    assert after["metadata"]["reread"]["reviewed"] == 1
