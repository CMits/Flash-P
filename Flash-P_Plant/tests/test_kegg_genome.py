"""choose_genome: own KEGG genome, else a same-genus genome, else a same-family genome
(family from the NCBI lineage), never further; ties broken by KO gene count, then code.

Fixture text copied on 2026-11-19: ``get/br:br08610`` from https://rest.kegg.jp, trimmed to
its header, one sponge (a non-plant genome) and the Myrtaceae and Lamiales sections
(lines kept verbatim, only whole lines dropped); NCBI E-utilities ``esearch`` / ``efetch``
(db=taxonomy) for "Mentha x piperita", trimmed. ``link/ko/<org>`` answers are short made-up
lists in KEGG's format (only their line count matters). No test touches the network.
"""
import functools

import pytest

from kegg import KeggClient, KeggUnavailable
from kegg.genome import GenomeChoice, choose_genome, ncbi_lineage, plant_genomes

BR08610 = """\
+X
!
AEukaryota
B  Metazoa
C    Porifera
D      Demospongiae
E        Heteroscleromorpha
F          Haplosclerida
G            Niphatidae
H              Amphimedon
I                aqu  Amphimedon queenslandica (sponge)
B  Viridiplantae
C    Streptophyta
D      Embryophyta
E        Tracheophyta
F          Spermatophyta
G            Magnoliopsida
H              eudicotyledons
I                Gunneridae
J                  Pentapetalae
K                    rosids
L                      malvids
M                        Myrtales
N                          Myrtaceae
O                            Myrtoideae
P                              Eucalypteae
Q                                Eucalyptus
R                                  egr  Eucalyptus grandis (rose gum)
P                              Myrteae
Q                                Decasperminae
R                                  Rhodamnia
S                                    rarg  Rhodamnia argentea (silver malletwood)
K                    asterids
L                      lamiids
M                        Lamiales
N                          Pedaliaceae
O                            Sesamum
P                              sind  Sesamum indicum (sesame)
N                          Oleaceae
O                            Oleeae
P                              Olea
Q                                oeu  Olea europaea var. sylvestris (wild olive)
N                          Phrymaceae
O                            Erythranthe
P                              egt  Erythranthe guttata (spotted monkey flower)
N                          Lamiaceae
O                            Nepetoideae
P                              Mentheae
Q                                Salviinae
R                                  Salvia
S                                    Salvia subgen. Calosphace
T                                      core Calosphace
U                                        sspl  Salvia splendens (scarlet sage)
S                                    Salvia incertae sedis
T                                      smil  Salvia miltiorrhiza (redroot sage)
T                                      shis  Salvia hispanica (chia)
!
#
#[ BRITE | KEGG2 | KEGG ]
#Last updated: November 16, 2026
"""

ESEARCH_MENTHA = """\
<?xml version="1.0" encoding="UTF-8" ?>
<!DOCTYPE eSearchResult PUBLIC "-//NLM//DTD esearch 20060628//EN" "https://eutils.ncbi.nlm.nih.gov/eutils/dtd/20060628/esearch.dtd">
<eSearchResult><Count>1</Count><RetMax>1</RetMax><RetStart>0</RetStart><IdList>
<Id>34256</Id>
</IdList><TranslationSet/><QueryTranslation>Mentha x piperita[Scientific Name]</QueryTranslation></eSearchResult>
"""

EFETCH_MENTHA = """\
<?xml version="1.0" ?>
<!DOCTYPE TaxaSet PUBLIC "-//NLM//DTD Taxon, 14th January 2002//EN" "https://www.ncbi.nlm.nih.gov/entrez/query/DTD/taxon.dtd">
<TaxaSet><Taxon>
    <TaxId>34256</TaxId>
    <ScientificName>Mentha x piperita</ScientificName>
    <ParentTaxId>21819</ParentTaxId>
    <Rank>species</Rank>
    <Division>Plants and Fungi</Division>
    <Lineage>cellular organisms; Eukaryota; Viridiplantae; Streptophyta; Streptophytina; Embryophyta; Tracheophyta; Euphyllophyta; Spermatophyta; Magnoliopsida; Mesangiospermae; eudicotyledons; Gunneridae; Pentapetalae; asterids; lamiids; Lamiales; Lamiaceae; Nepetoideae; Mentheae; Menthinae; Mentha</Lineage>
</Taxon>
</TaxaSet>
"""

ESEARCH_NONE = """\
<?xml version="1.0" encoding="UTF-8" ?>
<!DOCTYPE eSearchResult PUBLIC "-//NLM//DTD esearch 20060628//EN" "https://eutils.ncbi.nlm.nih.gov/eutils/dtd/20060628/esearch.dtd">
<eSearchResult><Count>0</Count><RetMax>0</RetMax><RetStart>0</RetStart><IdList/><TranslationSet/><QueryTranslation>(Nonesuch plantae[Scientific Name])</QueryTranslation><ErrorList><PhraseNotFound>Nonesuch plantae[Scientific Name]</PhraseNotFound></ErrorList><WarningList><OutputMessage>No items found.</OutputMessage></WarningList></eSearchResult>
"""

# HTTP 200 bodies that are failures, not "no hit"
ESEARCH_ERROR = """\
<?xml version="1.0" encoding="UTF-8" ?>
<eSearchResult><ERROR>Search Backend failed: Database is not supported: taxonomy</ERROR></eSearchResult>
"""
ESEARCH_TRUNCATED = """\
<?xml version="1.0" encoding="UTF-8" ?>
<eSearchResult><RetMax>1</RetMax><RetStart>0</RetSt"""
EFETCH_NO_LINEAGE = """\
<?xml version="1.0" ?>
<TaxaSet><Taxon>
    <TaxId>34256</TaxId>
    <ScientificName>Mentha x piperita</ScientificName>
"""

MENTHA_LINEAGE = [w.strip() for w in EFETCH_MENTHA.split("<Lineage>")[1]
                  .split("</Lineage>")[0].split(";")]


def _ko(org, n):
    return "".join(f"{org}:{130984915 + i}\tko:K{17426 + i:05d}\n" for i in range(n))


RESPONSES = {
    "info/kegg": "pathway  Release 1\n",
    "get/br:br08610": BR08610,
    "find/genome/Eucalyptus+grandis": "T03547\tegr; Eucalyptus grandis (rose gum)\n",
    "find/genome/Eucalyptus+globulus": "\n",
    "find/genome/Mentha+x+piperita": "\n",
    "find/genome/Mentha+piperita": "\n",
    "find/genome/Salvia+officinalis": "\n",
    "find/genome/Welwitschia+mirabilis": "\n",
    "find/genome/Amphimedon+compressa": "\n",
    "find/genome/Olea+europaea": "\n",
    # Salvia genomes: sspl has the most genes with a KO
    "link/ko/sspl": _ko("sspl", 3),
    "link/ko/smil": _ko("smil", 1),
    "link/ko/shis": _ko("shis", 2),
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


class Lineage:
    def __init__(self, table):
        self.table = table
        self.calls = []

    def __call__(self, species):
        self.calls.append(species)
        return self.table.get(species, [])


def _client(tmp_path, responses=None):
    fetch = Fetch(RESPONSES if responses is None else responses)
    return KeggClient(cache_dir=str(tmp_path / "cache"), fetch=fetch, min_interval=0), fetch


def test_own_genome(tmp_path):
    client, fetch = _client(tmp_path)
    lineage = Lineage({})
    assert choose_genome("Eucalyptus grandis", client, lineage) == GenomeChoice("egr", "own", "")
    assert "get/br:br08610" not in fetch.calls   # own genome: no relatives looked up
    assert lineage.calls == []


def test_same_genus(tmp_path):
    client, _ = _client(tmp_path)
    lineage = Lineage({})
    choice = choose_genome("Eucalyptus globulus", client, lineage)
    assert choice == GenomeChoice("egr", "genus", "Eucalyptus grandis")
    assert lineage.calls == []   # genus decided from br08610 alone, no NCBI request


def test_same_family_from_ncbi_lineage(tmp_path):
    client, _ = _client(tmp_path)
    lineage = Lineage({"Mentha x piperita": MENTHA_LINEAGE})
    choice = choose_genome("Mentha x piperita", client, lineage)
    assert choice.level == "family"
    # three Lamiaceae genomes (all Salvia): the one with most KO genes wins
    assert choice == GenomeChoice("sspl", "family", "Salvia splendens")


def test_genus_tie_broken_by_ko_gene_count(tmp_path):
    client, fetch = _client(tmp_path)
    choice = choose_genome("Salvia officinalis", client, Lineage({}))
    assert choice == GenomeChoice("sspl", "genus", "Salvia splendens")
    assert {"link/ko/sspl", "link/ko/smil", "link/ko/shis"} <= set(fetch.calls)


def test_equal_ko_counts_fall_back_to_alphabetical_code(tmp_path):
    responses = dict(RESPONSES, **{"link/ko/sspl": _ko("sspl", 2), "link/ko/smil": _ko("smil", 2),
                                   "link/ko/shis": _ko("shis", 2)})
    client, _ = _client(tmp_path, responses)
    assert choose_genome("Salvia officinalis", client, Lineage({})).code == "shis"


def test_single_relative_needs_no_ko_count(tmp_path):
    client, fetch = _client(tmp_path)
    choose_genome("Eucalyptus globulus", client, Lineage({}))
    assert not any(c.startswith("link/ko/") for c in fetch.calls)


def test_relative_name_drops_every_trailing_parenthesis(tmp_path):
    client, _ = _client(tmp_path)
    choice = choose_genome("Olea europaea", client, Lineage({}))
    assert choice == GenomeChoice("oeu", "genus", "Olea europaea var. sylvestris")


def test_neither_genus_nor_family(tmp_path):
    client, _ = _client(tmp_path)
    lineage = Lineage({"Welwitschia mirabilis": [
        "cellular organisms", "Eukaryota", "Viridiplantae", "Streptophyta", "Gnetopsida",
        "Welwitschiales", "Welwitschiaceae", "Welwitschia"]})
    assert choose_genome("Welwitschia mirabilis", client, lineage) == GenomeChoice(None, "none", "")


def test_species_unknown_to_ncbi_is_none(tmp_path):
    client, _ = _client(tmp_path)
    assert choose_genome("Welwitschia mirabilis", client, Lineage({})) == \
        GenomeChoice(None, "none", "")


def test_non_plant_genomes_never_borrowed(tmp_path):
    client, _ = _client(tmp_path)
    assert choose_genome("Amphimedon compressa", client, Lineage({})).level == "none"


def test_plant_genomes_parse(tmp_path):
    client, _ = _client(tmp_path)
    genomes = {g.code: g for g in plant_genomes(client)}
    assert set(genomes) == {"egr", "rarg", "sind", "oeu", "egt", "sspl", "smil", "shis"}
    assert genomes["egr"].genus == "Eucalyptus"
    assert genomes["egr"].family == "Myrtaceae"
    assert genomes["sspl"].family == "Lamiaceae"   # "core Calosphace" is not a genome line
    assert genomes["oeu"].name == "Olea europaea var. sylvestris"


# --- NCBI lineage -------------------------------------------------------------------------

class UrlFetch:
    def __init__(self, fail=False, esearch=ESEARCH_MENTHA, efetch=EFETCH_MENTHA):
        self.fail = fail
        self.esearch = esearch
        self.efetch = efetch
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        if self.fail:
            raise OSError("network down")
        if "esearch.fcgi" in url:
            return self.esearch
        if "efetch.fcgi" in url and "id=34256" in url:
            return self.efetch
        raise OSError(f"no fixture for {url}")


def test_ncbi_lineage_parsed_and_cached(tmp_path):
    fetch = UrlFetch()
    cache = tmp_path / "cache"
    assert ncbi_lineage("Mentha x piperita", str(cache), fetch=fetch) == MENTHA_LINEAGE
    assert (cache / "ncbi_lineage_Mentha_x_piperita.txt").is_file()
    assert "term=Mentha+x+piperita%5BScientific+Name%5D" in fetch.urls[0]
    assert all("email" not in u and "tool" not in u for u in fetch.urls)
    n = len(fetch.urls)
    assert ncbi_lineage("Mentha x piperita cv. Black Mitcham", str(cache), fetch=fetch) \
        == MENTHA_LINEAGE
    assert len(fetch.urls) == n   # cached; extra words ignored


def test_ncbi_explicit_no_hit_is_empty_lineage_and_cached(tmp_path):
    fetch = UrlFetch(esearch=ESEARCH_NONE)
    assert ncbi_lineage("Nonesuch plantae", str(tmp_path), fetch=fetch) == []
    assert len(fetch.urls) == 1   # no efetch without an id
    cached = tmp_path / "ncbi_lineage_Nonesuch_plantae.txt"
    assert cached.is_file() and cached.read_text(encoding="utf-8") == ""
    assert ncbi_lineage("Nonesuch plantae", str(tmp_path), fetch=fetch) == []
    assert len(fetch.urls) == 1   # served from the cache


@pytest.mark.parametrize("esearch, efetch", [
    (ESEARCH_ERROR, EFETCH_MENTHA),       # <ERROR> body, HTTP 200
    (ESEARCH_TRUNCATED, EFETCH_MENTHA),   # neither a Count nor an Id
    (ESEARCH_MENTHA, EFETCH_NO_LINEAGE),  # an id, but efetch has no <Lineage>
], ids=["esearch_error", "esearch_truncated", "efetch_no_lineage"])
def test_ncbi_error_or_incomplete_body_raises_and_caches_nothing(tmp_path, esearch, efetch):
    fetch = UrlFetch(esearch=esearch, efetch=efetch)
    with pytest.raises(KeggUnavailable):
        ncbi_lineage("Mentha x piperita", str(tmp_path), fetch=fetch)
    assert not list(tmp_path.glob("ncbi_lineage_*"))


def test_ncbi_unreachable_raises_kegg_unavailable(tmp_path):
    client, _ = _client(tmp_path)
    lineage = functools.partial(ncbi_lineage, cache_dir=str(tmp_path / "ncbi"),
                                fetch=UrlFetch(fail=True))
    with pytest.raises(KeggUnavailable):
        choose_genome("Mentha x piperita", client, lineage)
    assert not list((tmp_path / "ncbi").glob("ncbi_lineage_*"))   # nothing cached


def test_default_lineage_reads_the_kegg_cache_directory(tmp_path):
    client, _ = _client(tmp_path)
    cache = tmp_path / "cache"
    cache.mkdir()
    (cache / "ncbi_lineage_Mentha_x_piperita.txt").write_text(
        "\n".join(MENTHA_LINEAGE) + "\n", encoding="utf-8")
    assert choose_genome("Mentha x piperita", client).code == "sspl"


def test_ncbi_lineage_cache_filename_sanitised(tmp_path):
    # a species string with a path separator and other punctuation never leaves cache_dir
    fetch = UrlFetch(esearch=ESEARCH_NONE)
    cache = tmp_path / "cache"
    assert ncbi_lineage("../Evil sp./x:y", str(cache), fetch=fetch) == []
    names = [p.name for p in cache.iterdir()]
    assert names == ["ncbi_lineage_.._evil_sp._x_y.txt"]
    assert not list(tmp_path.glob("*.txt"))
