"""organism_for / taxid_for: any species' KEGG genome and NCBI taxid, the fixed tables kept as
overrides (and a no-request fast path).

Fixture text copied from https://rest.kegg.jp on 2026-11-19 (``find/genome/<Genus>+<species>``
and ``get/gn:egr``, the latter trimmed to its header lines). An empty find result is the
single newline KEGG returns (HTTP 200). No test touches the network.
"""
import pytest

from kegg import KeggClient, KeggUnavailable, organism_for, taxid_for

FIND_EGR = "T03547\tegr; Eucalyptus grandis (rose gum)\n"
FIND_BNA = "T04128\tbna; Brassica napus (rape)\n"
FIND_OSA = ("T01015\tosa; Oryza sativa ssp. japonica cultivar Nipponbare (Japanese rice)\n"
            "T02163\tdosa; Oryza sativa japonica (Japanese rice) (gene model taken from RAPDB)\n")
GN_EGR = "\n".join([
    "ENTRY       T03547            Complete  Genome",
    "ORG_CODE    egr",
    "NAME        Eucalyptus grandis (rose gum)",
    "ANNOTATION  yes",
    "TAXONOMY    TAX:71139",
    "  LINEAGE   Eukaryota; Viridiplantae; Streptophyta; Magnoliopsida; Myrtales; Myrtaceae; "
    "Eucalyptus; Eucalyptus grandis",
    "ORG_GROUP   Plants; Eudicots; Myrtales",
    "///",
]) + "\n"

RESPONSES = {
    "info/kegg": "pathway  Release 1\n",
    "find/genome/Eucalyptus+grandis": FIND_EGR,
    "find/genome/Eucalyptus+globulus": "\n",
    "find/genome/Brassica+napus": FIND_BNA,
    "find/genome/Oryza+sativa": FIND_OSA,
    "find/genome/Eucalyptus+gran": FIND_EGR,   # a prefix of "grandis": must not match
    "get/gn:egr": GN_EGR,
}


class Fetch:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path not in self.responses:
            raise OSError(f"no fixture for {path}")
        return self.responses[path]


def _client(tmp_path, responses=None):
    fetch = Fetch(RESPONSES if responses is None else responses)
    return KeggClient(cache_dir=str(tmp_path / "cache"), fetch=fetch, min_interval=0), fetch


def test_lookup_finds_a_species_outside_the_table(tmp_path):
    client, fetch = _client(tmp_path)
    assert organism_for("Eucalyptus grandis", client) == "egr"
    assert "find/genome/Eucalyptus+grandis" in fetch.calls


def test_lookup_without_a_genome_is_none_and_cached(tmp_path):
    client, fetch = _client(tmp_path)
    assert organism_for("Eucalyptus globulus", client) is None
    n = len(fetch.calls)
    assert organism_for("Eucalyptus globulus", client) is None   # empty answer is cached
    assert len(fetch.calls) == n


def test_override_table_decides_without_a_request(tmp_path):
    client, fetch = _client(tmp_path)
    assert organism_for("Oryza sativa", client) == "osa"
    assert organism_for("Oryza sativa ssp. japonica", client) == "osa"
    assert fetch.calls == []


def test_extra_words_ignored(tmp_path):
    client, _ = _client(tmp_path)
    assert organism_for("Brassica napus subsp. napus", client) == "bna"
    assert organism_for("eucalyptus GRANDIS", client) == "egr"


def test_name_must_match_the_whole_binomial(tmp_path):
    client, _ = _client(tmp_path)
    assert organism_for("Eucalyptus gran", client) is None


def test_genus_alone_makes_no_request(tmp_path):
    client, fetch = _client(tmp_path)
    assert organism_for("Eucalyptus", client) is None
    assert organism_for("", client) is None
    assert fetch.calls == []


def test_no_client_is_table_only():
    assert organism_for("Eucalyptus grandis") is None
    assert organism_for("Arabidopsis thaliana") == "ath"


def test_first_listed_genome_wins_outside_the_table(tmp_path):
    responses = dict(RESPONSES)
    responses["find/genome/Testus+plantus"] = (
        "T90001\ttpa; Testus plantus cultivar A\nT90002\tdtpa; Testus plantus (alt model)\n")
    client, _ = _client(tmp_path, responses)
    assert organism_for("Testus plantus", client) == "tpa"


def test_lookup_unavailable_raises(tmp_path):
    def fetch(path):
        raise OSError("connection refused")
    client = KeggClient(cache_dir=str(tmp_path / "c"), fetch=fetch, min_interval=0)
    with pytest.raises(KeggUnavailable):
        organism_for("Eucalyptus grandis", client)


def test_taxid_from_table_and_genome_entry(tmp_path):
    client, fetch = _client(tmp_path)
    assert taxid_for("ath") == 3702
    assert taxid_for("ath", client) == 3702
    assert fetch.calls == []
    assert taxid_for("egr", client) == 71139
    assert "get/gn:egr" in fetch.calls
    assert taxid_for("egr") is None   # no client: table only


def test_taxid_none_without_taxonomy_line(tmp_path):
    responses = dict(RESPONSES)
    responses["get/gn:xyz"] = "ENTRY       T99999            Complete  Genome\n///\n"
    client, _ = _client(tmp_path, responses)
    assert taxid_for("xyz", client) is None


def test_cache_file_name_is_readable(tmp_path):
    client, _ = _client(tmp_path)
    organism_for("Eucalyptus grandis", client)
    assert (tmp_path / "cache" / "find_genome_Eucalyptus+grandis").is_file()


# Hybrid names. Lines copied from rest.kegg.jp 2026-11-19: "Citrus+x" alone returns the
# clementine genome, so the hybrid's own epithet must be part of the name.
FIND_CIC = "T02982\tcic; Citrus x clementina (clementine)\n"
FIND_CIT = "T02983\tcit; Citrus sinensis (Valencia orange)\n"
FIND_PXB = "T03446\tpxb; Pyrus x bretschneideri (Chinese white pear)\n"
FIND_PYRUS_X = ("T03446\tpxb; Pyrus x bretschneideri (Chinese white pear)\n"
                "T07511\tpgig; Pteropus vampyrus (Indian flying fox)\n"
                "T07815\tpvp; Pteropus vampyrus (large flying fox)\n"
                "T10779\tpcox; Pyrus communis (pear)\n")
HYBRIDS = {
    "info/kegg": "pathway  Release 1\n",
    "find/genome/Citrus+x": FIND_CIC,
    "find/genome/Citrus+x+sinensis": "\n",
    "find/genome/Citrus+sinensis": FIND_CIT,
    "find/genome/Citrus+x+clementina": FIND_CIC,
    "find/genome/Pyrus+x": FIND_PYRUS_X,
    "find/genome/Pyrus+x+bretschneideri": FIND_PXB,
    # SYNTHETIC: a Pyrus hybrid KEGG lacks; both lookups list only other Pyrus genomes
    "find/genome/Pyrus+x+ussuriensis": "\n",
    "find/genome/Pyrus+ussuriensis": FIND_PYRUS_X,
}


def test_hybrid_falls_back_to_the_name_without_the_marker(tmp_path):
    client, fetch = _client(tmp_path, HYBRIDS)
    assert organism_for("Citrus x sinensis", client) == "cit"
    assert fetch.calls[-2:] == ["find/genome/Citrus+x+sinensis", "find/genome/Citrus+sinensis"]
    assert "find/genome/Citrus+x" not in fetch.calls


def test_hybrid_matches_its_own_genome(tmp_path):
    client, _ = _client(tmp_path, HYBRIDS)
    assert organism_for("Citrus x clementina", client) == "cic"
    assert organism_for("Citrus \u00d7 clementina", client) == "cic"
    assert organism_for("Citrus X clementina", client) == "cic"
    assert organism_for("Pyrus x bretschneideri", client) == "pxb"


def test_hybrid_never_takes_another_hybrid_of_the_genus(tmp_path):
    client, _ = _client(tmp_path, HYBRIDS)
    assert organism_for("Pyrus x ussuriensis", client) is None


def test_hybrid_marker_without_epithet_makes_no_request(tmp_path):
    client, fetch = _client(tmp_path, HYBRIDS)
    assert organism_for("Mentha x", client) is None
    assert organism_for("Citrus \u00d7", client) is None
    assert fetch.calls == []
