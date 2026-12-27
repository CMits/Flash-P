"""Gene and compound name resolution against KEGG lists (``kegg.names``).

KEGG responses are served from small in-test dicts (lines copied from rest.kegg.jp
list/<org>, conv/<org>/ncbi-geneid, list/compound and get/cpd output, 2026-11-18). NCBI gene
names come from fixtures/kegg/gene_info_tiny.tsv (real All_Plants.gene_info rows, 2026-11-18,
plus three rows marked SYNTHETIC), gzipped into each test's cache dir as the downloaded file.
No test touches the network.
"""
import gzip
import json
from pathlib import Path

import pytest

from kegg import KeggClient, ncbi
from kegg.names import (COFACTORS, HORMONE_TABLE_FILE, CompoundHit, GeneHit, home_prefixes,
                        resolve_compound, resolve_genes, trait_compound, trait_compound_words)

LIST_ATH = "\n".join([
    "ath:AT5G42800\tCDS\t5:complement(17164093..17166032)\tDFR, TT3; dihydroflavonol 4-reductase",
    "ath:AT5G02810\tCDS\t5:complement(637681..642030)\tPRR7; pseudo-response regulator 7",
    "ath:AT2G14610\tCDS\t2:complement(6241640..6242541)\tPR1; pathogenesis-related protein 1",
    "ath:AT1G99999\tCDS\t1:1..2\tXYZ1; PR protein-like",
    "ath:AT4G99999\tCDS\t4:1..2\tPR protein family",
    "ath:AT1G56650\tCDS\t1:complement(21233555..21235292)\tPAP1; production of anthocyanin pigment 1",
    "ath:AT2G01180\tCDS\t2:complement(106621..108829)\tPAP1; phosphatidic acid phosphatase 1",
    "ath:AT3G16500\tCDS\t3:complement(5612203..5614803)\tPAP1; phytochrome-associated protein 1",
    "ath:AT1G68740\tCDS\t1:complement(25812449..25816983)\tPHO1;H1; EXS (ERD1/XPR1/SYG1) family "
    "protein",
    "ath:AT3G23430\tCDS\t3:complement(8387398..8393467)\tPHO1; phosphate 1",
    "ath:AT9G00010\tCDS\t9:1..2\tPR10; synthetic pathogenesis-related protein 10",
    "ath:AT9G00020\tCDS\t9:1..2\tPR20; synthetic pathogenesis-related protein 20",
    # synthetic homonymous families: ACO = ACC oxidase + aconitase; HYL1 has a KO, HYL2 none
    "ath:AT9G00030\tCDS\t9:1..2\tACO1; synthetic ACC oxidase 1",
    "ath:AT9G00040\tCDS\t9:1..2\tACO2; synthetic aconitase 2",
    "ath:AT9G00050\tCDS\t9:1..2\tHYL1; synthetic enzyme 1",
    "ath:AT9G00060\tCDS\t9:1..2\tHYL2; synthetic regulator 2",
    "ath:AT2G43570\tCDS\t2:complement(18076166..18077517)\tCHI; chitinase",
    "ath:AT3G55120\tCDS\t3:complement(20430059..20431597)\tTT5; Chalcone-flavanone isomerase "
    "family protein",
])
# KEGG pop gene ids are NCBI GeneIDs and carry no symbols
LIST_POP = "\n".join([
    "pop:7465014\tCDS\t1:31678946..31682902\tprobable cinnamyl alcohol dehydrogenase 9",
    "pop:7490064\tCDS\t9:8659768..8662073\tprobable cinnamyl alcohol dehydrogenase",
    "pop:7493223\tCDS\t3:18702835..18708514\tcinnamoyl-CoA reductase 1",
    "pop:18100511\tCDS\t6:17053901..17061626\t4-coumarate--CoA ligase CCL1",
    "pop:7464737\tCDS\t13:complement(15271700..15276072)\ttrans-cinnamate 4-monooxygenase",
    "pop:7498118\tCDS\t19:complement(15316437..15319576)\ttrans-cinnamate 4-monooxygenase",
])
CONV = {
    "pop": ["7465014", "7490064", "7493223", "18100511", "99000001", "99000002", "7464737",
            "7498118"],
    "ath": [("824678", "AT3G55120")],
    "sbi": ["8081570"],
    "osa": ["4327431"],
    "gmx": ["732647"],
    "bna": ["106999001"],
    "cann": ["107999001"],
}


def _conv(org):
    lines = []
    for entry in CONV[org]:
        geneid, kegg = entry if isinstance(entry, tuple) else (entry, entry)
        lines.append(f"ncbi-geneid:{geneid}\t{org}:{kegg}")
    return "\n".join(lines)

LIST_OSA = "\n".join([
    "osa:4327431\tCDS\t1:36183149..36183796\tBHLH123, LAX, LAX1, OsbHLH123; transcription factor "
    "LAX PANICLE 1",
    "osa:4330000\tCDS\t1:1..2\tLAX2; protein LAX PANICLE 2",
])
LIST_SBI = "\n".join([
    "sbi:8081570\tCDS\t1:1683..2713\tNDR1/HIN1-like protein 2",
    "sbi:8059226\tCDS\t1:complement(11175..14887)\tGTPase-activating protein GYP7",
])
LIST_GMX = "\n".join([
    "gmx:732647\tCDS\t11:1969534..1971696\tSGR1; senescence-inducible chloroplast stay-green "
    "protein 1",
    "gmx:732541\tCDS\t1:complement(55653037..55655219)\tSGR2; senescence-inducible chloroplast "
    "stay-green protein 2",
    "gmx:100795181\tCDS\t6:9697997..9701747\tprotein SGR1-like",
])
# SYNTHETIC gene lines of two species whose gene-name prefix was once a fixed "no genome" code
LIST_EGR = "egr:104999001\tCDS\t1:1..2\tTPS1; synthetic terpene synthase 1"
LIST_BNA = "bna:106999001\tCDS\tA08:1..2\tFAE1; synthetic 3-ketoacyl-CoA synthase"
# SYNTHETIC: a pepper gene in the synthetic KO "M1" (a 2-character rest after the Ca prefix)
LIST_CANN = "cann:107999001\tCDS\t1:1..2\tsynthetic protein in KO M1"
LIST_COMPOUND = "\n".join([
    "C00090\tCatechol; 1,2-Benzenediol; o-Benzenediol; 1,2-Dihydroxybenzene; Pyrocatechol",
    "C15571\tCatechol",
    "C00223\tp-Coumaroyl-CoA; 4-Coumaroyl-CoA; 4-Hydroxycinnamoyl-CoA; trans-4-Coumaroyl-CoA; "
    "(E)-4-Coumaroyl-CoA",
    "C00406\tFeruloyl-CoA; trans-Feruloyl-CoA; 4-Hydroxy-3-methoxycinnamoyl-CoA",
    "C05906\tLeucocyanidin; 3,4-Cyanidiol; Leucoanthocyanidol",
    "C01197\tCaffeate; Caffeic acid; 3,4-Dihydroxy-trans-cinnamate; trans-Caffeate",
    "C01481\tCaffeate; Caffeic acid; 3,4-Dihydroxycinnamic acid",
    "C01699\tGibberellin A3; Gibberellic acid; Gibberellin",
    "C11868\tGibberellin A34",
    "C01579\tFlavonoid",
    "C11477\tSugar",
    "C22381\tReactive oxygen species; ROS",
    "C03516\tMagnesium protoporphyrin; Magnesium protoporphyrin IX; Mg-protoporphyrin IX",
    "C01234\t1-Aminocyclopropane-1-carboxylate; 1-Aminocyclopropane-1-carboxylic acid",
    "C02061\tPlastoquinone",
    "C10385\tPlastoquinone-9; Plastoquinone A",
    "C00025\tL-Glutamate; L-Glutamic acid; L-Glutaminic acid; Glutamate",
    "C00217\tD-Glutamate; D-Glutamic acid; D-Glutaminic acid; D-2-Aminoglutaric acid",
    "C00302\tGlutamate; Glutaminic acid; 2-Aminoglutaric acid",
    "C00369\tStarch; Glycogen",
    "C17590\tCatechin; (+/-)-Catechin",
    # SYNTHETIC: a bare name listed by its unspecified entry and by two specific forms
    "C90001\tSerinol",
    "C90002\tL-Serinol; Serinol",
    "C90003\tD-Serinol; Serinol",
    # SYNTHETIC: an unspecified entry and an alpha- form listing the bare name (a different
    # compound, as alpha-/beta-carotene are)
    "C90004\tTocol",
    "C90005\talpha-Tocol; Tocol",
    # Generic compounds (classes) used by reactions; real KEGG names (2026-11-19)
    "C17259\tdesulfo-Glucosinolate; Desulfoglucosinolate",
    "C17260\tGlucosinolate",
    "C17261\tThiohydroximic acid; Thiohydroximate",
    "C23231\tAldoxime",
    "C00045\tAmino acid; Amino acids",
    "C00162\tFatty acid; Fatty acids",
    # SYNTHETIC: two Generic compounds sharing the name "Tocolate"
    "C90010\tTocolate class; Tocolate",
    "C90011\tTocolate",
    "C00073\tL-Methionine; Methionine",
    # SYNTHETIC: a Generic compound whose name is an organ-like word + a specific compound
    "C90012\tPhenolic Feruloyl-CoA",
])


def _cpd(cid: str, name: str, comment: str = "") -> str:
    lines = [f"ENTRY       {cid}                      Compound", f"NAME        {name}"]
    if comment:
        lines += [f"COMMENT     {c}" if i == 0 else f"            {c}"
                  for i, c in enumerate(comment.split("\n"))]
    return "\n".join(lines + ["///"])


ENTRIES = {
    "C00090": _cpd("C00090", "Catechol"),
    "C15571": _cpd("C15571", "Catechol"),
    "C00223": _cpd("C00223", "p-Coumaroyl-CoA"),
    "C00406": _cpd("C00406", "Feruloyl-CoA"),
    "C05906": _cpd("C05906", "Leucocyanidin"),
    "C01197": _cpd("C01197", "Caffeate", "Caffeate (generic) [CPD:C01481]"),
    "C01481": _cpd("C01481", "Caffeate", "Generic compound in reaction hierarchy\n"
                                         "Usually trans-form [CPD:C01197]"),
    "C01699": _cpd("C01699", "Gibberellin A3"),
    "C11868": _cpd("C11868", "Gibberellin A34"),
    "C01579": _cpd("C01579", "Flavonoid", "Generic compound in reaction hierarchy"),
    "C11477": _cpd("C11477", "Sugar", "Generic compound in reaction hierarchy"),
    "C22381": _cpd("C22381", "Reactive oxygen species", "Generic compound"),
    "C03516": _cpd("C03516", "Magnesium protoporphyrin"),
    "C01234": _cpd("C01234", "1-Aminocyclopropane-1-carboxylate"),
    "C02061": _cpd("C02061", "Plastoquinone", "Generic compound in reaction hierarchy\n"
                                              "Plastoquinone-9 (n=9) [CPD:C10385]"),
    "C10385": _cpd("C10385", "Plastoquinone-9"),
    "C00025": _cpd("C00025", "L-Glutamate"),
    "C00217": _cpd("C00217", "D-Glutamate"),
    "C00302": _cpd("C00302", "Glutamate", "D-Glutamate [CPD:C00217]\nL-Glutamate [CPD:C00025]"),
    "C00369": _cpd("C00369", "Starch"),
    "C17590": _cpd("C17590", "Catechin"),
    "C90001": _cpd("C90001", "Serinol"),
    "C90002": _cpd("C90002", "L-Serinol"),
    "C90003": _cpd("C90003", "D-Serinol"),
    "C90004": _cpd("C90004", "Tocol"),
    "C90005": _cpd("C90005", "alpha-Tocol"),
    "C17259": _cpd("C17259", "desulfo-Glucosinolate", "Generic compound in reaction hierarchy"),
    "C17260": _cpd("C17260", "Glucosinolate", "Generic compound in reaction hierarchy"),
    "C17261": _cpd("C17261", "Thiohydroximic acid", "Generic compound in reaction hierarchy"),
    "C23231": _cpd("C23231", "Aldoxime", "Generic compound in reaction hierarchy"),
    "C00045": _cpd("C00045", "Amino acid", "Generic compound in reaction hierarchy"),
    "C00162": _cpd("C00162", "Fatty acid", "Generic compound in reaction hierarchy"),
    "C90010": _cpd("C90010", "Tocolate class", "Generic compound in reaction hierarchy"),
    "C90011": _cpd("C90011", "Tocolate", "Generic compound in reaction hierarchy"),
    "C00073": _cpd("C00073", "L-Methionine"),
    "C90012": _cpd("C90012", "Phenolic Feruloyl-CoA", "Generic compound in reaction hierarchy"),
}

# list/ko lines from rest.kegg.jp (2026-11-18); K99901 and the PRR7 KO line are SYNTHETIC.
LIST_KO = "\n".join([
    "K13606\tNOL, NYC1; chlorophyll(ide) b reductase [EC:1.1.1.294]",
    "K13071\tPAO, ACD1; pheophorbide a oxygenase [EC:1.14.15.17]",
    "K99901\tPAO; polyamine oxidase",
    "K09838\tZEP, ABA1; zeaxanthin epoxidase [EC:1.14.15.21]",
    "K10027\tcrtI; phytoene desaturase [EC:1.3.99.26 1.3.99.28 1.3.99.29 1.3.99.31]",
    "K01087\totsB; trehalose 6-phosphate phosphatase [EC:3.1.3.12]",
    "K13082\tDFR; bifunctional dihydroflavonol 4-reductase/flavanone 4-reductase "
    "[EC:1.1.1.219 1.1.1.234]",
    "K99902\tPRR7; synthetic pseudo-response regulator KO",
    "K99903\tM1; synthetic M1 KO",
])
# sbi:8056782 / sbi:8081366 are the real sorghum genes of K13606; the others are SYNTHETIC
LINK_KO_SBI = "\n".join([
    "sbi:8056782\tko:K13606", "sbi:8081366\tko:K13606",
    "sbi:9000001\tko:K13071", "sbi:9000002\tko:K99901",
    "sbi:9000003\tko:K09838", "sbi:9000004\tko:K01087",
])

RESPONSES = {
    "list/ath": LIST_ATH, "list/osa": LIST_OSA, "list/sbi": LIST_SBI, "list/gmx": LIST_GMX,
    "list/pop": LIST_POP, "list/compound": LIST_COMPOUND, "list/egr": LIST_EGR,
    "list/bna": LIST_BNA, "list/cann": LIST_CANN,
    "link/ko/cann": "cann:107999001\tko:K99903",
    "link/ko/ath": "\n".join(["ath:AT9G00030\tko:K05933", "ath:AT9G00040\tko:K01681",
                              "ath:AT9G00050\tko:K12345", "ath:AT9G00070\tko:K99902"]),
    "link/ko/sbi": LINK_KO_SBI, "list/ko": LIST_KO,
    "link/ko/pop": "\n".join(["pop:7464737\tko:K00487", "pop:7498118\tko:K00487",
                              "pop:7493223\tko:K09753"]),
    **{f"conv/{org}/ncbi-geneid": _conv(org) for org in CONV},
    **{f"get/cpd:{cid}": text for cid, text in ENTRIES.items()},
}


class DictFetch:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, path):
        self.calls.append(path)
        if path == "info/kegg":
            return "pathway  Release 1\n"
        if path not in self.responses:
            raise OSError(f"no fixture for {path}")
        return self.responses[path]


GENE_INFO = Path(__file__).resolve().parent / "fixtures" / "kegg" / "gene_info_tiny.tsv"


def _write_gene_info(dest: Path) -> None:
    with gzip.open(dest, "wt", encoding="utf-8") as fh:
        fh.write(GENE_INFO.read_text(encoding="utf-8"))


def _client(tmp_path):
    cache = tmp_path / "kegg"
    cache.mkdir(exist_ok=True)
    if not (cache / ncbi.GENE_INFO_FILE).is_file():
        _write_gene_info(cache / ncbi.GENE_INFO_FILE)
    return KeggClient(cache_dir=str(cache), fetch=DictFetch(RESPONSES), min_interval=0)


# --------------------------------------------------------------------------- genes

def test_gene_exact_symbol(tmp_path):
    client = _client(tmp_path)
    hit = resolve_genes("DFR", "DIHYDROFLAVONOL 4-REDUCTASE", "ath", client)
    assert hit == GeneHit(ids=frozenset({"ath:AT5G42800"}), org="ath", foreign=False, reason="",
                          via="kegg_symbol")
    # second symbol in the comma-separated list is an alias of the same gene
    assert resolve_genes("TT3", "", "ath", client).ids == frozenset({"ath:AT5G42800"})


def test_gene_symbol_matched_exactly_not_as_substring(tmp_path):
    client = _client(tmp_path)
    # "PR" is no symbol: never PRR7 (substring), never XYZ1 / AT4G99999 ("PR" only in the
    # description), and too short (< 3 characters) for the family route to PR1, PR10, PR20
    hit = resolve_genes("PR", "", "ath", client)
    assert hit.ids == frozenset()
    assert hit.reason == "gene not resolved"
    # PR1 still resolves exactly; a description without ';' carries no symbol
    assert resolve_genes("PR1", "", "ath", client).ids == frozenset({"ath:AT2G14610"})
    assert resolve_genes("PRprotein", "", "ath", client).ids == frozenset()


def test_symbol_containing_semicolon(tmp_path):
    client = _client(tmp_path)
    # "PHO1;H1; EXS ..." has the symbol PHO1;H1, not PHO1
    assert resolve_genes("PHO1", "", "ath", client).ids == frozenset({"ath:AT3G23430"})
    assert resolve_genes("PHO1;H1", "", "ath", client).ids == frozenset({"ath:AT1G68740"})


def test_shared_symbol_narrowed_by_full_name(tmp_path):
    client = _client(tmp_path)
    # three unrelated Arabidopsis genes carry the symbol PAP1
    every = resolve_genes("PAP1", "", "ath", client)
    assert len(every.ids) == 3
    # a full name equal to one gene's KEGG description keeps that gene only
    hit = resolve_genes("PAP1", "PRODUCTION OF ANTHOCYANIN PIGMENT 1 (MYB75)", "ath", client)
    assert hit.ids == frozenset({"ath:AT1G56650"})
    # a full name equal to none of them narrows nothing (paralogues stay accepted)
    assert resolve_genes("PAP1", "MYB TRANSCRIPTION FACTOR", "ath", client).ids == every.ids


def test_gene_species_prefix_stripped(tmp_path):
    client = _client(tmp_path)
    for node in ("OsLAX1", "LAX1", "lax1", "LAX-1"):
        hit = resolve_genes(node, "", "osa", client)
        assert hit.ids == frozenset({"osa:4327431"}), node
        assert hit.foreign is False
    # a prefixed symbol in the KEGG list matches its unprefixed node name too
    assert resolve_genes("bHLH123", "", "osa", client).ids == frozenset({"osa:4327431"})


def test_foreign_gene_flagged(tmp_path):
    client = _client(tmp_path)
    hit = resolve_genes("GmSGR1", "", "sbi", client)
    assert hit == GeneHit(ids=frozenset({"gmx:732647"}), org="gmx", foreign=True, reason="",
                          via="kegg_symbol")


def test_full_name_used_only_as_exact_symbol(tmp_path):
    client = _client(tmp_path)
    # a symbol-like full name (no spaces) is an alias
    assert resolve_genes("TRANSPARENT_TESTA_3_X", "TT3", "ath", client).ids == \
        frozenset({"ath:AT5G42800"})
    # a descriptive full name is never fuzzy-matched
    hit = resolve_genes("FOO", "dihydroflavonol 4-reductase", "ath", client)
    assert hit.reason == "gene not resolved"


def test_prefix_without_kegg_genome_unresolved(tmp_path):
    client = _client(tmp_path)
    assert resolve_genes("HvDFR", "", "ath", client).reason == "gene not resolved"


def test_ncbi_route_when_kegg_has_no_symbol(tmp_path):
    client = _client(tmp_path)
    # KEGG pop has no symbols; NCBI Synonyms carry 4CL1 / CCR; Ptr prefix is native to pop
    for node, gene in [("Ptr4CL1", "pop:18100511"), ("4CL1", "pop:18100511"),
                       ("CCR", "pop:7493223")]:
        hit = resolve_genes(node, "", "pop", client)
        assert hit == GeneHit(ids=frozenset({gene}), org="pop", foreign=False, reason="",
                              via="ncbi"), node
    # NCBI Symbol "LOC..." names are matched only exactly; no substring of a description
    assert resolve_genes("cinnamyl", "", "pop", client).reason == "gene not resolved"


def test_ncbi_route_only_this_taxid_and_kegg_genes(tmp_path):
    client = _client(tmp_path)
    # XYZ9 is a Brassica rapa (3711) row whose GeneID is (synthetically) in conv/pop
    assert resolve_genes("XYZ9", "", "pop", client).reason == "gene not resolved"
    # 99000003 also carries 4CL1 but has no KEGG gene: left out
    assert resolve_genes("4CL1", "", "pop", client).ids == frozenset({"pop:18100511"})


def test_ncbi_route_narrowed_by_full_name(tmp_path):
    client = _client(tmp_path)
    assert resolve_genes("CAD", "", "pop", client).ids == \
        frozenset({"pop:7490064", "pop:99000001"})
    hit = resolve_genes("CAD", "probable cinnamyl alcohol dehydrogenase", "pop", client)
    assert hit.ids == frozenset({"pop:7490064"})
    assert hit.via == "ncbi"


def test_kegg_symbol_route_first(tmp_path):
    client = _client(tmp_path)
    # KEGG's own CHI symbol (a chitinase) wins; NCBI's CHI synonym of TT5 is not consulted
    hit = resolve_genes("CHI", "", "ath", client)
    assert (hit.ids, hit.via) == (frozenset({"ath:AT2G43570"}), "kegg_symbol")
    # a name KEGG lacks falls through to NCBI Synonyms (CFI is a TT5 synonym)
    hit = resolve_genes("CFI", "", "ath", client)
    assert (hit.ids, hit.via) == (frozenset({"ath:AT3G55120"}), "ncbi")


def test_ncbi_gene_info_downloaded_once(tmp_path, monkeypatch):
    calls = []

    def fake_download(url, dest):
        calls.append(url)
        _write_gene_info(dest)

    monkeypatch.setattr(ncbi, "_http_download", fake_download)
    cache = tmp_path / "fresh"
    client = KeggClient(cache_dir=str(cache), fetch=DictFetch(RESPONSES), min_interval=0)
    assert resolve_genes("CCR", "", "pop", client).ids == frozenset({"pop:7493223"})
    assert calls == [ncbi.GENE_INFO_URL]
    assert (cache / "ncbi_gene_info_3694.tsv").is_file()
    assert (cache / ncbi.DATE_FILE).is_file()
    # later runs read only the extract, never the big file
    (cache / ncbi.GENE_INFO_FILE).unlink()
    client2 = KeggClient(cache_dir=str(cache), fetch=DictFetch(RESPONSES), min_interval=0)
    assert resolve_genes("CCR", "", "pop", client2).ids == frozenset({"pop:7493223"})
    assert calls == [ncbi.GENE_INFO_URL]


def test_ncbi_corrupt_gene_info_deleted(tmp_path):
    from kegg import KeggUnavailable
    cache = tmp_path / "corrupt"
    cache.mkdir()
    (cache / ncbi.GENE_INFO_FILE).write_bytes(b"not a gzip file")
    with pytest.raises(KeggUnavailable):
        ncbi.gene_rows(3694, str(cache))
    # the corrupt download and every half-written extract are gone: next run re-downloads
    assert not (cache / ncbi.GENE_INFO_FILE).exists()
    assert list(cache.glob("*.part")) == []
    assert list(cache.glob("ncbi_gene_info_*.tsv")) == []


def test_ncbi_unreachable_raises(tmp_path, monkeypatch):
    from kegg import KeggUnavailable

    def failing(url, dest):
        raise OSError("offline")

    monkeypatch.setattr(ncbi, "_http_download", failing)
    client = KeggClient(cache_dir=str(tmp_path / "off"), fetch=DictFetch(RESPONSES),
                        min_interval=0)
    with pytest.raises(KeggUnavailable):
        resolve_genes("CCR", "", "pop", client)
    assert list((tmp_path / "off").glob("*.part")) == []


def test_family_route_for_unnumbered_name(tmp_path):
    client = _client(tmp_path)
    # no gene is named C4H; NCBI has C4H1 and C4H2
    for node in ("C4H", "PtrC4H"):
        hit = resolve_genes(node, "cinnamate 4-hydroxylase", "pop", client)
        assert hit == GeneHit(ids=frozenset({"pop:7498118", "pop:7464737"}), org="pop",
                              foreign=False, reason="", via="family"), node


def test_family_with_mixed_kos_unresolved(tmp_path):
    client = _client(tmp_path)
    # ACO1 (ACC oxidase, K05933) and ACO2 (aconitase, K01681): unrelated homonyms
    assert resolve_genes("ACO", "", "ath", client).reason == "gene not resolved"
    # HYL1 has a KO, HYL2 has none: not one shared KO
    assert resolve_genes("HYL", "", "ath", client).reason == "gene not resolved"


def test_family_never_expands_resolved_or_numbered_names(tmp_path):
    client = _client(tmp_path)
    # resolved by an exact route: no expansion (4CL1 is not 4CL1x; CAD is not CAD2)
    hit = resolve_genes("4CL1", "", "pop", client)
    assert (hit.ids, hit.via) == (frozenset({"pop:18100511"}), "ncbi")
    hit = resolve_genes("PR1", "", "ath", client)
    assert (hit.ids, hit.via) == (frozenset({"ath:AT2G14610"}), "kegg_symbol")   # not PR10
    # a name ending in a digit never expands: PR2 does not reach PR20
    assert resolve_genes("PR2", "", "ath", client).reason == "gene not resolved"


# --------------------------------------------------------------------------- home prefixes

def test_home_prefixes_from_the_binomial():
    assert {"Eg", "Egr", "Egra", "Eucgr"} <= home_prefixes("Eucalyptus grandis")
    assert {"Bn", "Bna", "Bnap", "Brana"} <= home_prefixes("Brassica napus subsp. napus")
    assert {"Gm", "Glyma"} <= home_prefixes("Glycine max")
    # fixed-table prefixes of the species' own KEGG genome count too (Ptr, Pt -> pop)
    assert {"Pt", "Ptr"} <= home_prefixes("Populus trichocarpa")
    assert {"Mp", "Menpi"} <= home_prefixes("Mentha x piperita")   # hybrid: the epithet
    assert home_prefixes("Eucalyptus") == frozenset()
    assert home_prefixes("") == frozenset()


def test_home_prefix_gene_is_the_trait_species_own(tmp_path):
    client = _client(tmp_path)
    # Eg was a fixed "no genome" prefix: a Eucalyptus grandis network's own EgTPS1
    hit = resolve_genes("EgTPS1", "", "egr", client, species="Eucalyptus grandis")
    assert hit == GeneHit(ids=frozenset({"egr:104999001"}), org="egr", foreign=False,
                          reason="", via="kegg_symbol")
    # Bna likewise for Brassica napus; a dot after the prefix also splits
    for node in ("BnaFAE1", "Bna.FAE1"):
        hit = resolve_genes(node, "", "bna", client, species="Brassica napus")
        assert (hit.ids, hit.org, hit.foreign) == (frozenset({"bna:106999001"}), "bna", False), \
            node
    # without the species, behaviour is unchanged: BnaFAE1 is no symbol of bna
    assert resolve_genes("BnaFAE1", "", "bna", client).ids == frozenset()


def test_home_prefix_subgenome_tag_dropped(tmp_path):
    client = _client(tmp_path)
    # B. napus subgenome / chromosome tags after the home prefix: A08., C03., A.
    for node in ("BnaA08.FAE1", "BnaC03.FAE1", "BnaA.FAE1"):
        hit = resolve_genes(node, "", "bna", client, species="Brassica napus")
        assert hit == GeneHit(ids=frozenset({"bna:106999001"}), org="bna", foreign=False,
                              reason="", via="kegg_symbol"), node


def test_home_prefix_needs_three_characters_left(tmp_path):
    from kegg.names import _split_home
    # never "M1" / "D1": a 2-character rest stays part of the name
    assert _split_home("PsaD1", home_prefixes("Pisum sativum")) == (None, "PsaD1")
    assert _split_home("CaM1", home_prefixes("Capsicum annuum")) == (None, "CaM1")
    assert _split_home("CaMYB1", home_prefixes("Capsicum annuum")) == ("Ca", "MYB1")
    # the fixed-table Ca prefix does not split it either: CaM1 never meets the KO symbol M1
    client = _client(tmp_path)
    assert resolve_genes("CaM1", "", "cann", client, species="Capsicum annuum").ids == \
        frozenset()


def test_home_prefix_never_foreign_or_no_genome(tmp_path):
    from kegg.names import _not_this_species
    client = _client(tmp_path)
    hit = resolve_genes("BnaA08.FAE1", "", "bna", client, species="Brassica napus")
    assert hit.org == "bna" and hit.foreign is False
    assert _not_this_species("BnaA08.FAE1", "", home_prefixes("Brassica napus")) is False
    assert _not_this_species("BnaA08.FAE1", "") is True           # no species: as before
    # another species' prefix stays foreign (GmSGR1 in sorghum), with the species given
    hit = resolve_genes("GmSGR1", "", "sbi", client, species="Sorghum bicolor")
    assert hit.foreign is True and hit.org == "gmx"
    # Vv has no KEGG genome: still never takes ko_name in a sorghum network
    assert resolve_genes("VvNYC1", "", "sbi", client, species="Sorghum bicolor").ids == \
        frozenset()


# --------------------------------------------------------------------------- route ko_name

NYC1_GENES = frozenset({"sbi:8056782", "sbi:8081366"})


def test_ko_name_route_takes_every_trait_gene_in_the_ko(tmp_path):
    client = _client(tmp_path)
    # sorghum has no NYC1 symbol (KEGG or NCBI) and no NYC1x family: the KO symbol NYC1 names
    # K13606, and both sorghum genes in K13606 count
    for node in ("NYC1", "SbNYC1", "NOL"):
        hit = resolve_genes(node, "NON-YELLOW COLORING 1", "sbi", client)
        assert hit == GeneHit(ids=NYC1_GENES, org="sbi", foreign=False, reason="",
                              via="ko_name"), node


def test_ko_name_suffix_tiers(tmp_path):
    client = _client(tmp_path)
    # trailing paralogue number dropped (zep1 -> zep), and a separator copy suffix (NYC1-B)
    assert resolve_genes("SbZEP1", "", "sbi", client).ids == frozenset({"sbi:9000003"})
    assert resolve_genes("NYC1-B", "", "sbi", client).ids == NYC1_GENES
    # a base shorter than 3 characters never counts
    assert resolve_genes("ZE1", "", "sbi", client).ids == frozenset()


def test_ko_name_two_kos_decided_by_full_name(tmp_path):
    client = _client(tmp_path)
    # PAO names K13071 (pheophorbide a oxygenase) and K99901 (polyamine oxidase)
    hit = resolve_genes("PAO", "pheophorbide a oxygenase", "sbi", client)
    assert (hit.ids, hit.via) == (frozenset({"sbi:9000001"}), "ko_name")
    for full_name in ("", "PHEOPHORBIDE A OXYGENASE-LIKE PROTEIN"):
        assert resolve_genes("PAO", full_name, "sbi", client).ids == frozenset(), full_name


def test_ko_name_needs_a_trait_species_gene_in_the_ko(tmp_path):
    client = _client(tmp_path)
    # K10027 (crtI) has no sorghum gene
    hit = resolve_genes("CRTI", "phytoene desaturase", "sbi", client)
    assert hit.ids == frozenset() and hit.reason == "gene not resolved"


def test_ko_name_skips_microbial_and_other_species_genes(tmp_path):
    client = _client(tmp_path)
    # E. coli otsB as a transgene: never mapped to the plant's own phosphatase
    hit = resolve_genes("OTSB", "trehalose-6-phosphate phosphatase from Escherichia coli",
                        "sbi", client)
    assert hit.ids == frozenset() and hit.reason == "gene not resolved"
    # the same symbol without a microbe in its full name is the plant enzyme
    assert resolve_genes("OTSB", "", "sbi", client).ids == frozenset({"sbi:9000004"})
    # a species prefix without a KEGG genome (Vv), or of no genome here (Hv)
    for node in ("VvNYC1", "HvNYC1"):
        assert resolve_genes(node, "", "sbi", client).ids == frozenset(), node


def test_ko_name_only_after_the_other_routes(tmp_path):
    client = _client(tmp_path)
    # PRR7 has a KEGG symbol; its synthetic KO (another gene) is never consulted
    hit = resolve_genes("PRR7", "", "ath", client)
    assert (hit.ids, hit.via) == (frozenset({"ath:AT5G02810"}), "kegg_symbol")
    # ncbi and family come first too
    assert resolve_genes("CCR", "", "pop", client).via == "ncbi"
    assert resolve_genes("C4H", "", "pop", client).via == "family"


# --------------------------------------------------------------------------- compounds

def test_compound_synonym_normalised(tmp_path):
    client = _client(tmp_path)
    for node, cid in [("Coumaroyl_CoA", "C00223"), ("Feruloyl_CoA", "C00406"),
                      ("Leucocyanidin", "C05906"), ("feruloyl CoA", "C00406"),
                      ("4-coumaroylCoA", "C00223")]:
        hit = resolve_compound(node, "M", client)
        assert hit == CompoundHit(ids=frozenset({cid}), via="name", reason=""), node


def test_element_prefix_never_stripped(tmp_path):
    from kegg.names import _strip_descriptors
    assert _strip_descriptors("Mg-protoporphyrin IX") == "Mg-protoporphyrin IX"
    assert _strip_descriptors("S-Adenosyl-L-methionine") == "S-Adenosyl-L-methionine"
    assert _strip_descriptors("N-Acetylserotonin") == "N-Acetylserotonin"
    assert _strip_descriptors("(E)-4-Coumaroyl-CoA") == "Coumaroyl-CoA"
    assert _strip_descriptors("(2S)-Naringenin") == "Naringenin"
    # KEGG has only the magnesium compound: "Protoporphyrin IX" must not land on it
    client = _client(tmp_path)
    assert resolve_compound("Protoporphyrin_IX", "M", client).reason == "compound not resolved"
    assert resolve_compound("Mg_Protoporphyrin_IX", "M", client).ids == frozenset({"C03516"})


def test_compound_ambiguous_unresolved(tmp_path):
    client = _client(tmp_path)
    # "Catechol" names both C00090 and C15571 exactly
    hit = resolve_compound("Catechol", "M", client)
    assert hit.ids == frozenset()
    assert hit.reason == "compound not resolved"


def test_generic_stereo_compound_takes_usual_form(tmp_path):
    client = _client(tmp_path)
    # C01481 (generic cis/trans caffeate) is usually C01197, so both names are one compound
    hit = resolve_compound("Caffeic_Acid", "M", client)
    assert hit == CompoundHit(ids=frozenset({"C01197"}), via="name", reason="")


def test_hormone_active_forms(tmp_path):
    client = _client(tmp_path)
    for node in ("Gibberellin", "GA", "gibberellins"):
        hit = resolve_compound(node, "H", client)
        assert hit.via == "hormone_table", node
        assert hit.ids == frozenset({"C00859", "C11864", "C01699"}), node
        assert "C11868" not in hit.ids   # GA34 is inactive
    assert resolve_compound("Jasmonic_Acid", "H", client).ids == \
        frozenset({"C08491", "C18699", "C11512"})
    assert resolve_compound("ABA", "H", client).ids == frozenset({"C06082"})
    assert resolve_compound("Chlorophyll", "M", client).ids == frozenset({"C05306", "C05307"})


def test_hormone_table_shape():
    table = json.loads(Path(HORMONE_TABLE_FILE).read_text())
    for cls, row in table.items():
        assert set(row) == {"spellings", "active"}, cls
        assert row["spellings"] and row["active"], cls
        assert all(len(c) == 6 and c.startswith("C") for c in row["active"]), cls
    assert "C20693" not in table["strigolactone"]["active"]   # carlactone is a precursor


def test_class_node_unresolved(tmp_path):
    client = _client(tmp_path)
    for node in ("Flavonoids", "Flavonoid", "Sugar", "ROS"):
        hit = resolve_compound(node, "M", client)
        assert hit.ids == frozenset(), node
        assert hit.reason == "compound not resolved", node


# Compounds used by the trait species' reactions (the class route's condition).
SPECIES = frozenset({"C17259", "C17260", "C17261", "C23231", "C00045", "C00162", "C90010",
                     "C90011"})


def test_class_route_resolves_generic_used_by_species(tmp_path):
    hit = resolve_compound("Desulfoglucosinolates", "M", _client(tmp_path),
                           species_compounds=SPECIES)
    assert hit.ids == frozenset({"C17259"}) and hit.via == "kegg_class"
    assert not hit.qualifier_dropped


def test_class_route_qualifier_dropped_tagged(tmp_path):
    hit = resolve_compound("Aliphatic_Aldoximes", "M", _client(tmp_path),
                           species_compounds=SPECIES)
    assert hit.ids == frozenset({"C23231"}) and hit.qualifier_dropped


def test_class_route_needs_species_use(tmp_path):
    hit = resolve_compound("Thiohydroximates", "M", _client(tmp_path),
                           species_compounds=frozenset({"C17259"}))
    assert hit.ids == frozenset() and hit.reason == "compound not resolved"


def test_class_route_off_without_species_set(tmp_path):
    assert resolve_compound("Desulfoglucosinolates", "M", _client(tmp_path)).ids == frozenset()


def test_class_route_drops_any_leading_word(tmp_path):
    # "Phenolic" is in no list: one leading word dropped, tagged
    hit = resolve_compound("Phenolic_Aldoximes", "M", _client(tmp_path),
                           species_compounds=SPECIES)
    assert hit.ids == frozenset({"C23231"}) and hit.via == "kegg_class" and hit.qualifier_dropped
    # two leading words, hyphen between words
    hit = resolve_compound("Long-Chain_Aldoximes", "M", _client(tmp_path),
                           species_compounds=SPECIES)
    assert hit.ids == frozenset({"C23231"}) and hit.qualifier_dropped


def test_class_route_word_drop_bounded(tmp_path):
    from kegg.names import _class_forms
    # never more than two words dropped, never the last word
    assert _class_forms("Very Long Chain Aldoximes") == [
        ("Very Long Chain Aldoximes", False), ("Very Long Chain Aldoxime", False),
        ("Long Chain Aldoximes", True), ("Long Chain Aldoxime", True),
        ("Chain Aldoximes", True), ("Chain Aldoxime", True)]
    assert _class_forms("Aldoximes") == [("Aldoximes", False), ("Aldoxime", False)]
    hit = resolve_compound("Very_Long_Chain_Aldoximes", "M", _client(tmp_path),
                           species_compounds=SPECIES)
    assert hit.ids == frozenset()


def test_class_route_never_takes_a_specific_compound(tmp_path):
    # dropping to "Methionine" meets L-Methionine, a specific compound: never a class hit
    hit = resolve_compound("Chain_Elongated_Methionines", "M", _client(tmp_path),
                           species_compounds=SPECIES | {"C00073"})
    assert hit.ids == frozenset() and hit.reason == "compound not resolved"


def test_class_route_two_generics_unresolved(tmp_path):
    hit = resolve_compound("Tocolates", "M", _client(tmp_path), species_compounds=SPECIES)
    assert hit.ids == frozenset()


def test_class_route_skips_blocked_broad_class(tmp_path):
    # Amino acid (C00045) is a hub class: grounding through it would accept almost any enzyme.
    hit = resolve_compound("Amino_acids", "M", _client(tmp_path), species_compounds=SPECIES)
    assert hit.ids == frozenset() and hit.reason == "compound not resolved"


def test_trait_compound_blocked_broad_class(tmp_path):
    hit = trait_compound("Seed Fatty Acid Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset() and hit.reason == "compound not resolved"


def test_class_route_skips_hormone_nodes(tmp_path):
    hit = resolve_compound("Glucosinolates", "H", _client(tmp_path), species_compounds=SPECIES)
    assert hit.ids == frozenset()


def test_specific_compound_beats_class_route(tmp_path):
    hit = resolve_compound("p-Coumaroyl-CoA", "M", _client(tmp_path), species_compounds=SPECIES)
    assert hit.via == "name"


def test_class_route_from_full_name_head(tmp_path):
    hit = resolve_compound("DSG", "M", _client(tmp_path),
                           full_name="desulfoglucosinolates, the last intermediates",
                           species_compounds=SPECIES)
    assert hit.ids == frozenset({"C17259"}) and hit.via == "kegg_class"



def test_trait_compound_class_with_qualifier(tmp_path):
    hit = trait_compound("Aliphatic Glucosinolate Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C17260"}) and hit.via == "kegg_class" and hit.qualifier_dropped


def test_trait_compound_from_node_id_and_organ_word(tmp_path):
    hit = trait_compound("Seed_Feruloyl-CoA_Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C00406"}) and hit.via == "name"


def test_trait_compound_drops_in_species_clause(tmp_path):
    hit = trait_compound("Glucosinolate Content in Arabidopsis", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C17260"}) and hit.via == "kegg_class"
    assert hit.qualifier_dropped is False
    assert trait_compound_words("Lignin Content IN Poplar") == "Lignin"
    assert trait_compound_words("Stay Green in Sorghum") is None


def test_trait_compound_drops_any_leading_word(tmp_path):
    # organ words in no list ("Leaves", "Berry")
    hit = trait_compound("Leaves Glucosinolate Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C17260"}) and hit.via == "kegg_class"
    hit = trait_compound("Berry Feruloyl-CoA Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C00406"}) and hit.via == "name"
    assert hit.qualifier_dropped is False                  # a trait-level drop is not tagged
    # the words after the measure word are kept whole; the drop happens when resolving
    assert trait_compound_words("Leaves Glucosinolate Content") == "Leaves Glucosinolate"
    # a one-word name never loses its word (the trait-level drop splits on spaces only, so
    # "Feruloyl-CoA" is never cut to CoA here; the class route may split it, but meets only
    # Generic compounds)
    assert trait_compound_words("Feruloyl-CoA Content") == "Feruloyl-CoA"
    assert trait_compound("Feruloyl-CoA Content", _client(tmp_path), SPECIES).ids == \
        frozenset({"C00406"})


def test_trait_compound_word_drop_bounded(tmp_path):
    # three leading words before Feruloyl-CoA: only two may go (name routes)
    hit = trait_compound("Ripe Red Berry Feruloyl-CoA Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset()
    # nor through the class route: trait drops never stack on the class route's drops
    for trait in ("Ripe Red Berry Glucosinolate Content", "Very Long Chain Aldoxime Content"):
        assert trait_compound(trait, _client(tmp_path), SPECIES).ids == frozenset(), trait
    # two leading words before the class word: the class route's own drops
    hit = trait_compound("Red Berry Glucosinolate Content", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset({"C17260"}) and hit.qualifier_dropped


def test_trait_compound_specific_beats_class(tmp_path):
    # "Phenolic Feruloyl-CoA" is a (synthetic) Generic compound the species uses; dropping the
    # leading word meets the specific Feruloyl-CoA first, which wins
    hit = trait_compound("Phenolic Feruloyl-CoA Content", _client(tmp_path),
                         SPECIES | {"C90012"})
    assert hit.ids == frozenset({"C00406"}) and hit.via == "name"


def test_trait_compound_needs_measure_word(tmp_path):
    hit = trait_compound("Glucosinolate", _client(tmp_path), SPECIES)
    assert hit.ids == frozenset() and hit.reason == "trait is not a compound amount"


def test_trait_compound_unknown_compound_unresolved(tmp_path):
    assert trait_compound("Seed Oil Content", _client(tmp_path), SPECIES).ids == frozenset()

def test_cofactors():
    assert {"C00001", "C00002", "C00010", "C00080", "C00024", "C00083"} <= COFACTORS
    assert len(COFACTORS) == 24
    assert "C00223" not in COFACTORS


# --------------------------------------------------------------------------- compound routes

def test_compound_full_name_route(tmp_path):
    client = _client(tmp_path)
    acc = CompoundHit(ids=frozenset({"C01234"}), via="full_name", reason="")
    for full_name in ("1-aminocyclopropane-1-carboxylic acid, the ethylene precursor",
                      "1-aminocyclopropane-1-carboxylic acid (ethylene precursor)",
                      "1-aminocyclopropane-1-carboxylic acid"):
        assert resolve_compound("ACC", "M", client, full_name) == acc, full_name
    # without a full name nothing changes
    assert resolve_compound("ACC", "M", client).reason == "compound not resolved"


def test_compound_full_name_number_suffix(tmp_path):
    client = _client(tmp_path)
    # the node name hits only the generic plastoquinone; the full name names PQ-9 exactly
    hit = resolve_compound("Plastoquinone", "M", client, "plastoquinone-9 (PQ-9)")
    assert hit == CompoundHit(ids=frozenset({"C10385"}), via="full_name", reason="")
    # "PQ-9" -> "PQ" is too short to try
    assert resolve_compound("PQ", "M", client, "PQ-9").ids == frozenset()
    # only the shortened candidate hits, a specific compound: accepted
    assert resolve_compound("Cat", "M", client, "catechin-2") == \
        CompoundHit(ids=frozenset({"C17590"}), via="full_name", reason="")
    # only the shortened candidate hits, and it hits the generic plastoquinone: unresolved
    assert resolve_compound("PQ", "M", client, "plastoquinone-3").reason == \
        "compound not resolved"


def test_compound_full_name_list_head_only(tmp_path):
    client = _client(tmp_path)
    # a pool: "starch" is the 2nd piece of a list, never a candidate
    hit = resolve_compound("Carbohydrate", "M", client,
                           "non-structural carbohydrate (NSC) reserves, starch and soluble sugars")
    assert hit.ids == frozenset() and hit.reason == "compound not resolved"
    # a class: catechin sits in a parenthesised list, never a candidate
    hit = resolve_compound("Flavonoids", "M", client,
                           "flavonoids, including the seed-coat proanthocyanidins "
                           "(catechin, red grain pigment)")
    assert hit.ids == frozenset()
    # the head of a list does count
    assert resolve_compound("X", "M", client, "starch and soluble sugars").ids == \
        frozenset({"C00369"})


def test_compound_full_name_candidates():
    from kegg.names import _full_name_candidates
    assert _full_name_candidates("1-aminocyclopropane-1-carboxylic acid, the ethylene precursor") \
        == ["1-aminocyclopropane-1-carboxylic acid, the ethylene precursor",
            "1-aminocyclopropane-1-carboxylic acid"]
    assert _full_name_candidates("cytosolic calcium (Ca2+)") == \
        ["cytosolic calcium (Ca2+)", "cytosolic calcium", "Ca2+"]
    assert "catechin" not in _full_name_candidates("flavonoids (catechin, red grain pigment)")
    assert _full_name_candidates("") == []


def test_compound_name_route_first(tmp_path):
    client = _client(tmp_path)
    # a resolving node name never reads its full name
    hit = resolve_compound("Leucocyanidin", "M", client, "1-aminocyclopropane-1-carboxylic acid")
    assert hit == CompoundHit(ids=frozenset({"C05906"}), via="name", reason="")


def test_compound_specific_form(tmp_path):
    client = _client(tmp_path)
    # Glutamate ties KEGG's unspecified C00302 with L-glutamate, which lists the bare name
    assert resolve_compound("Glutamate", "M", client) == \
        CompoundHit(ids=frozenset({"C00025"}), via="specific_form", reason="")
    # two specific forms list the bare name: unresolved
    assert resolve_compound("Serinol", "M", client).reason == "compound not resolved"
    # alpha- is no stereo form: a tie with an alpha- compound stays unresolved
    assert resolve_compound("Tocol", "M", client).reason == "compound not resolved"
    # also applied to full-name candidates (reported as the full_name route)
    assert resolve_compound("Glu", "M", client, "glutamate") == \
        CompoundHit(ids=frozenset({"C00025"}), via="full_name", reason="")
