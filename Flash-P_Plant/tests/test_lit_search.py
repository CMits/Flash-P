"""lit_search.py — Step 1's literature search: Europe PMC (then PubMed) abstracts.

The headless runs queried these APIs with their own throwaway code, so the queries could not
be traced and each run handled outages its own way. lit_search prints each hit's DOI and its
abstract as numbered sentences (the `qt` is copied from them) and logs every query to
`<NET>/data/lit_search_log.jsonl`.
"""
import json
import subprocess
import sys

import pytest

import lit_search
from provenance.litapi import PaperRecord


def _rec(doi, title, abstract, year=2020):
    r = PaperRecord.empty(doi)
    r.update(title=title, abstract=abstract, year=year, journal="Plant J", source="europepmc")
    return r


HITS = [_rec("10.1111/tpj.0001", "MOC1 controls tillering",
             "Rice tillering is key. The <i>moc1</i> mutant has a single culm and no tillers. "
             "MOC1 encodes a GRAS protein."),
        _rec("10.1111/tpj.0002", "D14 and strigolactone", "d14 mutants produce more tillers than wild type."),
        _rec("", "No DOI here", "A record without a DOI is not citable.")]


@pytest.fixture(autouse=True)
def no_waits(monkeypatch):
    monkeypatch.setattr(lit_search, "RETRY_WAITS", (0.0, 0.0))


def _epmc_with(answers):
    """Europe PMC stub: the canary finds a paper unless ``answers`` says Europe PMC is down;
    ``answers`` is a list, one per call to the real query, of hit lists or "down"."""
    calls = []

    def epmc(query, page_size=8):
        if query == lit_search.CANARY:
            return [] if calls and calls[-1] == "down" else list(HITS[:1])
        calls.append(answers[min(len(calls), len(answers) - 1)])
        return [] if calls[-1] == "down" else list(calls[-1])
    return epmc, calls


@pytest.fixture
def net(tmp_path):
    (tmp_path / "data").mkdir()
    return tmp_path


@pytest.fixture
def apis(monkeypatch):
    calls = []

    def epmc(query, page_size=8):
        calls.append(("epmc", query, page_size))
        return list(HITS)

    def pubmed(query, per_page=8):
        calls.append(("pubmed", query, per_page))
        return [_rec("10.1111/tpj.0003", "From PubMed", "OsTB1 overexpression reduced tiller number.")]

    monkeypatch.setattr(lit_search.litapi, "epmc_search", epmc)
    monkeypatch.setattr(lit_search.litapi, "pubmed_search", pubmed)
    return calls


def _log(net):
    return [json.loads(l) for l in (net / "data" / "lit_search_log.jsonl").read_text().splitlines()]


def test_prints_doi_and_numbered_verbatim_sentences_without_html(net, apis, capsys):
    assert lit_search.main([str(net), "moc1 tiller rice"]) == 0
    out = capsys.readouterr().out
    assert "[1] 10.1111/tpj.0001 (2020, Plant J) MOC1 controls tillering" in out
    assert "  1.2 The moc1 mutant has a single culm and no tillers." in out
    assert "<i>" not in out
    assert "No DOI here" not in out                 # a hit without a DOI cannot be cited
    assert apis == [("epmc", "moc1 tiller rice", 8)]


def test_every_query_is_logged_with_its_hits(net, apis):
    lit_search.main([str(net), "moc1 tiller rice", "--n", "5"])
    lit_search.main([str(net), "d14 tiller"])
    log = _log(net)
    assert [e["query"] for e in log] == ["moc1 tiller rice", "d14 tiller"]
    assert log[0]["source"] == "europepmc" and log[0]["dois"] == ["10.1111/tpj.0001", "10.1111/tpj.0002"]
    assert log[0]["n"] == 5 and "time" in log[0]


def test_pubmed_is_the_fallback_when_europe_pmc_returns_nothing(net, apis, monkeypatch, capsys):
    monkeypatch.setattr(lit_search.litapi, "epmc_search", lambda q, page_size=8: [])
    lit_search.main([str(net), "tb1 tiller"])
    assert "10.1111/tpj.0003" in capsys.readouterr().out
    assert _log(net)[0]["source"] == "pubmed"


def test_source_can_be_chosen(net, apis):
    lit_search.main([str(net), "tb1 tiller", "--source", "pubmed"])
    assert [c[0] for c in apis] == ["pubmed"]


def test_sort_cited_asks_europe_pmc_for_the_most_cited_first(net, apis):
    lit_search.main([str(net), "TITLE_ABS:(tiller* AND mutant)", "--sort", "cited"])
    assert apis[0][1] == "TITLE_ABS:(tiller* AND mutant) sort_cited:y"
    assert _log(net)[0]["query"] == "TITLE_ABS:(tiller* AND mutant)" and _log(net)[0]["sort"] == "cited"


def test_brief_keeps_only_sentences_naming_a_query_word(net, apis, capsys):
    lit_search.main([str(net), "moc1 culm", "--brief"])
    out = capsys.readouterr().out
    assert "1.2 The moc1 mutant has a single culm" in out
    assert "Rice tillering is key" not in out
    assert "10.1111/tpj.0002" in out                          # a hit is still listed, by title


def test_no_hits_says_so_and_is_logged(net, monkeypatch, capsys):
    epmc, calls = _epmc_with([[]])
    monkeypatch.setattr(lit_search.litapi, "epmc_search", epmc)
    monkeypatch.setattr(lit_search.litapi, "pubmed_search", lambda q, per_page=8: [])
    assert lit_search.main([str(net), "nothing at all"]) == 0
    assert "no hits" in capsys.readouterr().out
    assert _log(net)[0]["dois"] == [] and "failed" not in _log(net)[0]
    assert len(calls) == 1                                    # Europe PMC was answering: no retry


def test_pubmed_gets_the_query_without_europe_pmc_field_limits(net, apis, monkeypatch):
    monkeypatch.setattr(lit_search.litapi, "epmc_search", _epmc_with([[]])[0])
    lit_search.main([str(net), "TITLE_ABS:(GS9) AND TITLE_ABS:(grain* OR seed)", "--sort", "cited"])
    assert apis == [("pubmed", "(GS9) AND (grain* OR seed)", 8)]


def test_an_empty_answer_while_europe_pmc_is_down_is_asked_again(net, apis, monkeypatch, capsys):
    epmc, calls = _epmc_with(["down", HITS])
    monkeypatch.setattr(lit_search.litapi, "epmc_search", epmc)
    lit_search.main([str(net), "TITLE_ABS:(GS9)"])
    assert "10.1111/tpj.0001" in capsys.readouterr().out
    assert len(calls) == 2 and _log(net)[0]["source"] == "europepmc"
    assert not [c for c in apis if c[0] == "pubmed"]


def test_a_search_no_source_answers_is_logged_as_failed(net, monkeypatch, capsys):
    epmc, calls = _epmc_with(["down"])
    monkeypatch.setattr(lit_search.litapi, "epmc_search", epmc)
    monkeypatch.setattr(lit_search.litapi, "pubmed_search", lambda q, per_page=8: [])
    lit_search.main([str(net), "TITLE_ABS:(GS9)", "--tag", "linking"])
    assert "search failed" in capsys.readouterr().out
    assert len(calls) == 1 + len(lit_search.RETRY_WAITS)
    assert _log(net)[0]["failed"] is True and _log(net)[0]["tag"] == "linking"


def test_a_missing_network_folder_is_an_error(tmp_path):
    proc = subprocess.run([sys.executable, str(lit_search.__file__), str(tmp_path / "nope"), "q"],
                          capture_output=True, text=True)
    assert proc.returncode == 2 and "data" in proc.stderr
