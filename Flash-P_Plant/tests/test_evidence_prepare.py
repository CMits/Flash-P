"""evidence_prepare.py — offline, from a seeded paper cache (spec 2026-10-09 §3-4)."""
import json
from pathlib import Path

import pytest

import evidence_prepare as ep
import light_io
from provenance import Config, Store
from provenance.litapi import PaperRecord

ABS = ("Tillering is a key trait. We found that d14 mutants produced more tillers than "
       "wild type. Strigolactone signalling requires D14. phyB represses SbTB1 in buds. "
       "These results explain bud outgrowth.")


def _net(tmp_path: Path) -> Path:
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    meta = {"phenotype": "Tiller Number in Sorghum", "species": "Sorghum bicolor",
            "phenotype_node": "Tiller_Number",
            "phenotype_up": "up = more tillers per plant"}
    light_io.dump_slim(str(net / "data" / "curated_edges.json"), {
        "metadata": meta, "nodes": {"PHYB": "G", "TB1": "G", "Tiller_Number": "P"},
        "edges": [{"eid": "E001", "s": "PHYB", "t": "TB1", "x": -1, "d": "10.1000/a",
                   "qt": "phyB represses SbTB1 in buds"},
                  {"eid": "E002", "s": "TB1", "t": "Tiller_Number", "x": -1, "d": "10.1000/a"}]},
        "curated_edges")
    light_io.dump_slim(str(net / "data" / "perturbation_dataset.json"), {
        "metadata": meta, "perturbations": [
            {"id": "T001", "g": "D14 ko + GR24", "pt": "rescue", "ed": "up", "d": "10.1000/a",
             "qt": "d14 mutants produced more tillers than wild type", "sp": "Oryza sativa"},
            {"id": "T002", "g": "MOC1 oe", "pt": "oe", "ed": "up", "d": "10.1000/a",
             "qt": "MOC1 overexpression doubled tiller number"},
            {"id": "T003", "g": "D3 ko", "pt": "ko", "ed": "up", "d": "10.1000/missing",
             "qt": "d3 mutants had many tillers"}]}, "perturbation_dataset")
    return net


@pytest.fixture
def cache(tmp_path):
    path = str(tmp_path / "c.db")
    with Store(path) as st:
        rec = PaperRecord.empty("10.1000/a")
        rec.update({"title": "Tillering in rice", "year": 2009, "abstract": ABS})
        st.put(rec)
    return path


def _run(tmp_path, cache):
    net = _net(tmp_path)
    prepared = ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache)
    return net, prepared


def test_items_and_presettled_claims(tmp_path, cache):
    net, prepared = _run(tmp_path, cache)
    by = {(c["kind"], c["id"]): c for c in prepared["claims"]}
    assert "batch" in by[("edge", "E001")] and "judgement" not in by[("edge", "E001")]
    assert by[("edge", "E002")]["judgement"] == "no_quote"
    assert by[("test", "T002")]["judgement"] == "quote_unverifiable"   # abstract only, not in it
    assert by[("test", "T003")]["judgement"] == "paper_not_found"
    assert by[("test", "T001")]["quote_check"] == "found"


def test_batch_items_carry_names_context_and_no_claim_answers(tmp_path, cache):
    net, prepared = _run(tmp_path, cache)
    batch = json.loads((net / "data" / "evidence_batches" / "batch_01.json").read_text())
    items = {(i["kind"], i["id"]): i for i in batch["items"]}
    t = items[("test", "T001")]
    assert t["names"] == ["D14 ko", "GR24", "Tiller_Number"]
    assert t["phenotype"] == {"name": "Tiller_Number",
                              "definition": "Tiller Number in Sorghum; up = more tillers per plant"}
    assert "[[We found that d14 mutants produced more tillers than wild type.]]" in t["context"]
    assert t["context"].startswith("Tillering is a key trait.")
    assert t["section"] == "abstract" and t["title"] == "Tillering in rice"
    assert items[("edge", "E001")]["names"] == ["PHYB", "TB1"]
    for item in batch["items"]:
        assert not {"x", "ed", "inv", "pt", "doi", "d", "sign", "verification", "judgement"} & set(item)
    text = json.dumps(batch)
    assert "10.1000/a" not in text and '"ed"' not in text


def test_batch_size_splits_items(tmp_path, cache):
    net = _net(tmp_path)
    p = ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache, batch_size=1)
    assert p["metadata"]["batches"] == ["batch_01", "batch_02"]


def test_rerun_clears_old_batch_and_output_files(tmp_path, cache):
    net, _ = _run(tmp_path, cache)
    d = net / "data" / "evidence_batches"
    (d / "batch_09.json").write_text("{}")
    (d / "batch_01.out.json").write_text("[]")
    ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache)
    assert not (d / "batch_09.json").exists() and not (d / "batch_01.out.json").exists()


def test_only_new_prepares_only_claims_missing_from_evidence(tmp_path, cache):
    net, prepared = _run(tmp_path, cache)
    rows = {"edges": [{"eid": "E001", "s": "PHYB", "t": "TB1", "x": -1, "doi": "10.1000/a",
                       "quote": "phyB represses SbTB1 in buds", "verification": "co-mentioned",
                       "judgement": "supported"}],
            "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(rows))
    p = ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache, only_new=True)
    keys = {(c["kind"], c["id"]) for c in p["claims"]}
    assert ("edge", "E001") not in keys and ("edge", "E002") in keys
    assert p["metadata"]["only_new"] is True


def test_context_window_ellipsis_and_fallback():
    abstract = "One. Two is here. Three starts and ends. Four. Five. Six."
    ctx = ep.context_window("Two is here. … Three starts", "abstract", abstract, "", n=1)
    assert ctx == "One. [[Two is here. Three starts and ends.]] Four."
    assert ep.context_window("not present anywhere", "abstract", abstract, "") == \
        "[[not present anywhere]]"


def test_context_window_reads_full_text_section():
    ft = "## Results\nAlpha one. The d14 line had more tillers. Gamma three."
    ctx = ep.context_window("The d14 line had more tillers", "full_text:Results", "", ft, n=1)
    assert ctx == "Alpha one. [[The d14 line had more tillers.]] Gamma three."


def test_cli_last_line_lists_batches(tmp_path, cache, capsys):
    net = _net(tmp_path)
    code = ep.main([str(net), "--offline", "--cache", cache])
    last = capsys.readouterr().out.strip().splitlines()[-1]
    assert code == 0 and last.startswith("batches: ") and last.endswith("batch_01.json")


def test_rerun_keeps_files_it_did_not_write(tmp_path, cache):
    net = _net(tmp_path)
    out = tmp_path / "shared_dir"
    out.mkdir()
    (out / "evidence.json").write_text("{}")
    ep.prepare_network(str(net), out_dir=str(out), cfg=Config(offline=True), cache=cache)
    assert (out / "evidence.json").exists() and (out / "batch_01.json").exists()


def test_fetch_cited_asks_europe_pmc_once_per_doi(tmp_path, cache, monkeypatch):
    calls = []
    monkeypatch.setattr(ep, "_open_record", lambda d, st, cfg, tried: None)
    monkeypatch.setattr(ep, "_add_europepmc", lambda rec, d, st, cfg, tried, since: calls.append(d))
    seen = set()
    with Store(cache) as st:
        for _ in range(3):
            ep.fetch_cited("10.1000/b", st, Config(), seen)
        st.mark_miss("10.1000/c", "test")
        ep.fetch_cited("10.1000/c", st, Config(), seen)
    assert calls == ["10.1000/b"]


# --- final review fixes ------------------------------------------------------------------
def test_cli_prints_batches_then_exit_code(tmp_path, cache, capsys):
    net = _net(tmp_path)
    with pytest.raises(SystemExit) as e:
        ep.cli([str(net), "--offline", "--cache", cache])
    lines = capsys.readouterr().out.strip().splitlines()
    assert e.value.code == 0 and lines[-1] == "exit code: 0" and lines[-2].startswith("batches: ")


def test_a_claim_that_raises_is_settled_not_fatal(tmp_path, cache, monkeypatch):
    real = ep.check_quote_on_record

    def boom(quote, doi, sign, store, cfg):
        if "MOC1" in quote:
            raise TypeError("unexpected record shape")
        return real(quote, doi, sign, store, cfg)

    monkeypatch.setattr(ep, "check_quote_on_record", boom)
    net, prepared = _run(tmp_path, cache)
    by = {(c["kind"], c["id"]): c for c in prepared["claims"]}
    assert by[("test", "T002")]["judgement"] == "quote_unverifiable"
    assert "unexpected record shape" in by[("test", "T002")]["quote_note"]
    assert "batch" in by[("edge", "E001")]                 # the other claims still prepared
