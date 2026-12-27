"""kegg_ground.py — Step 1.6 KEGG grounding of ungrounded biosynthetic edges (spec 2026-11-18 §4-§6).

The network is a small seeded folder (curated_edges.json, perturbation_dataset.json,
evidence.json) written in each test. KEGG is served from an in-test dict through
``KeggClient(fetch=...)``: the flavonoid map is fixtures/kegg/ath00941.kgml.xml (real KGML,
DFR R03123 dihydrokaempferol -> leucopelargonidin, FLS R03126 dihydrokaempferol -> kaempferol);
list lines copied from rest.kegg.jp 2026-11-18, KO links and the soybean gene SYNTHETIC.
NCBI extracts are written empty so the ncbi route finds nothing and never downloads.
No test touches the network.
"""
import json
from pathlib import Path

import pytest

import check_network_structure as cns
import evidence_compare as ec
import evidence_prepare as ep
import kegg_ground as kg
import kegg_prepare as kp
import light_io
from kegg import GenomeChoice, KeggClient
from kegg.picks import append_picks, load_picks
from provenance import Config, Store
from provenance.litapi import PaperRecord
from test_evidence_prepare import ABS, _net as _sorghum_net

KEGG_FIX = Path(__file__).resolve().parent / "fixtures" / "kegg"


DFR, FLS1 = "ath:AT5G42800", "ath:AT5G08640"

KEGG = {
    "info/kegg": (KEGG_FIX / "info_kegg.txt").read_text(),
    "list/pathway/ath": "path:ath00941\tFlavonoid biosynthesis - Arabidopsis thaliana (thale cress)",
    "get/ath00941/kgml": (KEGG_FIX / "ath00941.kgml.xml").read_text(),
    "list/ath": "\n".join([
        "ath:AT5G42800\tCDS\t5:complement(17164093..17166032)\tDFR, TT3; dihydroflavonol 4-reductase",
        "ath:AT5G08640\tCDS\t5:2802626..2804690\tFLS1, FLS; flavonol synthase 1",
        "ath:AT1G56650\tCDS\t1:complement(21233555..21235292)\tPAP1, MYB75; production of "
        "anthocyanin pigment 1",
    ]),
    "link/ko/ath": "ath:AT5G42800\tko:K13082\nath:AT5G08640\tko:K05278",
    "conv/ath/ncbi-geneid": "ncbi-geneid:834288\tath:AT5G42800",
    "list/ko": "K13082\tDFR; bifunctional dihydroflavonol 4-reductase/flavanone 4-reductase "
               "[EC:1.1.1.219 1.1.1.234]",
    "list/compound": "\n".join([
        "C00974\tDihydrokaempferol; Aromadendrin; (+)-Dihydrokaempferol; (+)-Aromadendrin",
        "C03648\tcis-3,4-Leucopelargonidin",
        "C05903\tKaempferol; 3,5,7,4'-Tetrahydroxyflavone",
    ]),
    "get/cpd:C00974": "ENTRY       C00974                      Compound\nNAME        Dihydrokaempferol\n///",
    "get/cpd:C03648": "ENTRY       C03648                      Compound\nNAME        cis-3,4-Leucopelargonidin\n///",
    "get/cpd:C05903": "ENTRY       C05903                      Compound\nNAME        Kaempferol\n///",
    # SYNTHETIC: a soybean DFR in the same KO as Arabidopsis DFR
    "list/gmx": "gmx:100000001\tCDS\t1:1..2\tDFR1; dihydroflavonol 4-reductase 1",
    "link/ko/gmx": "gmx:100000001\tko:K13082",
    "conv/gmx/ncbi-geneid": "ncbi-geneid:100000001\tgmx:100000001",
}


def _client(tmp_path, kegg=None):
    cache = tmp_path / "kegg_cache"
    cache.mkdir(exist_ok=True)
    for taxid in (3702, 3847):   # empty NCBI extracts: route ncbi finds nothing, no download
        (cache / f"ncbi_gene_info_{taxid}.tsv").write_text("")
    served = KEGG if kegg is None else kegg

    def fetch(path):
        if path not in served:
            raise OSError(f"not in the test KEGG: {path}")
        return served[path]

    return KeggClient(cache_dir=str(cache), fetch=fetch, min_interval=0)


def _unavailable_client(tmp_path):
    def fetch(path):
        raise OSError("connection refused")
    return KeggClient(cache_dir=str(tmp_path / "empty_cache"), fetch=fetch, min_interval=0)


NODES = {"DFR": "G", "FLS1": "G", "GmDFR1": "G", "MYB75": "G", "Dihydrokaempferol": "M",
         "Leucopelargonidin": "M", "Kaempferol": "M", "Anthocyanin_Content": "P"}
EDGES = [
    # eid, source, target, sign, ungrounded?
    ("E001", "DFR", "Leucopelargonidin", 1, True),            # rescued, 1 step
    ("E002", "Dihydrokaempferol", "Leucopelargonidin", 1, False),   # reader grounded it
    ("E003", "Leucopelargonidin", "Anthocyanin_Content", 1, True),  # phenotype: out of scope
    ("E004", "FLS1", "Leucopelargonidin", 1, True),           # other branch: no match
    ("E005", "DFR", "Leucopelargonidin", -1, True),           # sign: DFR makes it
    ("E006", "MYB75", "Leucopelargonidin", 1, True),          # regulator: no reaction
]


def _row(eid, s, t, x, ungrounded, judgement=None, reason=None):
    judgement = judgement or ("unsupported" if ungrounded else "supported")
    reason = reason if reason is not None else (f"not named in the text: {s}" if ungrounded else "")
    return {"eid": eid, "s": s, "t": t, "x": x, "doi": "10.1000/a", "quote": "q",
            "previous_doi": "", "judgement": judgement, "judgement_reason": reason,
            "reader": {"kind": "edge", "id": eid},
            "verification": "ungrounded" if ungrounded else "co-mentioned",
            "verification_reason": reason, "evidence": "", "flags": []}


def _net(tmp_path, species="Arabidopsis thaliana", rows=None, extra_edges=(), extra_nodes=None,
         extra_fn=None):
    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    meta = {"phenotype": "Anthocyanin Content", "species": species,
            "phenotype_node": "Anthocyanin_Content",
            "phenotype_up": "more anthocyanin per unit fresh weight"}
    edges = list(EDGES) + list(extra_edges)
    curated = [{"eid": e, "s": s, "t": t, "x": x, "d": "10.1000/a", "qt": "q",
                **({"v": "q"} if ungrounded else {})} for e, s, t, x, ungrounded in edges]
    light_io.dump_slim(str(net / "data" / "curated_edges.json"),
                       {"metadata": meta, "nodes": {**NODES, **(extra_nodes or {})},
                        "fn": {"DFR": "dihydroflavonol 4-reductase", **(extra_fn or {})},
                        "edges": curated},
                       "curated_edges")
    light_io.dump_slim(str(net / "data" / "perturbation_dataset.json"), {
        "metadata": meta, "perturbations": [
            {"id": "T001", "g": "DFR ko", "pt": "ko", "ed": "dn", "d": "10.1000/a",
             "qt": "q", "v": "q"}]}, "perturbation_dataset")
    e_rows = rows if rows is not None else [_row(*e) for e in edges]
    t_rows = [{"id": "T001", "g": "DFR ko", "pt": "ko", "ed": "dn", "doi": "10.1000/a",
               "judgement": "unsupported", "judgement_reason": "not named in the text: DFR",
               "verification": "ungrounded", "verification_reason": "x"}]
    evidence = {"metadata": {"species": species, "method": "reader",
                             "status_meaning": {"co-mentioned": "c", "ungrounded": "u"}},
                "summary": {"edges": {}, "perturbations": {}, "grounded": 0, "claims": 0},
                "papers": {}, "edges": e_rows, "perturbations": t_rows}
    (net / "data" / "evidence.json").write_text(json.dumps(evidence, indent=2))
    return net


def _evidence(net):
    return json.loads((net / "data" / "evidence.json").read_text())


def _rows(net):
    return {r["eid"]: r for r in _evidence(net)["edges"]}


def _flags(net):
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    return {e["edge_id"]: e.get("verification") for e in cur["edges"]}


def _bytes(net):
    return {p.name: p.read_bytes() for p in (net / "data").iterdir() if p.is_file()}


BR08610_ARABIDOPSIS = """\
+X
!
AEukaryota
B  Viridiplantae
C    Streptophyta
D      Brassicales
E        Brassicaceae
F          Arabidopsis
G            ath  Arabidopsis thaliana (thale cress)
"""


# kegg_prepare.py writes prepared.json and the batches from the same fixture KEGG (every
# ``find`` query answers empty); fake ``.out.json`` files stand in for the Haiku agent.

DFR_PICKS = {"DFR": DFR, "FLS1": FLS1, "MYB75": "ath:AT1G56650",
             "Leucopelargonidin": "cpd:C03648"}


def _hclient(tmp_path, kegg=None):
    """``_client`` with every KEGG ``find`` query outside the fixture answering empty."""
    served = KEGG if kegg is None else kegg
    client = _client(tmp_path, served)
    inner = client._fetch

    def fetch(path):
        if path.startswith("find/") and path not in served:
            return ""
        return inner(path)

    client._fetch = fetch
    return client


def _batches(net):
    return net / "data" / "kegg_batches"


def _prepared(net):
    return json.loads((_batches(net) / "prepared.json").read_text())


def _prepare(tmp_path, net, kegg=None):
    assert kp.prepare_network(str(net), client=_hclient(tmp_path, kegg)) == 0


def _answer(net, picks, confidence="clear", broader=(), tag_prefix="batch_"):
    """Write each batch's (or retry's) .out.json with ``picks`` {node: pick}."""
    for path in sorted(_batches(net).glob(tag_prefix + "[0-9][0-9].json")):
        items = json.loads(path.read_text())["items"]
        records = [{"id": it["id"], "pick": picks[it["node"]], "reason": f"r {it['node']}",
                    "confidence": "none" if picks[it["node"]] == "none" else confidence,
                    "broader": it["node"] in broader}
                   for it in items if it["node"] in picks]
        path.with_name(path.stem + ".out.json").write_text(json.dumps(records))


def _haiku(tmp_path, net, kegg=None, **kwargs):
    return kg.ground_network(str(net), apply=True, client=_hclient(tmp_path, kegg), **kwargs)


def _dfr(tmp_path, net, picks=None, kegg=None, **kwargs):
    """Prepare, answer every batch with ``picks`` (default ``DFR_PICKS``), then ground."""
    _prepare(tmp_path, net, kegg)
    _answer(net, DFR_PICKS if picks is None else picks)
    return _haiku(tmp_path, net, kegg, **kwargs)


def test_rescues_ungrounded_dfr_edge(tmp_path):
    net = _net(tmp_path)
    code, summary = _dfr(tmp_path, net)
    assert code == 0
    row = _rows(net)["E001"]
    assert row["verification"] == "database"
    assert row["verification_reason"] == "KEGG ath: R03123 (1 step)"
    k = row["kegg"]
    assert k["organism"] == "ath" and k["kind"] == "enzyme_product"
    assert k["steps"] == 1 and k["reactions"] == ["R03123"] and k["intermediates"] == []
    assert k["genes"] == [DFR] and k["kos"] == ["ko:K13082"]
    assert k["gene_descriptions"] == {DFR: "dihydroflavonol 4-reductase"}
    assert k["gene_route"] == "pick_gene"
    assert k["reversible"] is False and k["also_opposite"] is False
    assert k["foreign_gene"] is False and k["reader_rejected"] is False
    assert k["reader_reason"] == "not named in the text: DFR"
    assert k["release"].startswith("pathway")
    # the reader's record is untouched
    assert row["judgement"] == "unsupported"
    assert row["judgement_reason"] == "not named in the text: DFR"
    assert _flags(net)["E001"] is None                    # v cleared in curated_edges.json
    assert _flags(net)["E004"] == "q"
    ev = _evidence(net)
    assert ev["summary"]["edges"]["database"] == 1
    assert ev["summary"]["grounded"] == 2                 # E002 co-mentioned + E001 database
    assert "database" in ev["metadata"]["status_meaning"]
    assert summary["organism"] == "ath" and summary["rescued"] == 1
    assert summary["checked"] == 5                        # E001, E003 (trait), E004-E006
    assert summary["by_steps"] == {"1": 1}
    assert summary["by_reason"] == {"no matching reaction": 2,
                                    "sign contradicts reaction": 1,
                                    "trait resolver: no candidates": 1}
    assert summary["rescued_by_route"] == {"pick_gene": 1, "pick_ko": 0}
    assert k["compound_route"] == {"target": "pick_compound"}
    assert summary["rescued_by_compound_route"] == {"pick_compound": 1, "pick_class": 0,
                                                    "hormone_table": 0}


def test_unrescued_in_scope_rows_get_a_reason_and_the_resolver_record(tmp_path):
    net = _net(tmp_path)
    _dfr(tmp_path, net)
    rows = _rows(net)
    assert rows["E004"]["kegg"]["reason"] == "no matching reaction"
    assert rows["E005"]["kegg"]["reason"] == "sign contradicts reaction"
    assert set(rows["E005"]["kegg"]) == {"reason", "resolver", "genome"}
    assert rows["E004"]["verification"] == "ungrounded"
    assert "kegg" not in rows["E002"]                     # grounded by the reader: out of scope


def test_never_touches_grounded_rows(tmp_path):
    net = _net(tmp_path)
    before = _rows(net)["E002"]
    _dfr(tmp_path, net)
    assert _rows(net)["E002"] == before


def test_never_touches_perturbations(tmp_path):
    net = _net(tmp_path)
    pert = (net / "data" / "perturbation_dataset.json").read_bytes()
    before = _evidence(net)["perturbations"]
    _dfr(tmp_path, net)
    assert (net / "data" / "perturbation_dataset.json").read_bytes() == pert
    assert _evidence(net)["perturbations"] == before


def test_rejected_rescue_tagged(tmp_path):
    rows = [_row(*e) for e in EDGES]
    rows[0] = _row("E001", "DFR", "Leucopelargonidin", 1, True, judgement="contradicted",
                   reason="the text says the source represses the target")
    net = _net(tmp_path, rows=rows)
    _, summary = _dfr(tmp_path, net)
    row = _rows(net)["E001"]
    assert row["verification"] == "database"
    assert row["judgement"] == "contradicted"
    assert row["kegg"]["reader_rejected"] is True
    assert summary["rescued_rejected"] == 1


@pytest.mark.parametrize("judgement,reason,rejected", [
    ("unsupported", "not named in the text: DFR", False),
    ("unsupported", "the text states no effect of the source on the target", True),
    ("unsupported", "the text has the target acting on the source", True),
    ("contradicted", "the text says the source represses the target", True),
    ("quote_absent", "the quote is not in the cited paper's open full text", False),
    ("not_read", "the evidence reader returned no usable record", False),
])
def test_reader_rejected_rule(judgement, reason, rejected):
    assert kg.reader_rejected({"judgement": judgement, "judgement_reason": reason}) is rejected


def test_home_species_prefix_passed_to_the_candidates(tmp_path):
    # "Ath" (genus + 2 species letters) is the network species' own prefix, from metadata.species
    net = _net(tmp_path, extra_edges=[("E007", "AthDFR", "Leucopelargonidin", 1, True)],
               extra_nodes={"AthDFR": "G"})
    _prepare(tmp_path, net)
    assert DFR in [c["id"] for c in _prepared(net)["nodes"]["AthDFR"]["candidates"]]
    _answer(net, {**DFR_PICKS, "AthDFR": DFR})
    _haiku(tmp_path, net)
    row = _rows(net)["E007"]
    assert row["verification"] == "database"
    assert row["kegg"]["genes"] == [DFR] and row["kegg"]["foreign_gene"] is False


def test_species_without_a_kegg_genome_own_or_relative_skips(tmp_path, capsys):
    # no own genome, no Mentha genome, and no family relative (empty lineage)
    net = _net(tmp_path, species="Mentha x piperita")
    before = _bytes(net)
    kegg = {**KEGG, "find/genome/Mentha+x+piperita": "\n",   # KEGG's empty answers
            "find/genome/Mentha+piperita": "\n",         # (2026-11-19)
            "get/br:br08610": BR08610_ARABIDOPSIS}
    code, summary = kg.ground_network(str(net), apply=True, client=_hclient(tmp_path, kegg),
                                      lineage=lambda species: [])
    assert code == 0
    assert _bytes(net) == before
    assert "no KEGG genome" in capsys.readouterr().out
    assert summary["organism"] is None and summary["rescued"] == 0


def test_species_outside_the_table_looked_up_in_kegg(tmp_path, capsys):
    # find/genome line copied from rest.kegg.jp 2026-11-19; no in-scope rows, so neither
    # prepared.json nor the species graph is read
    kegg = {**KEGG, "find/genome/Eucalyptus+grandis": "T03547\tegr; Eucalyptus grandis (rose gum)\n"}
    net = _net(tmp_path, species="Eucalyptus grandis", rows=[])
    code, summary = kg.ground_network(str(net), apply=True, client=_client(tmp_path, kegg))
    assert code == 0
    assert summary["organism"] == "egr"
    assert "KEGG egr" in capsys.readouterr().out


def test_kegg_unavailable_during_genome_lookup(tmp_path, capsys):
    net = _net(tmp_path, species="Eucalyptus grandis")
    before = _bytes(net)
    code, summary = kg.ground_network(str(net), apply=True, client=_unavailable_client(tmp_path))
    assert code == 0
    assert _bytes(net) == before
    assert "KEGG unavailable" in capsys.readouterr().out
    assert summary["organism"] is None


def test_kegg_unavailable_writes_nothing(tmp_path, capsys):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    before = _bytes(net)
    code, _ = kg.ground_network(str(net), apply=True, client=_unavailable_client(tmp_path))
    assert code == 0
    assert _bytes(net) == before
    assert "KEGG unavailable" in capsys.readouterr().out


def test_unreadable_evidence_exits_2(tmp_path):
    net = _net(tmp_path)
    (net / "data" / "evidence.json").write_text("{not json")
    assert _haiku(tmp_path, net)[0] == 2


def test_out_writes_elsewhere_and_refuses_apply(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    before = _bytes(net)
    out = tmp_path / "elsewhere" / "evidence.json"
    assert kg.ground_network(str(net), apply=True, out=str(out),
                             client=_hclient(tmp_path))[0] == 2
    code, summary = kg.ground_network(str(net), out=str(out), client=_hclient(tmp_path))
    assert code == 0 and summary["rescued"] == 1
    assert _bytes(net) == before
    assert {r["eid"]: r for r in json.loads(out.read_text())["edges"]}["E001"][
        "verification"] == "database"


def test_idempotent(tmp_path):
    net = _net(tmp_path)
    _dfr(tmp_path, net)
    first = _bytes(net)
    _haiku(tmp_path, net)
    assert _bytes(net) == first


def test_cli_prints_exit_code_last(tmp_path, capsys, monkeypatch):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    client = _hclient(tmp_path)
    monkeypatch.setattr(kg, "KeggClient", lambda: client)
    with pytest.raises(SystemExit) as e:
        kg.cli([str(net), "--apply"])
    assert e.value.code == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1] == "exit code: 0"
    assert any("rescued 1" in line for line in lines)


def test_cli_has_no_resolver_switch(tmp_path):
    with pytest.raises(SystemExit) as e:
        kg.main([str(tmp_path), "--resolver", "rules"])
    assert e.value.code == 2                              # argparse: unrecognised argument


def test_only_new_prior_database_row_survives(tmp_path):
    """A later --only-new compare (REFINEMENT rule 8) keeps an earlier KEGG rescue."""
    cache = str(tmp_path / "c.db")
    with Store(cache) as st:
        rec = PaperRecord.empty("10.1000/a")
        rec.update({"title": "Tillering in rice", "year": 2009, "abstract": ABS})
        st.put(rec)
    net = _sorghum_net(tmp_path)
    prior = {"metadata": {}, "edges": [
        {"eid": "E001", "s": "PHYB", "t": "TB1", "x": -1, "doi": "10.1000/a",
         "quote": "phyB represses SbTB1 in buds", "previous_doi": "",
         "judgement": "unsupported", "judgement_reason": "not named in the text: PHYB",
         "reader": {}, "verification": "database",
         "verification_reason": "KEGG sbi: R00001 (1 step)", "kegg": {"organism": "sbi"}}],
        "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(prior))
    ep.prepare_network(str(net), cfg=Config(offline=True), cache=cache, only_new=True)
    ec.compare_network(str(net), cache=cache, apply=True)
    rows = {r["eid"]: r for r in _evidence(net)["edges"]}
    assert rows["E001"]["verification"] == "database"
    assert rows["E001"]["kegg"] == {"organism": "sbi"}
    assert _flags(net)["E001"] is None


def test_structure_check_passes_after_rescue(tmp_path):
    net = _net(tmp_path)
    nodes = [{"id": n, "type": t} for n, t in NODES.items()]
    edges = [{"source": "DFR", "target": "Leucopelargonidin", "sign": 1, "doi": "10.1000/a"}]
    assert cns.check_evidence(net, edges, nodes)["blocking"]
    _dfr(tmp_path, net)
    report = cns.check_evidence(net, edges, nodes)
    assert report["blocking"] == [] and report["passed"]
    assert report["database"] == [{"source": "DFR", "target": "Leucopelargonidin",
                                   "reason": "KEGG ath: R03123 (1 step)"}]


def test_carrier_endpoint_recorded_and_counted(tmp_path, monkeypatch):
    # The fixture map has no carrier, so mark DFR's match as one with a carrier end.
    import dataclasses
    real = kg.match_edge

    def tagged(*args, **kwargs):
        return dataclasses.replace(real(*args, **kwargs), carrier_endpoint=True)

    monkeypatch.setattr(kg, "match_edge", tagged)
    net = _net(tmp_path)
    _, summary = _dfr(tmp_path, net)
    assert _rows(net)["E001"]["kegg"]["carrier_endpoint"] is True
    assert summary["rescued_carrier_endpoint"] == 1


def test_carrier_endpoint_false_by_default(tmp_path):
    net = _net(tmp_path)
    _, summary = _dfr(tmp_path, net)
    assert _rows(net)["E001"]["kegg"]["carrier_endpoint"] is False
    assert summary["rescued_carrier_endpoint"] == 0


def test_row_of_a_changed_curated_edge_left_untouched(tmp_path):
    # evidence.json predates a Step 1 edit: E001 was DFR -| Leucopelargonidin, the curated
    # edge is now DFR -> Leucopelargonidin. E008's edge was removed from curated_edges.json.
    rows = [_row(*e) for e in EDGES]
    rows[0] = _row("E001", "DFR", "Leucopelargonidin", -1, True)
    rows[0]["kegg"] = {"reason": "an earlier run"}
    rows.append(_row("E008", "DFR", "Leucopelargonidin", 1, True))
    net = _net(tmp_path, rows=rows)
    _, summary = _dfr(tmp_path, net)
    after = _rows(net)
    assert after["E001"] == rows[0]
    assert after["E008"] == rows[-1]
    assert summary["by_reason"]["curated edge changed"] == 2
    assert summary["rescued"] == 0 and summary["checked"] == 6
    assert _flags(net)["E001"] == "q"


def test_evidence_written_atomically(tmp_path, monkeypatch):
    import os
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    replaced = []
    real_replace = os.replace

    def spy(src, dst):
        replaced.append((str(src), str(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr(kg.os, "replace", spy)
    _haiku(tmp_path, net)
    evidence = str(net / "data" / "evidence.json")
    temps = [src for src, dst in replaced if dst == evidence]
    assert len(temps) == 1
    assert os.path.dirname(temps[0]) == os.path.dirname(evidence)
    assert str(os.getpid()) in os.path.basename(temps[0])
    assert not [p for p in (net / "data").iterdir() if p.name.endswith(".part")]


def test_reason_text_names_the_opposite_route():
    rec = {"reactions": ["R1", "R2"], "steps": 2, "also_opposite": True, "gene_route": "ncbi"}
    assert kg._reason_text("ath", rec) == \
        "KEGG ath: R1 → R2 (2 steps); KEGG also supports the opposite sign"
    rec["gene_route"] = ""
    assert kg._reason_text("ath", rec) == \
        "KEGG ath: R1 → R2 (2 steps); KEGG also has a route in the opposite direction"
    rec["also_opposite"] = False
    assert kg._reason_text("ath", rec) == "KEGG ath: R1 → R2 (2 steps)"


# ------------------------------------------------------------------ class compounds and the trait
# The glucosinolate map is fixtures/kegg/ath00966.kgml.xml (real KGML, 2026-10-21): R08684 amino
# acid -> aldoxime (CYP79F1/F2, CYP79B2/B3, CYP79A2), R08687 thiohydroximate ->
# desulfoglucosinolate (UGT74B1), R08688 desulfoglucosinolate -> glucosinolate (SOT16/17/18), all
# KEGG Generic compounds. list lines copied from rest.kegg.jp 2026-11-19; get/cpd: entries trimmed
# to ENTRY / NAME / COMMENT.

def _generic(cid, name):
    return (f"ENTRY       {cid}                      Compound\nNAME        {name}\n"
            "COMMENT     Generic compound in reaction hierarchy\n///")


GSL_KEGG = {
    "info/kegg": KEGG["info/kegg"],
    "list/pathway/ath": "path:ath00966\tGlucosinolate metabolism - Arabidopsis thaliana (thale cress)",
    "get/ath00966/kgml": (KEGG_FIX / "ath00966.kgml.xml").read_text(),
    "list/ath": "\n".join([
        "ath:AT1G16410\tCDS\t1:5608682..5612064\tCYP79F1; cytochrome p450 79f1",
        "ath:AT4G39950\tCDS\t4:18525042..18527602\tCYP79B2; cytochrome P450, family 79, "
        "subfamily B, polypeptide 2",
        "ath:AT1G24100\tCDS\t1:complement(8525334..8527087)\tUGT74B1; UDP-glucosyl transferase 74B1",
        "ath:AT1G18590\tCDS\t1:6398531..6400029\tSOT17; sulfotransferase 17",
        "ath:AT5G61420\tCDS\t5:complement(24689069..24691187)\tMYB28; myb domain protein 28",
    ]),
    "link/ko/ath": "\n".join(["ath:AT1G16410\tko:K12154", "ath:AT1G18590\tko:K22321",
                              "ath:AT1G24100\tko:K11820", "ath:AT4G39950\tko:K11812",
                              "ath:AT5G61420\tko:K09422"]),
    "conv/ath/ncbi-geneid": "",
    "list/ko": "",
    "list/compound": "\n".join([
        "C00045\tAmino acid; Amino acids",
        "C17259\tdesulfo-Glucosinolate; Desulfoglucosinolate",
        "C17260\tGlucosinolate",
        "C17261\tThiohydroximic acid; Thiohydroximate",
        "C23231\tAldoxime",
    ]),
    "get/cpd:C00045": _generic("C00045", "Amino acid"),
    "get/cpd:C17259": _generic("C17259", "desulfo-Glucosinolate"),
    "get/cpd:C17260": _generic("C17260", "Glucosinolate"),
    "get/cpd:C17261": _generic("C17261", "Thiohydroximic acid"),
    "get/cpd:C23231": _generic("C23231", "Aldoxime"),
}

TRAIT = "Aliphatic_Glucosinolate_Content"
GSL_NODES = {TRAIT: "P", "Thiohydroximates": "M", "Desulfoglucosinolates": "M", "UGT74B1": "G",
             "SOT17": "G", "CYP79F1": "G", "CYP79B2": "G", "Aliphatic_Aldoximes": "M",
             "MYB28": "G", "Jasmonate": "H"}
GSL_EDGES = [
    ("G001", "UGT74B1", "Desulfoglucosinolates", 1, True),        # class target, 1 step
    ("G002", "SOT17", TRAIT, 1, True),                            # into the trait
    ("G003", "Desulfoglucosinolates", TRAIT, 1, True),            # into the trait
    ("G004", "CYP79B2", "Aliphatic_Aldoximes", 1, True),          # sister branch, qualifier
    ("G005", "CYP79F1", "Aliphatic_Aldoximes", 1, True),
    ("G006", "MYB28", TRAIT, 1, True),                            # regulator: no reaction
    ("G007", "Jasmonate", TRAIT, 1, True),                        # hormone source: out of scope
    ("G008", "Thiohydroximates", "Desulfoglucosinolates", 1, True),
]


_SAME = object()


def _gsl_net(tmp_path, phenotype="Aliphatic Glucosinolate Content", trait=TRAIT,
             phenotype_node=_SAME, edges=GSL_EDGES):
    """``trait`` renames the trait node; ``phenotype_node=None`` leaves the key out."""
    net = tmp_path / "Gsl"
    (net / "data").mkdir(parents=True)
    meta = {"species": "Arabidopsis thaliana"}
    if phenotype_node is not None:
        meta["phenotype_node"] = trait if phenotype_node is _SAME else phenotype_node
    if phenotype is not None:
        meta["phenotype"] = phenotype
    nodes = {(trait if n == TRAIT else n): ty for n, ty in GSL_NODES.items()}
    edges = [(e, s, trait if t == TRAIT else t, x, u) for e, s, t, x, u in edges]
    curated = [{"eid": e, "s": s, "t": t, "x": x, "d": "10.1000/a", "qt": "q", "v": "q"}
               for e, s, t, x, _ in edges]
    light_io.dump_slim(str(net / "data" / "curated_edges.json"),
                       {"metadata": meta, "nodes": nodes, "fn": {}, "edges": curated},
                       "curated_edges")
    light_io.dump_slim(str(net / "data" / "perturbation_dataset.json"),
                       {"metadata": meta, "perturbations": []}, "perturbation_dataset")
    evidence = {"metadata": {"species": "Arabidopsis thaliana", "method": "reader",
                             "status_meaning": {}},
                "summary": {"edges": {}, "perturbations": {}, "grounded": 0, "claims": 0},
                "papers": {}, "edges": [_row(*e) for e in edges], "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(evidence, indent=2))
    return net


GSL_PREP_KEGG = {**GSL_KEGG,   # SYNTHETIC list/ko and NCBI id lines, as in test_kegg_prepare
                 "list/ko": "K11820\tUGT74B1; N-hydroxythioamide S-beta-glucosyltransferase",
                 "conv/ath/ncbi-geneid": "ncbi-geneid:839235\tath:AT1G24100"}

GSL_PICKS = {"UGT74B1": "ath:AT1G24100", "SOT17": "ath:AT1G18590", "CYP79F1": "ath:AT1G16410",
             "CYP79B2": "ath:AT4G39950", "MYB28": "ath:AT5G61420",
             "Thiohydroximates": "cpd:C17261", "Desulfoglucosinolates": "cpd:C17259",
             "Aliphatic_Aldoximes": "cpd:C23231", TRAIT: "cpd:C17260"}
GSL_BROADER = ("Aliphatic_Aldoximes", TRAIT)


def _gsl_ground(tmp_path, trait=TRAIT, **kwargs):
    """The glucosinolate network grounded with ``GSL_PICKS`` (the trait's pick under its node
    id ``trait``) and the picks of ``GSL_BROADER`` marked broader."""
    net = _gsl_net(tmp_path, trait=trait, **kwargs)
    _prepare(tmp_path, net, GSL_PREP_KEGG)
    picks = {(trait if n == TRAIT else n): p for n, p in GSL_PICKS.items()}
    for node, entry in _prepared(net)["nodes"].items():
        assert picks[node] in [c["id"] for c in entry["candidates"]], node
    _answer(net, picks, broader={trait if n == TRAIT else n for n in GSL_BROADER})
    _, summary = _haiku(tmp_path, net, GSL_PREP_KEGG)
    return net, _rows(net), summary


def test_class_edge_rescued(tmp_path):
    _, rows, summary = _gsl_ground(tmp_path)
    rec = rows["G001"]
    assert rec["verification"] == "database" and "R08687" in rec["kegg"]["reactions"]
    assert rec["kegg"]["compound_route"]["target"] == "pick_class"
    assert rec["kegg"]["trait_as_compound"] is False and rec["kegg"]["qualifier_dropped"] == []
    assert rows["G008"]["verification"] == "database"
    assert rows["G008"]["kegg"]["compound_route"] == {"source": "pick_class",
                                                      "target": "pick_class"}
    # ends: G001 1, G002 1, G003 2, G004 1, G005 1, G008 2
    assert summary["rescued_by_compound_route"]["pick_class"] == 8


def test_edge_into_trait_rescued(tmp_path):
    _, rows, summary = _gsl_ground(tmp_path)
    for eid in ("G002", "G003"):
        rec = rows[eid]
        assert rec["verification"] == "database", eid
        assert "R08688" in rec["kegg"]["reactions"]
        assert rec["kegg"]["trait_as_compound"] and rec["kegg"]["qualifier_dropped"] == ["target"]
        assert rec["kegg"]["compound_route"]["target"] == "pick_class"
    assert summary["rescued_into_trait"] == 2
    assert summary["trait_compound"] == {"wording": TRAIT, "ids": ["C17260"],
                                         "via": "pick_class"}


def test_sister_branch_enzyme_tagged(tmp_path):
    _, rows, summary = _gsl_ground(tmp_path)
    for eid in ("G004", "G005"):
        rec = rows[eid]
        assert rec["verification"] == "database" and rec["kegg"]["reactions"] == ["R08684"]
        assert rec["kegg"]["qualifier_dropped"] == ["target"]
    assert summary["rescued_qualifier_dropped"] == 4      # G002, G003, G004, G005


def test_regulator_into_trait_not_rescued(tmp_path):
    _, rows, _ = _gsl_ground(tmp_path)
    rec = rows["G006"]
    assert rec["verification"] == "ungrounded"
    assert rec["kegg"]["reason"] == "no matching reaction"


def test_hormone_into_trait_out_of_scope(tmp_path):
    _, rows, summary = _gsl_ground(tmp_path)
    assert "kegg" not in rows["G007"]
    assert summary["checked"] == 7                       # every edge but G007


def test_trait_wording_reads_the_node_id_first(tmp_path):
    for phenotype in (None, "Glucosinolate Profile"):
        _, rows, summary = _gsl_ground(tmp_path / str(phenotype), phenotype=phenotype)
        assert summary["trait_compound"]["ids"] == ["C17260"]
        assert summary["trait_compound"]["wording"] == TRAIT
        assert rows["G002"]["verification"] == "database"


def test_trait_wording_phenotype_in_species(tmp_path):
    # Real metadata read "<Trait> in <Species>"
    _, rows, summary = _gsl_ground(
        tmp_path, phenotype="Aliphatic Glucosinolate Content in Arabidopsis")
    assert rows["G002"]["verification"] == "database"
    assert rows["G003"]["verification"] == "database"
    assert summary["rescued_into_trait"] == 2


def test_trait_wording_falls_back_to_phenotype(tmp_path):
    # the node id names no compound amount: the phenotype wording decides
    _, rows, summary = _gsl_ground(
        tmp_path, trait="GSL", phenotype="Aliphatic Glucosinolate Content in Arabidopsis")
    assert summary["trait_compound"] == {
        "wording": "Aliphatic Glucosinolate Content in Arabidopsis", "ids": ["C17260"],
        "via": "pick_class"}
    assert rows["G002"]["verification"] == "database"
    assert rows["G002"]["kegg"]["trait_as_compound"] is True


def test_trait_without_phenotype_node_uses_phenotype(tmp_path):
    # no phenotype_node in the metadata: the one PHENOTYPE node is the trait
    _, rows, summary = _gsl_ground(
        tmp_path, trait="GSL", phenotype_node=None,
        phenotype="Aliphatic Glucosinolate Content in Arabidopsis")
    assert summary["trait_compound"]["wording"] == \
        "Aliphatic Glucosinolate Content in Arabidopsis"
    assert summary["rescued_into_trait"] == 2


def test_non_compound_trait_returns_before_the_graph(tmp_path, monkeypatch):
    def no_graph(*args, **kwargs):
        raise AssertionError("species graph built for a non-compound trait")

    monkeypatch.setattr(kg, "build_species_graph", no_graph)
    into_trait = [e for e in GSL_EDGES if e[2] == TRAIT]
    _, rows, summary = _gsl_ground(tmp_path, trait="Stay_Green", phenotype="Stay Green",
                                   edges=into_trait)
    assert summary["checked"] == 0 and summary["trait_compound"] is None
    assert all("kegg" not in r for r in rows.values())


def test_no_measure_word_no_trait_route(tmp_path):
    _, rows, summary = _gsl_ground(tmp_path, trait="Stay_Green", phenotype="Stay Green")
    assert summary["trait_compound"] is None
    for eid in ("G002", "G003", "G006", "G007"):
        assert rows[eid]["verification"] == "ungrounded" and "kegg" not in rows[eid], eid
    assert summary["rescued_into_trait"] == 0
    assert rows["G001"]["verification"] == "database"    # class picks still apply


def test_class_and_trait_rescue_idempotent(tmp_path):
    net, _, _ = _gsl_ground(tmp_path)
    first = _bytes(net)
    _haiku(tmp_path, net, GSL_PREP_KEGG)
    assert _bytes(net) == first


def test_reason_text_names_class_and_qualifier(tmp_path):
    _, rows, _ = _gsl_ground(tmp_path)
    rec = rows["G004"]
    assert rec["verification_reason"] == \
        "KEGG ath: R08684 (1 step); KEGG class compound; qualifier dropped"
    assert "qualifier dropped" not in rows["G001"]["verification_reason"]
    assert "KEGG class compound" in rows["G001"]["verification_reason"]


def test_flags_cleared_for_class_and_trait_rescues(tmp_path):
    net, _, _ = _gsl_ground(tmp_path)
    flags = _flags(net)
    assert flags["G001"] is None and flags["G002"] is None
    assert flags["G006"] == "q" and flags["G007"] == "q"


# ------------------------------------------------------------------ the Haiku resolver

def test_haiku_rescues_dfr_edge_with_pick_reason_and_candidates(tmp_path, capsys):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    code, summary = _haiku(tmp_path, net)
    assert code == 0
    rows = _rows(net)
    row = rows["E001"]
    assert row["verification"] == "database"
    assert row["verification_reason"] == "KEGG ath: R03123 (1 step)"
    k = row["kegg"]
    assert k["genes"] == [DFR] and k["genome"] == "ath" and "borrowed_genome" not in k
    src, tgt = k["resolver"]["source"], k["resolver"]["target"]
    assert src["pick"] == DFR and src["reason"] == "r DFR" and src["confidence"] == "clear"
    assert len(src["candidates"]) == 2
    assert all(set(c) == {"id", "label", "description", "sources"} for c in src["candidates"])
    assert tgt["pick"] == "cpd:C03648"
    assert k["gene_route"] == "pick_gene" and k["compound_route"] == {"target": "pick_compound"}
    # an unrescued in-scope row carries the resolver record too
    assert rows["E004"]["kegg"]["reason"] == "no matching reaction"
    assert rows["E004"]["kegg"]["resolver"]["source"]["pick"] == FLS1
    # into the trait, which has no candidates: the reason, not a silent drop
    assert rows["E003"]["kegg"] == {
        "reason": "trait resolver: no candidates",
        "resolver": {"target": {"pick": None, "reason": "resolver: no candidates",
                                "confidence": None, "candidates": []}}}
    assert rows["E003"]["verification"] == "ungrounded"
    assert k["foreign_gene"] is False
    assert _flags(net)["E001"] is None
    assert summary["genome"] == "ath" and summary["borrowed_level"] is None
    assert summary["resolver_picks"] == {"clear": 4, "probable": 0, "none": 0}
    assert summary["rescued"] == 1 and summary["rescued_borrowed"] == 0
    cached = load_picks(str(tmp_path / "kegg_cache"))
    assert len(cached) == 4
    rec = next(r for r in cached.values() if r["node"] == "DFR")
    assert rec["pick"] == DFR and rec["broader"] is False and len(rec["candidates"]) == 2
    assert rec["genome"] == "ath" and rec["key"] == _prepared(net)["nodes"]["DFR"]["key"]
    from kegg.picks import RESOLVER_VERSION
    assert rec["resolver_version"] == RESOLVER_VERSION
    out = capsys.readouterr().out
    assert "KEGG genome ath" in out and "picks clear 4" in out


def test_haiku_out_of_list_pick_retries_then_finalises(tmp_path, capsys):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, {**DFR_PICKS, "DFR": "ath:AT9G99999"})     # not in DFR's candidates
    before = _bytes(net)
    code, _ = _haiku(tmp_path, net)
    assert code == 3 and _bytes(net) == before
    retry = json.loads((_batches(net) / "retry_01.json").read_text())
    assert [it["node"] for it in retry["items"]] == ["DFR"]   # never the trait (no candidates)
    assert retry["genome"] == "ath" and len(retry["items"][0]["candidates"]) == 2
    assert capsys.readouterr().out.splitlines()[-1] == \
        f"retry ({_batches(net) / 'retry_01.json'})"
    # --finalise: the node stays unresolved
    code, summary = _haiku(tmp_path, net, finalise=True)
    assert code == 0
    row = _rows(net)["E001"]
    assert row["verification"] == "ungrounded"
    assert row["kegg"]["reason"] == "resolver: no pick"
    assert row["kegg"]["resolver"]["source"]["pick"] is None
    assert summary["rescued"] == 0
    # the retry answered: read like a batch, the edge is rescued
    _answer(net, {"DFR": DFR}, tag_prefix="retry_")
    code, _ = _haiku(tmp_path, net)
    assert code == 0 and _rows(net)["E001"]["verification"] == "database"


def test_haiku_none_pick_unresolved(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, {**DFR_PICKS, "DFR": "none"})
    code, summary = _haiku(tmp_path, net)
    assert code == 0
    k = _rows(net)["E001"]["kegg"]
    assert k["reason"] == "resolver: none" and k["resolver"]["source"]["pick"] == "none"
    assert summary["resolver_picks"] == {"clear": 3, "probable": 0, "none": 1}


def test_haiku_ko_pick_expands_to_every_gene_in_the_ko(tmp_path, monkeypatch):
    kegg = {**KEGG, "link/ko/ath": KEGG["link/ko/ath"] + "\nath:AT9G00001\tko:K13082"}
    seen = {}
    real = kg.match_edge

    def spy(src_type, tgt_type, sign, src, tgt, graph, *a, **k):
        seen.setdefault((src_type, tgt_type, sign), set()).update(src.ids)
        return real(src_type, tgt_type, sign, src, tgt, graph, *a, **k)

    monkeypatch.setattr(kg, "match_edge", spy)
    net = _net(tmp_path)
    _prepare(tmp_path, net, kegg)
    _answer(net, {**DFR_PICKS, "DFR": "ko:K13082"})
    code, _ = _haiku(tmp_path, net, kegg)
    assert code == 0
    assert {DFR, "ath:AT9G00001"} <= seen[("G", "M", 1)]
    k = _rows(net)["E001"]["kegg"]
    assert _rows(net)["E001"]["verification"] == "database"
    assert k["gene_route"] == "pick_ko" and k["resolver"]["source"]["pick"] == "ko:K13082"


def test_haiku_borrowed_genome_tagged(tmp_path, capsys):
    # SYNTHETIC: "Arabidopsis suecica" has no KEGG genome; its genus relative ath is borrowed
    kegg = {**KEGG, "find/genome/Arabidopsis+suecica": "\n",
            "get/br:br08610": BR08610_ARABIDOPSIS}
    net = _net(tmp_path, species="Arabidopsis suecica")
    _prepare(tmp_path, net, kegg)
    assert _prepared(net)["genome"] == {"code": "ath", "level": "genus",
                                        "relative": "Arabidopsis thaliana"}
    _answer(net, DFR_PICKS)
    code, summary = _haiku(tmp_path, net, kegg)
    assert code == 0
    k = _rows(net)["E001"]["kegg"]
    assert _rows(net)["E001"]["verification"] == "database"
    assert k["genome"] == "ath" and k["organism"] == "ath"
    assert k["borrowed_genome"] == {"code": "ath", "level": "genus"}
    assert _rows(net)["E004"]["kegg"]["borrowed_genome"] == {"code": "ath", "level": "genus"}
    assert summary["borrowed_level"] == "genus" and summary["rescued_borrowed"] == 1
    assert "genus: Arabidopsis thaliana" in capsys.readouterr().out


def test_haiku_rerun_with_every_pick_cached_is_idempotent(tmp_path, capsys):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    assert _haiku(tmp_path, net)[0] == 0
    first = _bytes(net)
    _prepare(tmp_path, net)                                  # every pick cached: no batch
    assert not list(_batches(net).glob("batch_*.json"))
    lines = len((tmp_path / "kegg_cache" / "resolver_picks.jsonl").read_text().splitlines())
    assert _haiku(tmp_path, net)[0] == 0
    assert _bytes(net) == first
    assert len((tmp_path / "kegg_cache" / "resolver_picks.jsonl").read_text()
               .splitlines()) == lines                       # nothing appended again


def test_haiku_cached_pick_outside_the_current_candidates_retried(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    key = _prepared(net)["nodes"]["DFR"]["key"]
    append_picks(str(tmp_path / "kegg_cache"), [
        {"key": key, "genome": "ath", "node": "DFR", "full_name": "dihydroflavonol 4-reductase",
         "node_type": "gene", "candidates": _prepared(net)["nodes"]["DFR"]["candidates"],
         "pick": "ath:AT1G00001", "reason": "old", "confidence": "clear", "broader": False}])
    _prepare(tmp_path, net)                                  # DFR now counts as cached
    assert _prepared(net)["nodes"]["DFR"]["cached"] is True
    _answer(net, DFR_PICKS)
    code, _ = _haiku(tmp_path, net)
    assert code == 3
    retry = json.loads((_batches(net) / "retry_01.json").read_text())
    assert [it["node"] for it in retry["items"]] == ["DFR"]


def test_haiku_stale_prepare_files_never_applied(tmp_path, capsys):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    # an out file for a batch prepared.json does not list is ignored
    (_batches(net) / "batch_01.out.json").rename(_batches(net) / "batch_09.out.json")
    before = _bytes(net)
    assert _haiku(tmp_path, net)[0] == 3 and _bytes(net) == before
    assert load_picks(str(tmp_path / "kegg_cache")) == {}
    # a prepared.json for another genome (KEGG down during prepare, network moved on)
    prepared = _prepared(net)
    prepared["genome"] = {"code": "aly", "level": "own", "relative": ""}
    (_batches(net) / "prepared.json").write_text(json.dumps(prepared))
    (_batches(net) / "batch_09.out.json").rename(_batches(net) / "batch_01.out.json")
    capsys.readouterr()
    code, _ = _haiku(tmp_path, net, finalise=True)
    assert code == 0 and _bytes(net) == before
    assert "run kegg_prepare.py" in capsys.readouterr().out
    assert load_picks(str(tmp_path / "kegg_cache")) == {}


def test_haiku_no_genome_own_or_relative_changes_nothing(tmp_path, capsys, monkeypatch):
    net = _net(tmp_path)
    monkeypatch.setattr(kg, "choose_genome", lambda *a, **k: GenomeChoice(None, "none", ""))
    before = _bytes(net)
    code, summary = _haiku(tmp_path, net)
    assert code == 0 and _bytes(net) == before
    assert "no KEGG genome (own or relative)" in capsys.readouterr().out



def test_haiku_broader_pick_marks_qualifier_dropped(tmp_path):
    net = _gsl_net(tmp_path, edges=list(GSL_EDGES) + [("G009", "CYP79F1", "Jasmonate", 1, True)])
    _prepare(tmp_path, net, GSL_PREP_KEGG)
    nodes = _prepared(net)["nodes"]
    picks = {"UGT74B1": "ath:AT1G24100", "SOT17": "ath:AT1G18590", "CYP79F1": "ath:AT1G16410",
             "CYP79B2": "ath:AT4G39950", "MYB28": "ath:AT5G61420",
             "Thiohydroximates": "cpd:C17261", "Desulfoglucosinolates": "cpd:C17259",
             "Aliphatic_Aldoximes": "cpd:C23231", TRAIT: "cpd:C17260"}
    for node, pick in picks.items():
        assert pick in [c["id"] for c in nodes[node]["candidates"]], node
    _answer(net, picks, broader={"Aliphatic_Aldoximes", TRAIT})
    code, summary = _haiku(tmp_path, net, GSL_PREP_KEGG)
    assert code == 0
    rows = _rows(net)
    assert rows["G005"]["verification"] == "database"
    assert rows["G005"]["kegg"]["qualifier_dropped"] == ["target"]
    assert rows["G005"]["verification_reason"].endswith("KEGG class compound; qualifier dropped")
    assert rows["G002"]["kegg"]["trait_as_compound"] is True
    assert rows["G002"]["kegg"]["qualifier_dropped"] == ["target"]
    assert rows["G001"]["kegg"]["qualifier_dropped"] == []
    assert rows["G007"].get("kegg") is None                     # hormone source: out of scope
    assert summary["rescued_qualifier_dropped"] == 4
    assert summary["trait_compound"]["ids"] == ["C17260"]
    assert rows["G009"]["kegg"]["resolver"] == {
        "source": rows["G005"]["kegg"]["resolver"]["source"], "target": "hormone_table"}


# ------------------------------------------------------------------ fix round 1

def test_haiku_foreign_ko_pick_tagged_foreign(tmp_path):
    # GmDFR1 is a soybean gene: the rules hit is foreign, listed as the shared KO K13082
    net = _net(tmp_path, extra_edges=[("E007", "GmDFR1", "Leucopelargonidin", 1, True)])
    _prepare(tmp_path, net)
    cands = _prepared(net)["nodes"]["GmDFR1"]["candidates"]
    ko = next(c for c in cands if c["id"] == "ko:K13082")
    assert "rules_foreign:gmx" in ko["sources"]
    _answer(net, {**DFR_PICKS, "GmDFR1": "ko:K13082"})
    code, summary = _haiku(tmp_path, net)
    assert code == 0
    rows = _rows(net)
    k = rows["E007"]["kegg"]
    assert rows["E007"]["verification"] == "database"
    assert k["foreign_gene"] is True and k["foreign_organism"] == "gmx"
    assert k["foreign_ko"] == "ko:K13082" and k["foreign_genes"] == []
    assert rows["E001"]["kegg"]["foreign_gene"] is False
    assert summary["rescued_foreign"] == 1


def test_haiku_cached_none_from_another_candidate_list_asked_again(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    key = _prepared(net)["nodes"]["DFR"]["key"]
    append_picks(str(tmp_path / "kegg_cache"), [
        {"key": key, "genome": "ath", "node": "DFR", "full_name": "dihydroflavonol 4-reductase",
         "node_type": "gene", "candidates": [{"id": DFR}], "pick": "none", "reason": "old",
         "confidence": "none", "broader": False}])             # made from a shorter list
    _prepare(tmp_path, net)
    entry = _prepared(net)["nodes"]["DFR"]
    assert entry["cached"] is False and entry["batch"] == "batch_01"   # re-batched
    _answer(net, {n: p for n, p in DFR_PICKS.items() if n != "DFR"})  # DFR left unanswered
    code, _ = _haiku(tmp_path, net, finalise=True)
    assert code == 0
    k = _rows(net)["E001"]["kegg"]
    assert k["reason"] == "resolver: no pick"                  # not the stale "none"
    assert k["resolver"]["source"]["pick"] is None


def test_haiku_one_retry_only(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, {**DFR_PICKS, "DFR": "ath:AT9G99999"})
    assert _haiku(tmp_path, net)[0] == 3
    _answer(net, {"DFR": "ath:AT9G99998"}, tag_prefix="retry_")   # the retry fails too
    code, _ = _haiku(tmp_path, net)                            # no --finalise
    assert code == 0
    assert not (_batches(net) / "retry_02.json").exists()
    assert _rows(net)["E001"]["kegg"]["reason"] == "resolver: no pick"


def test_haiku_unknown_confidence_stored_as_probable(tmp_path):
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS, confidence="high")
    code, summary = _haiku(tmp_path, net)
    assert code == 0
    cached = load_picks(str(tmp_path / "kegg_cache"))
    assert {r["confidence"] for r in cached.values()} == {"probable"}
    assert summary["resolver_picks"] == {"clear": 0, "probable": 4, "none": 0}
    assert _rows(net)["E001"]["kegg"]["resolver"]["source"]["confidence"] == "probable"


def test_haiku_refinement_edge_after_an_empty_step16_prepare_rescued(tmp_path, capsys):
    """REFINEMENT rule 8: Step 1.6 had nothing in scope (prepared.json genome null); an edge
    added later is grounded by prepare, the filled .out.json, then ground --finalise."""
    net = _net(tmp_path, rows=[_row("E002", "Dihydrokaempferol", "Leucopelargonidin", 1, False)])
    _prepare(tmp_path, net)
    assert _prepared(net)["genome"] is None and _prepared(net)["nodes"] == {}
    evidence = _evidence(net)                    # the refinement agent's edge, checked: ungrounded
    evidence["edges"].append(_row("E001", "DFR", "Leucopelargonidin", 1, True))
    (net / "data" / "evidence.json").write_text(json.dumps(evidence, indent=2))
    # ground without prepare (the old rule 8): the empty prepared.json changes nothing
    before = _bytes(net)
    assert _haiku(tmp_path, net, finalise=True)[0] == 0 and _bytes(net) == before
    # prepare rewrites prepared.json for the new edge; the agent fills the batch; then ground
    _prepare(tmp_path, net)
    assert _prepared(net)["genome"]["code"] == "ath"
    assert set(_prepared(net)["nodes"]) == {"DFR", "Leucopelargonidin"}
    _answer(net, DFR_PICKS)
    code, _ = _haiku(tmp_path, net, finalise=True)
    assert code == 0
    assert _rows(net)["E001"]["verification"] == "database"
    assert _rows(net)["E001"]["kegg"]["resolver"]["source"]["pick"] == DFR


def test_haiku_prepared_with_another_resolver_version_not_applied(tmp_path, monkeypatch):
    import kegg.picks as picks
    net = _net(tmp_path)
    _prepare(tmp_path, net)
    _answer(net, DFR_PICKS)
    monkeypatch.setattr(picks, "RESOLVER_VERSION", "deadbeef")   # agent changed after prepare
    code, _ = _haiku(tmp_path, net, finalise=True)
    assert code == 0
    assert load_picks(str(tmp_path / "kegg_cache")) == {}       # no answer stored under it
    k = _rows(net)["E001"]["kegg"]
    assert _rows(net)["E001"]["verification"] == "ungrounded"
    assert k["resolver"]["source"]["reason"] == kg.NOT_PREPARED
