"""Task 7 — provenance network robustness (survey E2, E3, E8). Offline: the transport
(urllib.request.urlopen or litapi._fetch) is monkeypatched in every test."""
import http.client
import urllib.error

import pytest

from provenance import QUARANTINE, Claim, Config, Store, litapi, resolve, species
from provenance.litapi import PaperRecord


@pytest.fixture
def no_sleep(monkeypatch):
    """Retries back off with time.sleep; tests must not wait."""
    monkeypatch.setattr(litapi.time, "sleep", lambda s: None)


def _urlopen_raising(exc):
    def fake(req, timeout=None, context=None):
        raise exc
    return fake


def _http_error(code):
    return urllib.error.HTTPError("https://example.org/x", code, "err", hdrs=None, fp=None)


# --- E2/E3: litapi._fetch tells a miss from a failure ----------------------------------
@pytest.mark.parametrize("exc", [
    urllib.error.URLError("connection refused"),
    TimeoutError("timed out"),
    http.client.IncompleteRead(b"partial"),        # E3: not an OSError; used to escape
    http.client.BadStatusLine("garbage"),
])
def test_fetch_transient_errors_are_counted(monkeypatch, no_sleep, exc):
    monkeypatch.setattr(litapi.urllib.request, "urlopen", _urlopen_raising(exc))
    before = litapi.transient_failures()
    assert litapi._fetch("https://example.org/x", label="test") is None
    assert litapi.transient_failures() == before + 1


def test_fetch_server_error_after_retries_is_transient(monkeypatch, no_sleep):
    monkeypatch.setattr(litapi.urllib.request, "urlopen", _urlopen_raising(_http_error(503)))
    before = litapi.transient_failures()
    assert litapi._fetch("https://example.org/x", label="test") is None
    assert litapi.transient_failures() == before + 1


@pytest.mark.parametrize("code", [400, 404, 410])
def test_fetch_genuine_miss_is_not_transient(monkeypatch, no_sleep, code):
    monkeypatch.setattr(litapi.urllib.request, "urlopen", _urlopen_raising(_http_error(code)))
    before = litapi.transient_failures()
    assert litapi._fetch("https://example.org/x", label="test") is None
    assert litapi.transient_failures() == before


# --- E2: only genuine misses reach the negative caches ---------------------------------
def _flaky_fetch(url, *args, **kwargs):
    """Every request fails the way an outage does."""
    litapi._note_transient()
    return None


def _missing_fetch(url, *args, **kwargs):
    """Every request is answered: 'no such record' (404 / empty result)."""
    return None


def test_outage_is_not_cached_as_missing_doi(tmp_path, monkeypatch):
    monkeypatch.setattr(litapi, "_fetch", _flaky_fetch)
    with Store(str(tmp_path / "papers.db")) as st:
        tried = []
        assert resolve._ground_on_record(Claim(entity_a="RMS1", entity_b="Bud_Outgrowth", sign=-1), "10.1234/outage", st, Config(fulltext=False), tried) == (None, None)
        assert not st.is_miss("10.1234/outage")
        assert any(a.outcome == "error" for a in tried)


def test_genuine_miss_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(litapi, "_fetch", _missing_fetch)
    with Store(str(tmp_path / "papers.db")) as st:
        assert resolve._ground_on_record(Claim(entity_a="RMS1", entity_b="Bud_Outgrowth", sign=-1), "10.1234/nothing", st, Config(fulltext=False), []) == (None, None)
        assert st.is_miss("10.1234/nothing")


def test_resolve_claim_outage_leaves_doi_retryable(tmp_path, monkeypatch):
    monkeypatch.setattr(litapi, "_fetch", _flaky_fetch)
    claim = Claim(entity_a="RMS1", entity_b="Bud_Outgrowth", sign=-1)
    with Store(str(tmp_path / "papers.db")) as st:
        res = resolve.resolve_claim(claim, "10.1234/outage", st, Config(fulltext=False))
        assert res.status == QUARANTINE
        assert not st.is_miss("10.1234/outage")


def test_taxonomy_outage_does_not_cache_genus(tmp_path, monkeypatch):
    monkeypatch.setattr(species, "_SPECIES", dict(species._SPECIES))
    monkeypatch.setattr(litapi, "_fetch", _flaky_fetch)
    with Store(str(tmp_path / "papers.db")) as st:
        assert species._species_for("Zzyzxia", st, offline=False) == set()
        assert st.get_genus("zzyzxia") is None
        assert "zzyzxia" not in species._SPECIES


def test_taxonomy_empty_answer_is_cached(tmp_path, monkeypatch):
    monkeypatch.setattr(species, "_SPECIES", dict(species._SPECIES))
    monkeypatch.setattr(litapi, "_fetch",
                        lambda url, *a, **k: b'{"esearchresult": {"idlist": [], "count": "0"}}')
    with Store(str(tmp_path / "papers.db")) as st:
        assert species._species_for("Zzyzxib", st, offline=False) == set()
        assert st.get_genus("zzyzxib") == set()


# --- E3: one claim's exception must not abort the run ----------------------------------
@pytest.mark.parametrize("workers", [1, 2])
def test_worker_exception_becomes_ungrounded_row(tmp_path, monkeypatch, workers):
    import verify_evidence as ve

    def boom(claim, doi, store, cfg=None, expected_title=""):
        if claim.entity_a == "BAD":
            raise ValueError("parser blew up")
        return resolve.Resolution(doi=doi, status=QUARANTINE, reason="stub")

    monkeypatch.setattr(ve, "resolve_claim", boom)
    recs = [{"eid": f"E{i}", "s": s, "t": "B", "x": 1, "doi": "10.1234/x",
             "claim": Claim(entity_a=s, entity_b="B", sign=1, label=f"{s} -> B")}
            for i, s in enumerate(["A", "BAD", "C"])]
    with Store(str(tmp_path / "papers.db")) as st:
        rows = ve.verify_records(recs, st, Config(offline=True), "edge",
                                 quiet=True, workers=workers)
    assert [r["eid"] for r in rows] == ["E0", "E1", "E2"]
    bad = rows[1]
    assert bad["verification"] == QUARANTINE
    assert "ValueError: parser blew up" in bad["verification_reason"]
    assert bad["tried"][0]["outcome"] == "error"


# --- E8: Store.put keeps good columns ----------------------------------------------------
def test_store_put_does_not_blank_existing_columns(tmp_path):
    with Store(str(tmp_path / "papers.db")) as st:
        full = PaperRecord.empty("10.1234/a")
        full.update({"title": "BRC1 in pea", "abstract": "RMS1 represses buds.",
                     "year": 2009, "journal": "Plant Physiol", "pmcid": "PMC1",
                     "oa_status": "green", "source": "openalex"})
        st.put(full)
        thin = PaperRecord.empty("10.1234/a")
        thin.update({"title": "BRC1 in pea (updated)", "source": "pubmed"})
        st.put(thin)
        got = st.get("10.1234/a")
    assert got["title"] == "BRC1 in pea (updated)"      # non-empty values still update
    assert got["abstract"] == "RMS1 represses buds."
    assert got["year"] == 2009
    assert got["pmcid"] == "PMC1"
    assert got["journal"] == "Plant Physiol"
    assert got["oa_status"] == "green"
    assert got["source"] == "pubmed"
