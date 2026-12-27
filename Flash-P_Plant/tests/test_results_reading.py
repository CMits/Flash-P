"""Step 1 *Results reading* and *Linking check*.

fetch_results.py cuts the Results section and figure legends out of the open-access papers
Step 1 cites; Haiku results readers list candidate tests from them; results_candidates.py keeps
the candidates whose quote is verbatim and marks those already in the dataset; linking_check.py
lists test genes with no edge to a non-phenotype node and whether a lit_search query named them.
Probe that motivated it: analysis/fulltext_probe/FINDINGS.md (Tiller Number).
"""
import json

import pytest

import fetch_results as fr
import linking_check as lc
import results_candidates as rc
from provenance.store import Store
from schemas import Step1ReportFile

RESEARCH = b"""<article><front><article-meta><title-group><article-title>MOC1 controls tillering</article-title>
</title-group><abstract><p>The moc1 mutant has a single culm.</p></abstract></article-meta></front>
<body><sec><title>Introduction</title><p>Tillering is important.</p></sec>
<sec><title>Results</title><sec><title>moc1 has no tillers</title>
<p>The moc1 mutant had no tillers compared with wild type. <italic>MOC1</italic> is a GRAS protein.</p>
<fig id="f1"><label>Figure 1</label><caption><title>Phenotype of moc1.</title>
<p>moc1 plants form a single culm.</p></caption></fig></sec></sec>
<sec><title>Discussion</title><p>We discuss tillers.</p></sec>
<sec><title>Materials and methods</title><p>Plants were grown.</p></sec></body>
<back><ref-list><ref>Ref 1</ref></ref-list></back></article>"""

LETTER = b"""<article><front><article-meta><title-group><article-title>D53 and tillering</article-title>
</title-group><abstract><p>Short abstract.</p></abstract></article-meta></front>
<body><p>Strigolactones repress tillering.</p><p>The d53 mutant produced more tillers than wild type.</p>
<sec><title>Methods</title><p>Plants were grown.</p></sec></body></article>"""

REVIEW = b"""<article><front><article-meta><title-group><article-title>Branching: a review</article-title>
</title-group></article-meta></front><body><sec><title>Introduction</title><p>Intro.</p></sec>
<sec><title>Strigolactone signalling</title><p>D14 perceives SL.</p></sec>
<sec><title>Conclusions</title><p>More work.</p></sec></body></article>"""


# --------------------------------------------------------------------------- extraction
def test_results_section_and_legends_are_cut_out():
    kind, text, legends = fr.extract(RESEARCH)
    assert kind == "results"
    assert "The moc1 mutant had no tillers compared with wild type." in text
    assert "Tillering is important" not in text and "We discuss" not in text
    assert "Plants were grown" not in text and "Ref 1" not in text
    assert legends == ["Figure 1. Phenotype of moc1. moc1 plants form a single culm."]


def test_a_letter_without_headings_keeps_its_body_without_methods():
    kind, text, _ = fr.extract(LETTER)
    assert kind == "letter"
    assert "The d53 mutant produced more tillers than wild type." in text
    assert "Plants were grown" not in text and "Short abstract" not in text


def test_a_review_is_skipped():
    assert fr.extract(REVIEW)[0] == "review"


# --------------------------------------------------------------------------- fetch_results
def _rec(doi, pmcid):
    from provenance.litapi import PaperRecord
    r = PaperRecord.empty(doi)
    r.update(pmcid=pmcid, title=doi, oa_status="oa" if pmcid else "")
    return r


@pytest.fixture
def net(tmp_path):
    d = tmp_path / "NET" / "data"
    d.mkdir(parents=True)
    meta = {"phenotype_node": "Tiller_Number", "phenotype": "Tiller Number", "species": "Sorghum bicolor"}
    (d / "curated_edges.json").write_text(json.dumps({
        "metadata": meta,
        "nodes": {"MOC1": "GENE", "D53": "GENE", "SbTB1": "GENE", "Strigolactone": "HORMONE",
                  "OsHAK5": "GENE", "Tiller_Number": "PHENOTYPE", "Bud_Outgrowth": "PROCESS"},
        "edges": [{"eid": "E001", "s": "MOC1", "t": "Bud_Outgrowth", "x": 1, "d": "10.1111/aaaa.1"},
                  {"eid": "E002", "s": "Bud_Outgrowth", "t": "Tiller_Number", "x": 1, "d": "10.1111/aaaa.1"},
                  {"eid": "E003", "s": "OsHAK5", "t": "Tiller_Number", "x": 1, "d": "10.1111/cccc.3"},
                  {"eid": "E004", "s": "Strigolactone", "t": "D53", "x": -1, "d": "10.1111/bbbb.2"},
                  {"eid": "E005", "s": "D53", "t": "SbTB1", "x": -1, "d": "10.1111/bbbb.2"},
                  {"eid": "E006", "s": "SbTB1", "t": "Bud_Outgrowth", "x": -1, "d": "10.1111/bbbb.2"}]}))
    (d / "perturbation_dataset.json").write_text(json.dumps({"metadata": meta, "perturbations": [
        {"id": "T001", "g": "MOC1 (moc1)", "pt": "knockout", "ed": "dn", "sp": "Oryza sativa",
         "d": "10.1111/aaaa.1", "qt": "x"},
        {"id": "T002", "g": "OsHAK5", "pt": "knockout", "ed": "dn", "sp": "Oryza sativa",
         "d": "10.1111/cccc.3", "qt": "x"},
        {"id": "T003", "g": "OsFWL4 + Low nitrogen", "pt": "combined", "ed": "up", "sp": "Oryza sativa",
         "d": "10.1111/dddd.4", "qt": "x"},
        {"id": "T004", "g": "TB1 (fc1) + GR24", "pt": "rescue", "ed": "nc", "sp": "Oryza sativa",
         "d": "10.1111/bbbb.2", "qt": "x"},
        {"id": "T005", "g": "NAB1 (MOC1)", "pt": "knockout", "ed": "dn", "sp": "Oryza sativa",
         "d": "10.1111/bbbb.2", "qt": "x"}]}))
    return d.parent


@pytest.fixture
def apis(monkeypatch):
    recs = {"10.1111/aaaa.1": _rec("10.1111/aaaa.1", "PMC1"), "10.1111/bbbb.2": _rec("10.1111/bbbb.2", "PMC2"),
            "10.1111/cccc.3": _rec("10.1111/cccc.3", ""), "10.1111/dddd.4": _rec("10.1111/dddd.4", "PMC4")}
    xml = {
        pmcid: article.replace(b"<article-meta>", f'<article-meta><article-id pub-id-type="doi">{doi}</article-id>'.encode())
        for pmcid, article, doi in [("PMC1", RESEARCH, "10.1111/aaaa.1"),
                                   ("PMC2", LETTER, "10.1111/bbbb.2"),
                                   ("PMC4", REVIEW, "10.1111/dddd.4")]
    }
    monkeypatch.setattr(fr.litapi, "epmc_by_dois", lambda dois, chunk=25: {d: recs[d] for d in dois if d in recs})
    monkeypatch.setattr(fr.litapi, "pmc_oai_fulltext_xml", lambda pmcid, doi: b"")
    monkeypatch.setattr(fr.litapi, "epmc_fulltext_xml", lambda pmcid: xml.get(pmcid, b""))


def test_fetch_writes_results_files_an_index_and_the_cache(net, apis, tmp_path, capsys):
    cache = tmp_path / "papers.db"
    assert fr.main([str(net), "--cache", str(cache)]) == 0
    out_dir = net / "data" / "results_text"
    files = sorted(p.name for p in out_dir.glob("*.txt"))
    assert files == ["10_1111_aaaa_1.txt", "10_1111_bbbb_2.txt"]
    head = (out_dir / "10_1111_aaaa_1.txt").read_text()
    assert head.startswith("DOI: 10.1111/aaaa.1\n") and "## Figure legends" in head
    index = json.loads((out_dir / "_index.json").read_text())
    assert all(row["source"] == "Europe PMC" for row in index if row.get("file"))
    kinds = {r["doi"]: r["kind"] for r in index}
    assert kinds == {"10.1111/aaaa.1": "results", "10.1111/bbbb.2": "letter",
                     "10.1111/cccc.3": "not_open_access", "10.1111/dddd.4": "review"}
    with Store(str(cache)) as st:                 # Step 1.6 reuses it; legends included
        assert "Figure legends" in st.get_fulltext("10.1111/aaaa.1")
    out = capsys.readouterr().out
    assert "batch 1: 10_1111_aaaa_1.txt 10_1111_bbbb_2.txt" in out


def test_fetch_is_idempotent(net, apis, tmp_path, monkeypatch):
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    monkeypatch.setattr(fr.litapi, "epmc_fulltext_xml", lambda pmcid: pytest.fail("refetched"))
    assert fr.main([str(net), "--cache", str(tmp_path / "c.db")]) == 0


# --------------------------------------------------------------------------- candidates
def _candidates(net, slug, tests):
    d = net / "data" / "results_candidates"
    d.mkdir(exist_ok=True)
    source = net / "data" / "results_text" / (slug if slug.endswith(".txt") else slug + ".txt")
    doi = source.read_text().splitlines()[0].removeprefix("DOI:").strip()
    (d / f"{slug}.json").write_text(json.dumps({"doi": doi, "tests": tests}))


def _cand(g, ed, qt, pt="knockout"):
    return {"g": g, "pt": pt, "ed": ed, "inv": False, "sp": "Oryza sativa", "compared_with": "wild type",
            "measured": "tiller number", "qt": qt}


def test_candidates_keep_verbatim_quotes_and_mark_existing_tests(net, apis, tmp_path, capsys):
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    _candidates(net, "10_1111_aaaa_1", [
        _cand("moc1", "dn", "The moc1 mutant had no tillers compared with wild type."),         # = T001
        _cand("MOC1 overexpression", "up", "moc1 plants form a single culm.", "overexpression"),  # legend
        _cand("moc1", "dn", "The moc1 mutant lacked tillers."),                                     # retyped
        _cand("OsSNP allele", "up", "MOC1 is a GRAS protein.", "natural_allele")])
    _candidates(net, "10_1111_bbbb_2", [_cand("d53", "up", "The d53 mutant produced more tillers than wild type.",
                                              "gain_of_function")])
    capsys.readouterr()
    assert rc.main([str(net)]) == 0
    out = capsys.readouterr().out
    table = json.loads((net / "data" / "results_candidates" / "_table.json").read_text())
    status = [(r["id"], r["status"], r.get("existing")) for r in table]
    assert status == [("C001", "kept", None), ("C002", "kept", None), ("C003", "not_verbatim", None),
                      ("C004", "natural_allele", None), ("C005", "kept", None)]
    assert "C001" in out and "possible overlap: T001" in out and "C003" not in out.split("dropped")[0]
    assert table[0]["possible_existing"] == ["T001"]
    assert "dropped 2 (natural_allele 1, not_verbatim 1)" in out


def test_a_paper_without_a_candidates_file_is_reported(net, apis, tmp_path, capsys):
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    _candidates(net, "10_1111_aaaa_1", [])
    capsys.readouterr()
    assert rc.main([str(net)]) == 1
    assert "not read yet: 10_1111_bbbb_2.txt" in capsys.readouterr().out


# --------------------------------------------------------------------------- linking check
def test_linking_check_lists_unlinked_genes_and_whether_they_were_searched(net, capsys):
    assert lc.main([str(net)]) == 1
    out = capsys.readouterr().out
    assert "OsHAK5 (T002): phenotype edge only — searched: no" in out
    assert "OsFWL4 (T003): no curated edge — searched: no" in out
    assert "MOC1" not in out and "TB1" not in out          # linked (TB1 via node SbTB1)
    assert "NAB1" not in out                               # its parenthetical names node MOC1
    assert "Low nitrogen" not in out and "GR24" not in out   # treatments are Step 3's to map
    log = net / "data" / "lit_search_log.jsonl"
    log.write_text(json.dumps({"query": "TITLE_ABS:(HAK5) AND tiller*", "tag": "linking"}) + "\n"
                   + json.dumps({"query": "TITLE_ABS:(OsFWL4)", "tag": "linking"}) + "\n")
    capsys.readouterr()
    assert lc.main([str(net)]) == 0
    assert "searched: yes" in capsys.readouterr().out


# --------------------------------------------------------------------------- report field
def test_step1_report_takes_an_optional_fulltext_block():
    base = {"metadata": {"flash_p_version": "x", "phenotype": "T", "species": "S"},
            "draft": {"edges": 1, "tests": 1}, "discovery_queries": [], "new_genes": []}
    assert Step1ReportFile.model_validate(base).fulltext is None
    rep = Step1ReportFile.model_validate({**base, "fulltext": {"papers": 30, "candidates": 140,
                                                               "accepted": ["T120", "T121"]}})
    assert rep.fulltext.accepted == ["T120", "T121"]
    with pytest.raises(Exception):
        Step1ReportFile.model_validate({**base, "fulltext": {"papers": 1, "candidates": 1, "accepted": ["120"]}})


def test_a_candidates_file_named_after_the_txt_file_is_read(net, apis, tmp_path, capsys):
    """A reader that wrote <name>.txt.json (Grain Size, 2026-10-07) is not sent to read it again."""
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    _candidates(net, "10_1111_aaaa_1", [])
    _candidates(net, "10_1111_bbbb_2.txt", [_cand("d53", "up", "The d53 mutant produced more tillers than wild type.",
                                                  "gain_of_function")])
    capsys.readouterr()
    assert rc.main([str(net)]) == 0
    assert "not read yet" not in capsys.readouterr().out


def test_pmc_oai_validates_exact_article_doi(monkeypatch):
    xml = b"""<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><GetRecord>
    <record><metadata><article><front><article-meta><article-id pub-id-type="doi">
    10.1111/aaaa.1</article-id></article-meta></front><body><sec><title>Results</title>
    <p>Experiment text.</p></sec></body></article></metadata></record></GetRecord></OAI-PMH>"""
    monkeypatch.setattr(fr.litapi, "_fetch", lambda *args, **kwargs: xml)
    assert b"Experiment text." in fr.litapi.pmc_oai_fulltext_xml("PMC123", "10.1111/aaaa.1")
    assert fr.litapi.pmc_oai_fulltext_xml("PMC123", "10.1111/bbbb.2") == b""


def test_fetch_prefers_pmc_oai(monkeypatch):
    monkeypatch.setattr(fr.litapi, "pmc_oai_fulltext_xml", lambda pmcid, doi: RESEARCH)
    monkeypatch.setattr(fr.litapi, "epmc_fulltext_xml", lambda pmcid: pytest.fail("unexpected fallback"))
    assert fr._fetch_one(_rec("10.1111/aaaa.1", "PMC1")) == ("10.1111/aaaa.1", RESEARCH, "PMC OAI-PMH")


def test_fallback_rejects_mismatched_article(monkeypatch):
    wrong = RESEARCH.replace(b"<article-meta>", b'<article-meta><article-id pub-id-type="doi">10.1111/wrong</article-id>')
    monkeypatch.setattr(fr.litapi, "pmc_oai_fulltext_xml", lambda *_: b"")
    monkeypatch.setattr(fr.litapi, "epmc_fulltext_xml", lambda *_: wrong)
    assert fr._fetch_one(_rec("10.1111/aaaa.1", "PMC1")) == ("10.1111/aaaa.1", b"", "")


def test_sectioned_research_article_without_results_heading_is_retained():
    article = REVIEW.replace(b"<article>", b'<article article-type="research-article">')
    kind, text, _ = fr.extract(article)
    assert kind == "letter"
    assert "D14 perceives SL." in text
    assert "More work." not in text


def test_shared_gene_does_not_hide_combined_experiment(net, apis, tmp_path, capsys):
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    _candidates(net, "10_1111_aaaa_1", [
        _cand("MOC1 + OsTB1", "dn", "The moc1 mutant had no tillers compared with wild type.", "double_knockout")])
    _candidates(net, "10_1111_bbbb_2", [])
    assert rc.main([str(net)]) == 0
    row = json.loads((net / "data" / "results_candidates" / "_table.json").read_text())[0]
    assert row["status"] == "kept"
    assert "existing" not in row and row["possible_existing"] == ["T001"]


def test_mismatched_candidate_doi_is_not_read(net, apis, tmp_path):
    fr.main([str(net), "--cache", str(tmp_path / "c.db")])
    _candidates(net, "10_1111_aaaa_1", [])
    _candidates(net, "10_1111_bbbb_2", [])
    path = net / "data" / "results_candidates" / "10_1111_aaaa_1.json"
    path.write_text(json.dumps({"doi": "10.1111/unrelated", "tests": []}))
    assert rc.main([str(net)]) == 1
