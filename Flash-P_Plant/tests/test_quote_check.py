"""Step 1 quote check — the sentence the literature reviewer saw, looked up in the cited
paper (Plan 3 option 2). Offline: papers come from a seeded cache and resolve_claim is
stubbed, so no request is ever made."""
import json

import pytest

import light_io
import verify_evidence as ve
from provenance import Config, Store
from provenance.litapi import PaperRecord
from provenance.quote import (ABSENT, FOUND, UNVERIFIABLE, check_quote,
                              check_quote_on_record, split_fragments)
from provenance.resolve import Resolution
from provenance.sentence import Support

ABSTRACT = ("Shoot branching is controlled by strigolactones. Pea rms1 mutants show "
            "increased branching and reduced strigolactone levels. BRC1 acts downstream.")
FULLTEXT = ("## Introduction\nBranching has been studied for decades.\n"
            "## Results\nPsBRC1 transcript abundance was strongly reduced in rms1 buds "
            "compared with wild type.")


# ---------------------------------------------------------------------------
# check_quote: the text-level decision
# ---------------------------------------------------------------------------
def test_verbatim_quote_in_abstract_is_found_with_exact_source_text():
    r = check_quote("Pea rms1 mutants show increased branching", ABSTRACT, "", sign=1)
    assert r.outcome == FOUND
    assert r.locator == "abstract"
    assert r.text == "Pea rms1 mutants show increased branching"
    assert r.direction_ok is True


def test_typographic_variants_still_match():
    # case, curly quotes, en dash, doubled whitespace — typography only
    abstract = "The rms1–rms2 double mutant didn’t  branch."
    r = check_quote("the RMS1-rms2 double mutant didn't branch", abstract, "", sign=0)
    assert r.outcome == FOUND
    assert r.text == "The rms1–rms2 double mutant didn’t  branch"   # the source's own characters



# Two verbatim misses found in the Plan 4 quote pilot. Both are typography, not wording.
def test_quote_final_full_stop_matches_a_sentence_that_continues():
    # the reviewer ends the quote where the paper's sentence carries on after a comma
    ft = ("## Results\nEMSA showed that NOR could specifically bind to the NAC binding "
          "sites of the carotenoid genes promoters (PDS, PSY1), while CNR enhanced it.")
    r = check_quote("NOR could specifically bind to the NAC binding sites of the "
                    "carotenoid genes promoters (PDS, PSY1).", "", ft, sign=0)
    assert r.outcome == FOUND
    assert r.text == ("NOR could specifically bind to the NAC binding sites of the "
                      "carotenoid genes promoters (PDS, PSY1)")


def test_inline_citation_numbers_in_the_paper_do_not_block_a_match():
    ft = ("## Introduction\nNull mutations in the CYC-B gene stimulate lycopene "
          "accumulation in fruits of old-gold (Bog) [5, 6] and old-gold-crimson (ogc) "
          "mutants of tomato [4]. SlAP2a repression reduced lycopene via elevated "
          "CYC-B expression [42].")
    r = check_quote("Null mutations in the CYC-B gene stimulate lycopene accumulation in "
                    "fruits of old-gold (Bog) and old-gold-crimson (ogc) mutants of tomato.",
                    "", ft, sign=1)
    assert r.outcome == FOUND
    # the stored text is the paper's own characters, citation included, so the Studio
    # highlighter still finds it
    assert r.text == ("Null mutations in the CYC-B gene stimulate lycopene accumulation in "
                      "fruits of old-gold (Bog) [5, 6] and old-gold-crimson (ogc) mutants "
                      "of tomato [4].")
    assert r.text in ft
    r = check_quote("SlAP2a repression reduced lycopene via elevated CYC-B expression.",
                    "", ft, sign=-1)
    assert r.outcome == FOUND


def test_citation_and_punctuation_tolerance_never_admits_changed_wording():
    ft = "## Results\nSlAP2a repression reduced lycopene [42], while CYC-B rose [7-9]."
    for q in ("SlAP2a repression increased lycopene.",          # direction word changed
              "SlAP2a repression reduced lycopene strongly.",   # word added
              "SlAP2a repression reduced [42], while CYC-B rose"):  # word next to a citation dropped
        assert check_quote(q, "", ft, sign=0).outcome == ABSENT, q



# Further typography found while checking the Plan 4 misses (HTML in abstracts, glued
# superscript citations, author-year and figure citations) and one false-match hazard
# (Greek letters and comparison signs used to be deleted by the ASCII fold).
def test_inline_html_in_an_abstract_does_not_block_a_match():
    abstract = "The <i>sgr1</i> mutant retained chlorophyll in the dark."
    r = check_quote("The sgr1 mutant retained chlorophyll in the dark.", abstract, "", sign=0)
    assert r.outcome == FOUND
    assert r.text == "The <i>sgr1</i> mutant retained chlorophyll in the dark."


def test_greek_letters_and_signs_are_kept_distinct():
    ft = ("## Results\nLoss of VTE4 increased \u03b3-tocopherol content in seeds held at "
          "\u226530 \u00b0C with 10 \u00b5M ABA.")
    assert check_quote("Loss of VTE4 increased \u03b3-tocopherol content in seeds", "", ft).outcome == FOUND
    assert check_quote("Loss of VTE4 increased gamma-tocopherol content in seeds", "", ft).outcome == FOUND
    assert check_quote("Loss of VTE4 increased \u03b1-tocopherol content in seeds", "", ft).outcome == ABSENT
    assert check_quote("seeds held at \u226430 \u00b0C with 10", "", ft).outcome == ABSENT
    # micro sign and Greek mu are the same unit
    assert check_quote("held at \u226530 \u00b0C with 10 \u03bcM ABA", "", ft).outcome == FOUND


def test_glued_superscript_citation_lists_in_the_paper_are_forgiven():
    ft = ("## Introduction\nMADS-box genes regulate fruit development and ripening8\u201312. "
          "RIN represses more strongly than null mutations4,5, as shown before.")
    r = check_quote("MADS-box genes regulate fruit development and ripening.", "", ft)
    assert r.outcome == FOUND
    assert r.text == "MADS-box genes regulate fruit development and ripening8\u201312."
    assert check_quote("RIN represses more strongly than null mutations, as shown before",
                       "", ft).outcome == FOUND


def test_digits_that_may_be_a_gene_name_are_never_dropped():
    ft = "## Results\nPIN3,4 regulate auxin transport, and ARF2 represses senescence."
    assert check_quote("PIN1,2 regulate auxin transport", "", ft).outcome == ABSENT
    assert check_quote("and ARF represses senescence.", "", ft).outcome == ABSENT


def test_a_quote_must_start_and_end_on_word_boundaries():
    ft = "## Results\nLoss of PSY1 reduced lycopene in the null mutations tested."
    assert check_quote("Loss of PSY reduced lycopene", "", ft).outcome == ABSENT
    assert check_quote("reduced lycopene in the null mutation", "", ft).outcome == ABSENT
    assert check_quote("oss of PSY1 reduced lycopene", "", ft).outcome == ABSENT
    assert check_quote("Loss of PSY1 reduced lycopene", "", ft).outcome == FOUND


def test_author_year_and_figure_citations_are_forgiven():
    ft = ("## Results\nPIF4 and PIF5 regulate dark-induced senescence (Sakuraba et al., "
          "2014; Song et al., 2014; Zhang and Li, 2015a) downstream of phyB. Lycopene was "
          "reduced in RR fruits (Fig. 5A, Supplementary Table S4) compared to the WT. It "
          "fell (by 40%) in leaves.")
    assert check_quote("PIF4 and PIF5 regulate dark-induced senescence downstream of phyB",
                       "", ft).outcome == FOUND
    assert check_quote("Lycopene was reduced in RR fruits compared to the WT",
                       "", ft).outcome == FOUND
    # a parenthesis that is not a citation is wording
    assert check_quote("compared to the WT. It fell in leaves", "", ft).outcome == ABSENT


def test_ellipsis_joined_fragments_each_found():
    q = "Pea rms1 mutants show increased branching … BRC1 acts downstream"
    assert split_fragments(q) == ["Pea rms1 mutants show increased branching",
                                  "BRC1 acts downstream"]
    r = check_quote(q, ABSTRACT, "", sign=1)
    assert r.outcome == FOUND
    assert r.text == "Pea rms1 mutants show increased branching … BRC1 acts downstream"


def test_three_dot_and_bracketed_ellipsis_split():
    assert split_fragments("strigolactones regulate branching... in pea [...] buds grow") == \
        ["strigolactones regulate branching", "in pea", "buds grow"]


def test_one_missing_fragment_means_not_found():
    q = "Pea rms1 mutants show increased branching … BRC1 is strongly induced by auxin"
    r = check_quote(q, ABSTRACT, "", sign=1)
    assert r.outcome == UNVERIFIABLE


def test_paraphrase_with_full_text_available_is_absent():
    r = check_quote("rms1 mutants branch more than wild-type plants", ABSTRACT, FULLTEXT,
                    sign=1)
    assert r.outcome == ABSENT
    assert r.text == "" and r.locator == ""
    assert r.direction_ok is None


def test_not_in_abstract_and_no_full_text_is_unverifiable():
    r = check_quote("rms1 mutants branch more than wild-type plants", ABSTRACT, "", sign=1)
    assert r.outcome == UNVERIFIABLE
    assert "full text" in r.note


def test_quote_in_full_text_only_reports_its_section():
    r = check_quote("PsBRC1 transcript abundance was strongly reduced in rms1 buds",
                    ABSTRACT, FULLTEXT, sign=-1)
    assert r.outcome == FOUND
    assert r.locator == "full_text:Results"
    assert r.direction_ok is True


def test_direction_check_runs_on_the_found_text():
    q = "PsBRC1 transcript abundance was strongly reduced in rms1 buds"
    assert check_quote(q, ABSTRACT, FULLTEXT, sign=1).direction_ok is False
    assert check_quote(q, ABSTRACT, FULLTEXT, sign=0).direction_ok is True


def test_short_fragments_are_ignored_but_all_short_is_unverifiable():
    # "in pea" (6 chars) proves nothing on its own; the long fragment still decides
    r = check_quote("Pea rms1 mutants show increased branching … in pea", ABSTRACT, "",
                    sign=1)
    assert r.outcome == FOUND
    r = check_quote("rms1 … branching", ABSTRACT, "", sign=1)
    assert r.outcome == UNVERIFIABLE
    assert "too short" in r.note


def test_no_quote_gives_empty_outcome():
    r = check_quote("", ABSTRACT, FULLTEXT, sign=1)
    assert r.outcome == ""
    assert r.direction_ok is None


# ---------------------------------------------------------------------------
# check_quote_on_record: reads the cited paper from the cache
# ---------------------------------------------------------------------------
def _put(store, doi, abstract, fulltext=""):
    rec = PaperRecord.empty(doi)
    rec.update({"title": "stub", "abstract": abstract, "year": 2010})
    store.put(rec)
    if fulltext:
        store.put_fulltext(doi, fulltext)


def test_on_record_uses_cached_full_text(tmp_path):
    with Store(str(tmp_path / "c.db")) as st:
        _put(st, "10.1000/a", ABSTRACT, FULLTEXT)
        r = check_quote_on_record("PsBRC1 transcript abundance was strongly reduced",
                                  "10.1000/a", -1, st, Config(offline=True))
    assert r.outcome == FOUND and r.locator == "full_text:Results"


def test_on_record_unretrieved_paper_is_unverifiable(tmp_path):
    with Store(str(tmp_path / "c.db")) as st:
        r = check_quote_on_record("Pea rms1 mutants show increased branching",
                                  "10.1000/missing", 1, st, Config(offline=True))
    assert r.outcome == UNVERIFIABLE
    assert "not retrieved" in r.note


def test_on_record_no_doi_is_unverifiable(tmp_path):
    with Store(str(tmp_path / "c.db")) as st:
        r = check_quote_on_record("Pea rms1 mutants show increased branching", "", 1, st,
                                  Config(offline=True))
    assert r.outcome == UNVERIFIABLE


# ---------------------------------------------------------------------------
# Light files carry the quote as `qt`
# ---------------------------------------------------------------------------
def test_qt_round_trips_and_empty_qt_is_omitted(tmp_path):
    path = tmp_path / "curated_edges.json"
    data = {"metadata": {"phenotype": "p", "species": "s"},
            "nodes": {"A": "G", "B": "P"},
            "edges": [{"eid": "E001", "s": "A", "t": "B", "x": 1, "d": "10.1000/a",
                       "qt": "A promotes B in pea"},
                      {"eid": "E002", "s": "B", "t": "A", "x": -1, "d": "10.1000/b"}]}
    light_io.dump_slim(str(path), data, "curated_edges")
    raw = json.loads(path.read_text())
    assert raw["edges"][0]["qt"] == "A promotes B in pea"
    assert "qt" not in raw["edges"][1]
    assert light_io.load(str(path))["edges"][0]["quote"] == "A promotes B in pea"

    ppath = tmp_path / "perturbation_dataset.json"
    light_io.dump_slim(str(ppath), {
        "metadata": {"phenotype": "p", "species": "s"},
        "perturbations": [{"id": "T001", "g": "A", "pt": "ko", "ed": "up", "d": "10.1000/a",
                           "qt": "a mutants show more B"}]}, "perturbation_dataset")
    assert json.loads(ppath.read_text())["perturbations"][0]["qt"] == "a mutants show more B"
    assert light_io.load(str(ppath))["perturbations"][0]["quote"] == "a mutants show more B"


# ---------------------------------------------------------------------------
# verify_network: rows, summary, --only-new, --apply
# ---------------------------------------------------------------------------
NET = "Bud_Outgrowth_In_Pea"
RMS1_DOI = "10.1104/pp.109.135475"       # T001 RMS1 knockout, ed up
BRC1_DOI = "10.3389/fpls.2014.00741"     # T014 PsBRC1 overexpression, ed dn
SUBSTITUTE = "10.9999/substituted"


class Stub:
    def __init__(self):
        self.calls = []

    def __call__(self, claim, doi, store, cfg=None, expected_title=""):
        self.calls.append(claim)
        if claim.entity_a == "RMS5":
            return Resolution(doi=SUBSTITUTE, status="substituted", previous_doi=doi,
                              support=Support("stub", "abstract", 0.6, True))
        return Resolution(doi=doi, status="co-mentioned",
                          support=Support("stub", "abstract", 0.7, True))


@pytest.fixture
def stub(monkeypatch):
    s = Stub()
    monkeypatch.setattr(ve, "resolve_claim", s)
    return s


def _seed(path):
    with Store(str(path)) as st:
        _put(st, RMS1_DOI, "Pea rms1 mutants show increased branching.")
        _put(st, BRC1_DOI, "Arabidopsis brc1 mutants showed increased branching.")


def _set_quotes(net, quotes):
    path = net / "data" / "perturbation_dataset.json"
    data = light_io.load(str(path))
    for p in data["perturbations"]:
        if p["test_id"] in quotes:
            p["quote"] = quotes[p["test_id"]]
    path.write_text(json.dumps(data))
    return path


def _t003_gene(net):
    data = light_io.load(str(net / "data" / "perturbation_dataset.json"))
    return next(p["gene"] for p in data["perturbations"] if p["test_id"] == "T003")


def test_verify_network_records_quote_outcomes_and_summary(net_copy, tmp_path, stub):
    net = net_copy(NET)
    cache = tmp_path / "papers.db"
    _seed(cache)
    _set_quotes(net, {"T001": "Pea rms1 mutants show increased branching",
                      "T014": "PsBRC1 overexpression suppressed bud outgrowth"})
    ev = ve.verify_network(str(net), Config(offline=True), quiet=True, cache=str(cache))
    rows = {r["id"]: r for r in ev["perturbations"]}

    assert rows["T001"]["quote"] == "Pea rms1 mutants show increased branching"
    assert rows["T001"]["quote_check"] == FOUND
    assert rows["T001"]["quote_locator"] == "abstract"
    assert rows["T001"]["quote_source_text"] == "Pea rms1 mutants show increased branching"
    assert rows["T001"]["quote_direction_ok"] is True

    assert rows["T014"]["quote_check"] == UNVERIFIABLE
    assert rows["T014"]["quote_direction_ok"] is None

    other = next(r for i, r in rows.items() if i not in ("T001", "T014"))
    assert other["quote"] == "" and other["quote_check"] == ""
    assert all("quote_check" in r for r in ev["edges"])

    qc = ev["summary"]["quote_check"]
    assert qc[FOUND] == 1 and qc[UNVERIFIABLE] == 1 and qc[ABSENT] == 0
    assert qc["no_quote"] == len(ev["edges"]) + len(ev["perturbations"]) - 2
    assert qc["direction_mismatch"] == 0
    on_disk = json.loads((net / "data" / "evidence.json").read_text())
    assert on_disk["summary"]["quote_check"] == qc


def test_only_new_reverifies_a_changed_quote(net_copy, tmp_path, stub):
    net = net_copy(NET)
    cache = tmp_path / "papers.db"
    _seed(cache)
    _set_quotes(net, {"T001": "rms1 mutants branch more than wild type"})
    ve.verify_network(str(net), Config(offline=True), quiet=True, cache=str(cache))

    _set_quotes(net, {"T001": "Pea rms1 mutants show increased branching"})
    stub.calls.clear()
    ev = ve.verify_network(str(net), Config(offline=True), quiet=True, cache=str(cache),
                           only_new=True)
    assert [c.entity_a for c in stub.calls] == ["RMS1"]
    assert {r["id"]: r for r in ev["perturbations"]}["T001"]["quote_check"] == FOUND


def test_only_new_on_rows_without_quote_fields_reverifies_nothing(net_copy, tmp_path, stub):
    net = net_copy(NET)
    cache = tmp_path / "papers.db"
    _seed(cache)
    ve.verify_network(str(net), Config(offline=True), quiet=True, cache=str(cache))
    path = net / "data" / "evidence.json"
    ev = json.loads(path.read_text())
    for r in ev["edges"] + ev["perturbations"]:       # a pre-quote evidence.json
        for k in list(r):
            if k.startswith("quote"):
                del r[k]
    path.write_text(json.dumps(ev))
    stub.calls.clear()
    ev = ve.verify_network(str(net), Config(offline=True), quiet=True, cache=str(cache),
                           only_new=True)
    assert stub.calls == []
    assert all(r["quote_check"] == "" for r in ev["perturbations"])


def test_apply_keeps_the_quote_and_the_cited_doi(net_copy, tmp_path, stub):
    net = net_copy(NET)
    cache = tmp_path / "papers.db"
    _seed(cache)
    path = _set_quotes(net, {"T003": "a sentence from the paper the reviewer cited"})
    assert _t003_gene(net) == "RMS5"
    before = {p["test_id"]: p["doi"] for p in light_io.load(str(path))["perturbations"]}
    ev = ve.verify_network(str(net), Config(offline=True), apply=True, quiet=True,
                           cache=str(cache))
    raw = {p["test_id"]: p for p in light_io.load(str(path))["perturbations"]}
    assert raw["T003"]["doi"] == before["T003"] != SUBSTITUTE
    assert raw["T003"]["quote"] == "a sentence from the paper the reviewer cited"
    # checked against the cited paper, which is not in the cache
    assert {r["id"]: r for r in ev["perturbations"]}["T003"]["quote_check"] == UNVERIFIABLE


def test_exact_truncated_citation_survives_reference_normalization():
    from provenance.quote import check_quote
    quote = "Enzyme A catalyses conversion of the substrate into the product (Smith et al."
    article = "## Results\nEnzyme A catalyses conversion of the substrate into the product (Smith et al., 2020)."
    result = check_quote(quote, "", article)
    assert result.outcome == "found"
    assert result.text == quote
    assert result.locator == "full_text:Results"


def test_full_title_is_distinct_from_abstract():
    from provenance.quote import check_quote
    title = "A transcriptional regulator directs reproductive development in plants"
    result = check_quote(title, "The regulator was characterized in the study.", title=title)
    assert result.outcome == "found"
    assert result.locator == "title"
    assert result.text == title
