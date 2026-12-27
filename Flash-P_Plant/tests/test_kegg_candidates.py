"""Candidate lists for the KEGG name resolver (``kegg.candidates``).

KEGG answers are served by the fake fetch of test_kegg_names (its RESPONSES, extended here).
Copied from rest.kegg.jp on 2026-11-19: fixtures/kegg/find_ath_PAL.txt (``find/ath/PAL``),
fixtures/kegg/find_compound_fatty_acid.txt (``find/compound/fatty+acid``), the
``find/ath/phenylalanine+ammonia-lyase``, ``find/compound/Cineole`` and
``find/compound/desulfoglucosinolate`` lines below, the K10775 ``list/ko`` line and the ath genes
of K10775 (``link/ath/ko:K10775``), and which compounds are Generic (COMMENT of ``get/cpd:<id>``).
``find/compound/Desulfoglucosinolates`` and ``find/compound/Fatty+Acids`` are empty on KEGG too
(KEGG find does not match a plural). The bna lines and the PAL list/ath positions are SYNTHETIC.
Synthetic additions for the fix round: the K22013 (SGR) KO links of gmx/sbi, the 404 answer
for a find query, and the find answers with parentheses or "/" removed. No test touches the
network.
"""
import io
import urllib.error
from pathlib import Path

import pytest

import kegg.candidates as kc
from kegg import KeggClient, KeggUnavailable, ncbi
from kegg.candidates import MAX_CANDIDATES, Candidate, compound_candidates, expand, \
    gene_candidates
from kegg.names import BLOCKED_CLASSES, CompoundHit
from test_kegg_names import ENTRIES, LIST_ATH, LIST_KO, LINK_KO_SBI, RESPONSES, DictFetch, \
    _cpd, _write_gene_info

KEGG_FIX = Path(__file__).resolve().parent / "fixtures" / "kegg"

PAL_GENES = {"ath:AT2G37040": "PAL1; PHE ammonia lyase 1",
             "ath:AT3G53260": "PAL2; phenylalanine ammonia-lyase 2",
             "ath:AT5G04230": "PAL3; phenyl alanine ammonia-lyase 3",
             "ath:AT3G10340": "PAL4; phenylalanine ammonia-lyase 4"}

FIND_CINEOLE = "\n".join([
    "C00848\t6-Oxocineole; (1R,4S)-1,3,3-Trimethyl-2-oxabicyclo[2.2.2]octan-6-one; "
    "2-Oxo-1,8-cineole",
    "C03092\t6-endo-Hydroxycineole; 2-endo-Hydroxy-1,8-cineole; "
    "(1R,4S,6R)-1,3,3-Trimethyl-2-oxabicyclo[2.2.2]octan-6-ol",
    "C09844\t1,8-Cineole; 1,8-Cineol; Eucalyptol; 1,3,3-Trimethyl-2-oxabicyclo[2.2.2]octane",
    "C16909\t1,4-Cineole; 1,4-Epoxy-p-menthane",
    "C20326\t2-exo-Hydroxy-1,8-cineole",
])
FIND_DESULFO = "\n".join([
    "C01069\tBenzyl-desulfoglucosinolate; Desulfoglucotropeolin",
    "C16517\tIndolylmethyl-desulfoglucosinolate; Desulfoglucobrassicin",
    "C17244\t3-Methylthiopropyl-desulfoglucosinolate",
    "C17248\t4-Methylthiobutyl-desulfoglucosinolate",
    "C17259\tdesulfo-Glucosinolate; Desulfoglucosinolate",
    "C21650\t7-Methylthioheptyl-desulfoglucosinolate",
    "C21746\t8-Methylthiooctyl-desulfoglucosinolate",
    "C21872\tAliphatic desulfoglucosinolate; omega-(Methylthio)alkylhydroximate S-glucoside",
])
FIND_FATTY = (KEGG_FIX / "find_compound_fatty_acid.txt").read_text()
# Compounds of the find answers above that KEGG marks Generic (get/cpd COMMENT, 2026-11-19);
# of the fatty acid hits only C03547 (omega-Hydroxy fatty acid) is not.
GENERIC = {"C17259", "C21872"} | {line.split("\t")[0] for line in FIND_FATTY.splitlines()
                                  if not line.startswith("C03547")}


def _entries(find_text):
    out = {}
    for line in find_text.splitlines():
        cid, _, names = line.partition("\t")
        if cid in ENTRIES:
            continue
        comment = "Generic compound in reaction hierarchy" if cid in GENERIC else ""
        out[f"get/cpd:{cid}"] = _cpd(cid, names.split("; ")[0], comment)
    return out


KEGG = {
    **RESPONSES,
    "list/ath": LIST_ATH + "\n" + "\n".join(
        f"{gid}\tCDS\t9:1..2\t{field}" for gid, field in PAL_GENES.items()),
    "link/ko/ath": RESPONSES["link/ko/ath"] + "\n" + "\n".join(
        f"{gid}\tko:K10775" for gid in PAL_GENES),
    "list/ko": LIST_KO + "\nK10775\tPAL; phenylalanine ammonia-lyase [EC:4.3.1.24]"
               "\nK22013\tSGR, NYE; magnesium dechelatase [EC:4.99.1.10]",
    # SYNTHETIC: soybean SGR1 in K22013 (a sorghum gene too); SGR2 in a KO sorghum lacks
    "link/ko/gmx": "gmx:732647\tko:K22013\ngmx:732541\tko:K99999",
    "link/ko/sbi": LINK_KO_SBI + "\nsbi:8081570\tko:K22013",
    "find/sbi/GmSGR1": "", "find/sbi/GmSGR2": "",
    "find/ath/ZEP": "", "find/sbi/ZEP": "",
    "find/ath/DFR": "ath:AT5G42800\tDFR, TT3; dihydroflavonol 4-reductase",
    "find/ath/dihydroflavonol+4-reductase+flavanone+4-reductase": "",
    "find/ath/phenylalanine+ammonia-lyase+%28PAL%29": "",
    "find/ath/PAL": (KEGG_FIX / "find_ath_PAL.txt").read_text(),
    "find/ath/phenylalanine+ammonia-lyase": "\n".join(
        f"{gid}\t{PAL_GENES[gid]}" for gid in
        ("ath:AT2G37040", "ath:AT3G10340", "ath:AT3G53260", "ath:AT5G04230")),
    "find/bna/FAE1": "bna:106999001\tFAE1; synthetic 3-ketoacyl-CoA synthase\n"
                     "bna:106999002\tsynthetic FAE1-like protein",
    "find/bna/fatty+acid+elongation+1": "",
    "link/ko/bna": "bna:106999999\tko:K99999",   # SYNTHETIC: no KO for the FAE1 genes
    "find/compound/Cineole": FIND_CINEOLE,
    "find/compound/Desulfoglucosinolates": "",
    "find/compound/Desulfoglucosinolate": FIND_DESULFO,
    "find/compound/desulfoglucosinolate": FIND_DESULFO,
    "find/compound/Fatty+Acids": "",
    "find/compound/fatty+acid": FIND_FATTY,
    **_entries(FIND_CINEOLE), **_entries(FIND_DESULFO), **_entries(FIND_FATTY),
}


def _client(tmp_path, fetch=None, sub="kegg"):
    """A client on its own cache dir ``sub`` (with the NCBI extract, so nothing downloads)."""
    cache = tmp_path / sub
    cache.mkdir(exist_ok=True)
    if not (cache / ncbi.GENE_INFO_FILE).is_file():
        _write_gene_info(cache / ncbi.GENE_INFO_FILE)
    return KeggClient(cache_dir=str(cache), fetch=fetch or DictFetch(KEGG), min_interval=0)


def _by_id(candidates):
    return {c.id: c for c in candidates}


# --------------------------------------------------------------------------- genes

def test_fae1_bna_gene_from_rules_and_kegg_find(tmp_path):
    client = _client(tmp_path)
    found = gene_candidates("FAE1", "fatty acid elongation 1", "bna", client,
                            species="Brassica napus")
    assert [c.id for c in found] == ["bna:106999001", "bna:106999002"]
    fae1 = found[0]
    assert fae1.kind == "gene"
    assert fae1.sources[0] == "rules" and "kegg_find" in fae1.sources
    assert fae1.label == "FAE1"
    assert fae1.description == "synthetic 3-ketoacyl-CoA synthase"
    assert found[1].sources == ("kegg_find",)


def test_pal_ath_gives_the_pal_ko_first(tmp_path):
    client = _client(tmp_path)
    found = gene_candidates("PAL", "phenylalanine ammonia-lyase", "ath", client)
    first = found[0]
    assert first == Candidate(id="ko:K10775", kind="ko", label="PAL",
                              description="phenylalanine ammonia-lyase",
                              sources=first.sources)
    assert first.sources[0] == "rules" and "ko_list" in first.sources
    assert len(found) <= MAX_CANDIDATES == 20
    assert len({c.id for c in found}) == len(found)   # deduplicated
    # all four PAL genes are listed (paralogue symbols are exact hits), right after the KO
    ids = [c.id for c in found]
    assert set(PAL_GENES) <= set(ids)
    assert set(ids[1:5]) == set(PAL_GENES)
    genes = [c for c in found if c.kind == "gene"]
    assert all(c.sources == ("kegg_find",) for c in genes)


def test_full_name_hits_before_node_name_hits_in_the_rest_tier(tmp_path):
    kegg = dict(KEGG)
    kegg["find/ath/PAC"] = "ath:AT1G06515\ttransmembrane protein, putative (DUF3317)"
    kegg["find/ath/pale+cress"] = "ath:AT2G46930\tPectinacetylesterase family protein"
    client = _client(tmp_path, DictFetch(kegg))
    found = gene_candidates("PAC", "pale cress", "ath", client)
    assert [c.id for c in found] == ["ath:AT2G46930", "ath:AT1G06515"]


def test_parenthesised_text_dropped_from_find_queries(tmp_path):
    client = _client(tmp_path)
    found = gene_candidates("PAL", "phenylalanine ammonia-lyase (PAL)", "ath", client)
    calls = client._fetch.calls
    assert "find/ath/phenylalanine+ammonia-lyase+%28PAL%29" in calls
    assert "find/ath/phenylalanine+ammonia-lyase" in calls
    assert "ath:AT5G04230" in {c.id for c in found}   # PAL3: only in the full-name answer


def test_slash_in_full_name_is_a_space(tmp_path):
    client = _client(tmp_path)
    found = gene_candidates("DFR", "dihydroflavonol 4-reductase/flavanone 4-reductase", "ath",
                            client)
    assert "find/ath/dihydroflavonol+4-reductase+flavanone+4-reductase" in client._fetch.calls
    assert not any("%2F" in call for call in client._fetch.calls)
    assert found[0].id == "ath:AT5G42800"


class _Http404(DictFetch):
    """An HTTP error (404 by default) for the paths in ``missing``, as KEGG answers a query it
    cannot parse."""

    def __init__(self, responses, missing, code=404):
        super().__init__(responses)
        self.missing = missing
        self.code = code

    def __call__(self, path):
        if path in self.missing:
            self.calls.append(path)
            raise urllib.error.HTTPError(path, self.code, "error", {}, io.BytesIO(b""))
        return super().__call__(path)


def test_http_4xx_on_a_find_query_is_no_hit_elsewhere_unavailable(tmp_path):
    kegg = {k: v for k, v in KEGG.items() if k != "find/ath/DFR"}
    client = _client(tmp_path, _Http404(kegg, {"find/ath/DFR"}), "a")
    found = gene_candidates("DFR", "", "ath", client)
    assert [c.id for c in found] == ["ath:AT5G42800"]   # the rules hit only
    # a 404 on any other path is still KEGG unavailable
    kegg = {k: v for k, v in KEGG.items() if k != "list/ath"}
    client = _client(tmp_path, _Http404(kegg, {"list/ath"}), "b")
    with pytest.raises(KeggUnavailable):
        gene_candidates("DFR", "", "ath", client)


@pytest.mark.parametrize("code,no_hit", [(400, True), (404, True), (403, False),
                                         (429, False), (500, False)])
def test_only_400_and_404_on_a_find_query_are_no_hit(tmp_path, code, no_hit):
    kegg = {k: v for k, v in KEGG.items() if k != "find/ath/DFR"}
    client = _client(tmp_path, _Http404(kegg, {"find/ath/DFR"}, code), f"c{code}")
    if no_hit:
        assert [c.id for c in gene_candidates("DFR", "", "ath", client)] == ["ath:AT5G42800"]
    else:   # forbidden, rate-limited or a server error: KEGG unavailable, never "no hit"
        with pytest.raises(KeggUnavailable):
            gene_candidates("DFR", "", "ath", client)


def test_foreign_rules_hit_becomes_the_shared_ko(tmp_path):
    client = _client(tmp_path)
    found = gene_candidates("GmSGR1", "", "sbi", client)
    assert [c.id for c in found] == ["ko:K22013"]
    assert found[0].kind == "ko" and found[0].sources[0] == "rules"
    assert "rules_foreign:gmx" in found[0].sources        # read as kegg_ground's foreign tag
    assert expand(found[0], "sbi", client) == frozenset({"sbi:8081570"})
    # a foreign gene whose KO has no sorghum gene gives nothing, never a gmx: id
    assert gene_candidates("GmSGR2", "", "sbi", client) == []


def test_ko_listed_only_when_org_has_a_gene_in_it(tmp_path):
    client = _client(tmp_path)
    # K09838 (ZEP) has a sorghum gene and no Arabidopsis gene in the fixture
    assert "ko:K09838" in {c.id for c in gene_candidates("ZEP", "", "sbi", client)}
    assert "ko:K09838" not in {c.id for c in gene_candidates("ZEP", "", "ath", client)}


def test_gene_labels_and_descriptions_are_trimmed(tmp_path):
    client = _client(tmp_path)
    for c in gene_candidates("PAL", "phenylalanine ammonia-lyase", "ath", client):
        assert len(c.label) <= 120 and len(c.description) <= 160


def test_exact_symbol_hit_before_other_find_hits(tmp_path):
    client = _client(tmp_path)
    # find/ath/PAL lists AT1G63680 (MURE) before AT2G48120 (PAC); a node named PAC puts its
    # exact symbol hit first. "PAC" alone finds nothing in the rules (no fixture full name).
    kegg = dict(KEGG)
    kegg["find/ath/PAC"] = (
        "ath:AT1G63680\tMURE; ALBINO OR PALE-GREEN 13\n"
        "ath:AT2G48120\tPAC; pale cress protein (PAC)")
    client = _client(tmp_path, DictFetch(kegg), "pac")
    found = gene_candidates("PAC", "", "ath", client)
    assert [c.id for c in found] == ["ath:AT2G48120", "ath:AT1G63680"]


def test_expand_ko_gives_every_org_gene_in_it(tmp_path):
    client = _client(tmp_path)
    ko = Candidate("ko:K10775", "ko", "PAL", "phenylalanine ammonia-lyase", ("ko_list",))
    assert expand(ko, "ath", client) == frozenset(PAL_GENES)
    gene = Candidate("ath:AT2G37040", "gene", "PAL1", "", ("kegg_find",))
    assert expand(gene, "ath", client) == frozenset({"ath:AT2G37040"})


# The sulfotransferase lines are real (rest.kegg.jp list/ko, link/ko/ath, list/ath, as cached
# 2026-11-19); the find answers of the SOT_DS queries are SYNTHETIC (empty).
SOT_KO = ("K11821\tST5A, SOT16; aromatic desulfoglucosinolate sulfotransferase [EC:2.8.2.24]\n"
          "K22321\tST5B_C, SOT18_17; aliphatic desulfoglucosinolate sulfotransferase "
          "[EC:2.8.2.38]\n"
          "K05278\tFLS; flavonol synthase [EC:1.14.20.6]")
SOT_LINK = "ath:AT1G18590\tko:K22321\nath:AT1G74090\tko:K22321\nath:AT1G74100\tko:K11821\n" \
           "ath:AT5G08640\tko:K05278"
SOT_GENES = ("ath:AT1G18590\tCDS\t1:6398531..6400029\tSOT17; sulfotransferase 17\n"
             "ath:AT1G74090\tCDS\t1:27862814..27864193\tSOT18; desulfo-glucosinolate "
             "sulfotransferase 18\n"
             "ath:AT1G74100\tCDS\t1:complement(27864345..27865694)\tSOT16; sulfotransferase 16")
SOT_KEGG = {**KEGG, "list/ko": KEGG["list/ko"] + "\n" + SOT_KO,
            "link/ko/ath": KEGG["link/ko/ath"] + "\n" + SOT_LINK,
            "list/ath": KEGG["list/ath"] + "\n" + SOT_GENES}


class _EmptyFind(DictFetch):
    """``DictFetch`` with every find query outside the responses answering empty."""

    def __call__(self, path):
        if path.startswith("find/") and path not in self.responses:
            self.calls.append(path)
            return ""
        return super().__call__(path)


def test_family_node_lists_its_kos_by_definition_and_slash_symbols(tmp_path):
    client = _client(tmp_path, _EmptyFind(SOT_KEGG))
    found = gene_candidates("SOT_DS", "SOT16/17/18 desulfoglucosinolate sulfotransferases",
                            "ath", client)
    ids = [c.id for c in found]
    assert "ko:K11821" in ids and "ko:K22321" in ids
    by_id = _by_id(found)
    assert by_id["ko:K22321"].label == "ST5B_C, SOT18_17"
    assert by_id["ko:K11821"].description == "aromatic desulfoglucosinolate sulfotransferase"
    assert "ko:K05278" not in ids          # a definition without every content word
    # SOT16 (split from "SOT16/17/18") is K11821's symbol: an exact KO
    assert ids.index("ko:K11821") < ids.index("ko:K22321")


def test_slash_joined_symbols_split():
    assert kc._slash_symbols("SOT16/17/18 desulfoglucosinolate sulfotransferases") == \
        ["SOT16", "SOT17", "SOT18"]
    assert kc._slash_symbols("PAL1/2") == ["PAL1", "PAL2"]
    assert kc._slash_symbols("PAL1/PAL2 (phenylalanine ammonia-lyase)") == ["PAL1", "PAL2"]
    assert kc._slash_symbols("dihydroflavonol 4-reductase/flavanone 4-reductase") == []
    assert kc._slash_symbols("") == []


def test_definition_containment_words():
    words = kc._content_words("SOT16/17/18 desulfoglucosinolate sulfotransferases")
    assert words == {"desulfoglucosinolate", "sulfotransferase"}
    assert kc._content_words("phenylalanine ammonia-lyase (PAL) 1") == \
        {"phenylalanine", "ammonialyase"}
    assert kc._content_words("desulfo-glucosinolate sulfotransferase 18") == \
        {"desulfoglucosinolate", "sulfotransferase"}


def test_definition_containment_at_most_five_org_kos(tmp_path):
    lines = [f"K9{i:04d}\tX{i}; desulfoglucosinolate sulfotransferase variant {i}"
             for i in range(8)]                                           # SYNTHETIC
    links = [f"ath:AT9G9{i:04d}\tko:K9{i:04d}" for i in range(7)]          # K90007: no gene
    kegg = {**SOT_KEGG, "list/ko": SOT_KEGG["list/ko"] + "\n" + "\n".join(lines),
            "link/ko/ath": SOT_KEGG["link/ko/ath"] + "\n" + "\n".join(links)}
    client = _client(tmp_path, _EmptyFind(kegg))
    found = gene_candidates("SOT_DS", "desulfoglucosinolate sulfotransferase", "ath", client)
    contained = [c.id for c in found if c.id.startswith("ko:K9")]
    assert len(contained) <= 5 and "ko:K90007" not in contained
    # the closest definitions (fewest extra words) first: the two real KOs are listed
    assert {"ko:K11821", "ko:K22321"} <= {c.id for c in found}


def test_kos_of_find_hits_listed_before_rest_genes(tmp_path):
    kegg = {**SOT_KEGG, "find/ath/FOO1": "ath:AT5G08640\tFLS1, FLS; flavonol synthase 1"}
    client = _client(tmp_path, _EmptyFind(kegg))
    found = gene_candidates("FOO1", "", "ath", client)
    assert [c.id for c in found] == ["ko:K05278", "ath:AT5G08640"]
    assert found[0].kind == "ko" and found[0].sources == ("kegg_find",)


def test_exact_ko_before_exact_gene(tmp_path, monkeypatch):
    from kegg.names import GeneHit
    monkeypatch.setattr(kc, "resolve_genes",
                        lambda *a, **k: GeneHit(frozenset(), "ath", False, "none"))
    kegg = {**SOT_KEGG, "find/ath/SOT16": "ath:AT1G74100\tSOT16; sulfotransferase 16"}
    client = _client(tmp_path, _EmptyFind(kegg))
    found = gene_candidates("SOT16", "", "ath", client)
    assert [c.id for c in found] == ["ko:K11821", "ath:AT1G74100"]


# ----------------------------------------------------------------------- compounds

def test_cineole_from_kegg_find(tmp_path):
    client = _client(tmp_path)
    found = _by_id(compound_candidates("Cineole", "", client, frozenset()))
    cineole = found["cpd:C09844"]
    assert cineole.kind == "compound"
    assert cineole.label.startswith("1,8-Cineole")
    assert "kegg_find" in cineole.sources
    assert expand(cineole, "ath", client) == frozenset({"C09844"})


def test_desulfoglucosinolate_class_only_when_species_uses_it(tmp_path):
    client = _client(tmp_path)
    used = compound_candidates("Desulfoglucosinolates", "", client, frozenset({"C17259"}))
    assert (used[0].id, used[0].kind) == ("cpd:C17259", "class")
    assert [c.id for c in used if c.kind == "class"] == ["cpd:C17259"]
    assert used[0].sources[0] == "rules"
    assert expand(used[0], "ath", client) == frozenset({"C17259"})

    # unused class: not listed; the plural finds nothing in KEGG, its singular lists the
    # specific desulfoglucosinolates
    client = _client(tmp_path, sub="unused")
    unused = _by_id(compound_candidates("Desulfoglucosinolates", "", client, frozenset()))
    assert "cpd:C17259" not in unused and "cpd:C21872" not in unused
    assert {"cpd:C01069", "cpd:C16517", "cpd:C17244", "cpd:C17248"} <= set(unused)
    assert all(c.kind == "compound" for c in unused.values())
    assert "find/compound/Desulfoglucosinolate" in client._fetch.calls


def test_find_lists_classes_only_when_species_uses_them(tmp_path):
    client = _client(tmp_path)
    found = _by_id(compound_candidates("Desulfoglucosinolates", "desulfoglucosinolate", client,
                                       frozenset({"C21872"})))
    assert "cpd:C17259" not in found          # Generic, not used by the species
    assert found["cpd:C21872"].kind == "class"
    assert found["cpd:C17244"].kind == "compound"
    assert all(c.kind == "compound" for cid, c in found.items() if cid != "cpd:C21872")


def test_fatty_acids_never_lists_the_blocked_class(tmp_path):
    client = _client(tmp_path)
    every = frozenset(line.split("\t")[0] for line in FIND_FATTY.splitlines())
    assert "C00162" in every and "C00162" in BLOCKED_CLASSES
    found = compound_candidates("Fatty_Acids", "fatty acid", client, every)
    ids = [c.id for c in found]
    assert "cpd:C00162" not in ids
    assert "cpd:C00638" in ids and "cpd:C03547" in ids
    assert len(found) <= MAX_CANDIDATES
    for c in found:
        assert len(c.label) <= 120 and len(c.description) <= 160


def test_blocked_or_unused_class_from_rules_hit_dropped(tmp_path, monkeypatch):
    client = _client(tmp_path)
    monkeypatch.setattr(kc, "resolve_compound", lambda *a, **k: CompoundHit(
        ids=frozenset({"C00162", "C17259", "C21872"}), via="kegg_class", reason=""))
    found = compound_candidates("Cineole", "", client, frozenset({"C00162", "C21872"}))
    ids = {c.id for c in found}
    assert "cpd:C00162" not in ids        # blocked, though the species uses it
    assert "cpd:C17259" not in ids        # not used by the species
    assert "cpd:C21872" in ids and "rules" in _by_id(found)["cpd:C21872"].sources


def test_expand_rejects_an_unknown_kind(tmp_path):
    client = _client(tmp_path)
    with pytest.raises(ValueError):
        expand(Candidate("x:1", "pathway", "", "", ()), "ath", client)
