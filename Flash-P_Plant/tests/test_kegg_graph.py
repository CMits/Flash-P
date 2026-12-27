"""KEGG client (disk cache, offline-safe) and the species reaction graph built from KGML.

Fixtures in tests/fixtures/kegg/ were saved once from https://rest.kegg.jp (2026-11-18);
the ath00941 KGML is trimmed to the DFR (R03123), FLS (R03126), CHI (R01942) reactions
and two ortholog-only (ko:K13081) entries. No test touches the network.
"""
from pathlib import Path

import pytest

from kegg import (KeggClient, KeggUnavailable, Reaction, build_species_graph,
                  organism_for)

KEGG_FIX = Path(__file__).resolve().parent / "fixtures" / "kegg"


def _fixture(name: str) -> str:
    return (KEGG_FIX / name).read_text()


class RecordingFetch:
    """Serves KEGG paths from a dict and records every call; missing path = network failure."""

    def __init__(self, responses):
        self.responses = dict(responses)
        self.calls = []

    def __call__(self, path: str) -> str:
        self.calls.append(path)
        if path not in self.responses:
            raise OSError(f"simulated network failure for {path}")
        return self.responses[path]


def _ath_responses():
    return {
        "info/kegg": _fixture("info_kegg.txt"),
        "list/pathway/ath": _fixture("list_pathway_ath.txt"),
        "get/ath00941/kgml": _fixture("ath00941.kgml.xml"),
        "get/ath00940/kgml": _kgml("ath", "00940", []),
        "get/ath00010/kgml": _kgml("ath", "00010", []),
    }


def _kgml(org, number, parts):
    body = "\n".join(parts)
    return (f'<?xml version="1.0"?>\n<pathway name="path:{org}{number}" org="{org}" '
            f'number="{number}" title="synthetic">\n{body}\n</pathway>\n')


def _client(tmp_path, responses):
    fetch = RecordingFetch(responses)
    return KeggClient(cache_dir=str(tmp_path / "cache"), fetch=fetch, min_interval=0), fetch


def test_organism_for():
    assert organism_for("Populus trichocarpa") == "pop"
    assert organism_for("Mentha x piperita") is None
    assert organism_for("arabidopsis THALIANA") == "ath"
    assert organism_for("Oryza sativa ssp. japonica") == "osa"
    assert organism_for("Triticum aestivum") == "taes"
    assert organism_for("Oryza") is None


def test_client_uses_cache(tmp_path):
    client, fetch = _client(tmp_path, _ath_responses())
    first = client.get("get/ath00941/kgml")
    n_calls = len(fetch.calls)
    assert "get/ath00941/kgml" in fetch.calls
    second = client.get("get/ath00941/kgml")
    assert second == first
    assert len(fetch.calls) == n_calls          # served from disk

    # A fresh client on the same cache dir needs no network at all.
    fresh_fetch = RecordingFetch({})
    fresh = KeggClient(cache_dir=str(tmp_path / "cache"), fetch=fresh_fetch, min_interval=0)
    assert fresh.get("get/ath00941/kgml") == first
    assert fresh_fetch.calls == []


def test_release_recorded_on_first_fetch(tmp_path):
    client, fetch = _client(tmp_path, _ath_responses())
    client.get("list/pathway/ath")
    release_file = tmp_path / "cache" / "release.txt"
    assert release_file.is_file()
    release = client.release()
    assert release == release_file.read_text().strip()
    assert "pathway 2026/11/16" in release
    assert fetch.calls.count("info/kegg") == 1   # release() reads the stored file


def test_client_raises_when_unreachable(tmp_path):
    client, _ = _client(tmp_path, {})
    with pytest.raises(KeggUnavailable):
        client.get("list/pathway/ath")
    assert not (tmp_path / "cache" / "list_pathway_ath").exists()


def test_cache_dir_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASHP_KEGG_CACHE", str(tmp_path / "envcache"))
    client = KeggClient(fetch=RecordingFetch(_ath_responses()), min_interval=0)
    assert Path(client.cache_dir) == tmp_path / "envcache"


def test_kgml_parse_dfr(tmp_path):
    client, _ = _client(tmp_path, _ath_responses())
    graph = build_species_graph("ath", client)
    dfr = graph.reactions["R03123"]
    assert isinstance(dfr, Reaction)
    assert dfr.substrates == frozenset({"C00974"})
    assert dfr.products == frozenset({"C03648"})
    assert dfr.genes == frozenset({"ath:AT5G42800"})
    assert dfr.reversible is False               # fixture: type="irreversible"
    assert dfr.maps == frozenset({"ath00941"})
    assert graph.by_gene["ath:AT5G42800"] == {"R03123"}
    # Multi-gene entry: every listed gene maps to its reaction.
    assert graph.reactions["R03126"].genes == frozenset({
        "ath:AT5G08640", "ath:AT5G43935", "ath:AT5G63580",
        "ath:AT5G63590", "ath:AT5G63595", "ath:AT5G63600"})
    assert graph.by_gene["ath:AT5G63600"] == {"R03126"}


def test_only_metabolic_maps_fetched(tmp_path):
    client, fetch = _client(tmp_path, _ath_responses())
    build_species_graph("ath", client)
    kgml_calls = sorted(c for c in fetch.calls if c.endswith("/kgml"))
    # 01100 / 01110 (global/overview) and 04075 (signalling) are excluded.
    assert kgml_calls == ["get/ath00010/kgml", "get/ath00940/kgml", "get/ath00941/kgml"]


def test_ortholog_entries_ignored(tmp_path):
    # Real fixture: R06615 / R06533 have only ko:K13081 entries.
    client, _ = _client(tmp_path, _ath_responses())
    graph = build_species_graph("ath", client)
    assert "R06615" not in graph.reactions
    assert "R06533" not in graph.reactions
    assert not any(gene.startswith("ko:") for gene in graph.by_gene)
    assert all("R06615" not in rids for rids in graph.by_gene.values())

    # Synthetic: a <reaction> element exists but its only entry is an ortholog.
    responses = _ath_responses()
    responses["get/ath00940/kgml"] = _kgml("ath", "00940", [
        '<entry id="5" name="ko:K13081" type="ortholog" reaction="rn:R06615"/>',
        '<reaction id="5" name="rn:R06615" type="irreversible">'
        '<substrate id="1" name="cpd:C00001"/><product id="2" name="cpd:C00002"/></reaction>',
    ])
    client2, _ = _client(tmp_path / "b", responses)
    graph2 = build_species_graph("ath", client2)
    assert "R06615" not in graph2.reactions
    assert all("R06615" not in rids for rids in graph2.by_gene.values())


def test_reaction_merged_across_maps(tmp_path):
    responses = _ath_responses()
    # R03123 drawn again in ath00940, reversible there, with another gene; plus a
    # two-reaction entry and a multi-id reaction element.
    responses["get/ath00940/kgml"] = _kgml("ath", "00940", [
        '<entry id="7" name="ath:AT9G99999" type="gene" reaction="rn:R03123 rn:R00001"/>',
        '<reaction id="7" name="rn:R03123 rn:R00001" type="reversible">'
        '<substrate id="1" name="cpd:C00974"/><product id="2" name="cpd:C03648"/></reaction>',
    ])
    client, _ = _client(tmp_path, responses)
    graph = build_species_graph("ath", client)
    dfr = graph.reactions["R03123"]
    assert dfr.genes == frozenset({"ath:AT5G42800", "ath:AT9G99999"})
    assert dfr.maps == frozenset({"ath00941", "ath00940"})
    assert dfr.reversible is True
    assert graph.reactions["R00001"].genes == frozenset({"ath:AT9G99999"})
    assert graph.by_gene["ath:AT9G99999"] == {"R03123", "R00001"}


def test_partial_failure_raises(tmp_path):
    responses = _ath_responses()
    del responses["get/ath00940/kgml"]           # one map download fails
    client, _ = _client(tmp_path, responses)
    with pytest.raises(KeggUnavailable):
        build_species_graph("ath", client)


def test_gene_drawn_in_map_without_reaction_element(tmp_path):
    # ath00940 draws a species gene for R06615 but has no <reaction> element for it;
    # ath00010 defines R06615 with an ortholog-only entry. The species gene still counts.
    responses = _ath_responses()
    responses["get/ath00940/kgml"] = _kgml("ath", "00940", [
        '<entry id="3" name="ath:AT8G88888" type="gene" reaction="rn:R06615"/>',
    ])
    responses["get/ath00010/kgml"] = _kgml("ath", "00010", [
        '<entry id="5" name="ko:K13081" type="ortholog" reaction="rn:R06615"/>',
        '<reaction id="5" name="rn:R06615" type="irreversible">'
        '<substrate id="1" name="cpd:C00509"/><product id="2" name="cpd:C00974"/></reaction>',
    ])
    client, _ = _client(tmp_path, responses)
    graph = build_species_graph("ath", client)
    assert graph.reactions["R06615"].genes == frozenset({"ath:AT8G88888"})
    assert graph.reactions["R06615"].maps == frozenset({"ath00010"})
    assert graph.by_gene["ath:AT8G88888"] == {"R06615"}


def test_opposite_orientations_aligned(tmp_path):
    # ath00941 draws R03123 as C00974 -> C03648 (irreversible); ath00940 draws it the other
    # way round, also irreversible. The merge keeps the first orientation, sides disjoint.
    responses = _ath_responses()
    responses["get/ath00940/kgml"] = _kgml("ath", "00940", [
        '<entry id="7" name="ath:AT9G99999" type="gene" reaction="rn:R03123"/>',
        '<reaction id="7" name="rn:R03123" type="irreversible">'
        '<substrate id="1" name="cpd:C03648"/><product id="2" name="cpd:C00974"/></reaction>',
    ])
    client, _ = _client(tmp_path, responses)
    dfr = build_species_graph("ath", client).reactions["R03123"]
    assert not dfr.substrates & dfr.products
    assert dfr.reversible is True
    # Map order follows list/pathway (00010, 00940, 00941), so 00940's drawing is first seen.
    assert {dfr.substrates, dfr.products} == {frozenset({"C00974"}), frozenset({"C03648"})}
    assert dfr.genes == frozenset({"ath:AT5G42800", "ath:AT9G99999"})


def test_cache_writes_use_a_per_process_temp_name(tmp_path, monkeypatch):
    # Two runs sharing the cache never write the same temporary file, and a half-written
    # file left by another process is neither read nor clobbered.
    import os
    client, _ = _client(tmp_path, _ath_responses())
    cache = Path(client.cache_dir)
    cache.mkdir(parents=True)
    other = cache / "list_pathway_ath.99999999.part"
    other.write_text("half written by another run")
    renamed = []
    real_replace = Path.replace

    def spy(self, target):
        renamed.append((self.name, Path(target).name))
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", spy)
    assert client.get("list/pathway/ath") == _ath_responses()["list/pathway/ath"]
    pid = str(os.getpid())
    assert ("list_pathway_ath." + pid + ".part", "list_pathway_ath") in renamed
    assert ("release.txt." + pid + ".part", "release.txt") in renamed
    assert other.read_text() == "half written by another run"
    assert sorted(p.name for p in cache.iterdir() if p.name.endswith(".part")) == [other.name]
