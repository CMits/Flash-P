"""Pathway-walk matcher (``kegg.match.match_edge``): edge kinds, <= 3 reaction steps, reasons.

Graphs are either hand-built ``SpeciesGraph`` objects (real KEGG compound and reaction ids,
reaction sides as KEGG draws them) or parsed from the saved KGML fixtures:
ath00941 (flavonoid; DFR R03123, FLS R03126, CHI R01942) and ath00860 (porphyrin; trimmed
2026-11-18 to the chlorophyll a breakdown reactions R05618 CLH, R08584/R09033 SGR,
R08921 PAO, R09032 RCCR). No test touches the network.
"""
from pathlib import Path

import pytest

from kegg import Reaction, SpeciesGraph, parse_kgml
from kegg.match import (NO_MATCH, OUT_OF_SCOPE, SIGN_CONTRADICTS, MatchResult,
                        match_edge)
from kegg.names import CompoundHit, GeneHit

KEGG_FIX = Path(__file__).resolve().parent / "fixtures" / "kegg"

# KEGG compound ids
PHE, CINNAMATE, COUMARATE, COUMAROYL_COA = "C00079", "C00423", "C00811", "C00223"
NARINGENIN_CHALCONE, NARINGENIN = "C06561", "C00509"
DIHYDROKAEMPFEROL, LEUCOPELARGONIDIN, KAEMPFEROL = "C00974", "C03648", "C05903"
CHL_A, CHLIDE_A, PHEOPHORBIDE_A, RCC = "C05306", "C02139", "C18021", "C18022"
NADPH, NADP = "C00005", "C00006"

DFR, FLS1, F3H = "ath:AT5G42800", "ath:AT5G08640", "ath:AT3G51240"
PAL1, C4H, CL4 = "ath:AT2G37040", "ath:AT2G30490", "ath:AT1G51680"
PAO = "ath:AT3G44880"


def gene(*ids):
    return GeneHit(ids=frozenset(ids), org="ath", foreign=False, reason="", via="kegg_symbol")


def cpd(*ids):
    return CompoundHit(ids=frozenset(ids), via="name", reason="")


def graph(*reactions: Reaction) -> SpeciesGraph:
    g = SpeciesGraph(org="ath")
    for r in reactions:
        g.reactions[r.rid] = r
        for gid in r.genes:
            g.by_gene.setdefault(gid, set()).add(r.rid)
    return g


def rxn(rid, substrates, products, genes, reversible=False):
    return Reaction(rid=rid, substrates=frozenset(substrates), products=frozenset(products),
                    reversible=reversible, genes=frozenset(genes), maps=frozenset({"ath00940"}))


def kgml_graph(*names: str) -> SpeciesGraph:
    reactions = []
    for name in names:
        parsed, _ = parse_kgml((KEGG_FIX / name).read_text(), "ath")
        reactions.extend(parsed)
    return graph(*reactions)


# Phenylpropanoid entry (ath00940) and chalcone synthase (ath00941), real reaction ids.
PHENYLPROPANOID = graph(
    rxn("R00697", {PHE}, {CINNAMATE, "C00014"}, {PAL1}),                       # PAL
    rxn("R02253", {CINNAMATE, NADPH, "C00007"}, {COUMARATE, NADP}, {C4H}),     # C4H
    rxn("R01616", {COUMARATE, "C00010", "C00002"}, {COUMAROYL_COA}, {CL4}),   # 4CL
    rxn("R01613", {COUMAROYL_COA, "C00083"}, {NARINGENIN_CHALCONE}, {"ath:AT5G13930"}),  # CHS
    rxn("R05039", {NARINGENIN, "C00026", "C00007"}, {DIHYDROKAEMPFEROL, "C00042", "C00011"}, {F3H}),  # F3H
)


def test_dfr_leucopelargonidin_one_step():
    # The fixture's DFR reaction is the dihydrokaempferol -> leucopelargonidin one (R03123).
    g = kgml_graph("ath00941.kgml.xml")
    result = match_edge("G", "M", 1, gene(DFR), cpd(LEUCOPELARGONIDIN), g)
    assert result == MatchResult(ok=True, kind="enzyme_product", steps=1,
                                 reactions=("R03123",), intermediates=(), genes=(DFR,),
                                 reversible=False, reason="", also_opposite=False)


def test_pal_coumaroyl_coa_three_steps():
    result = match_edge("G", "M", 1, gene(PAL1), cpd(COUMAROYL_COA), PHENYLPROPANOID)
    assert result.ok and result.kind == "enzyme_product"
    assert result.steps == 3
    assert result.reactions == ("R00697", "R02253", "R01616")
    assert result.intermediates == (CINNAMATE, COUMARATE)
    assert result.genes == (PAL1,)
    assert not result.reversible


def test_four_steps_rejected():
    # PAL -> cinnamate -> p-coumarate -> p-coumaroyl-CoA -> naringenin chalcone: 4 reactions.
    result = match_edge("G", "M", 1, gene(PAL1), cpd(NARINGENIN_CHALCONE), PHENYLPROPANOID)
    assert not result.ok and result.reason == NO_MATCH == "no matching reaction"
    # The same walk is accepted when the limit allows it (the limit, not the path, rejects).
    assert match_edge("G", "M", 1, gene(PAL1), cpd(NARINGENIN_CHALCONE), PHENYLPROPANOID,
                      max_steps=4).steps == 4


def test_metabolite_to_metabolite_downstream():
    result = match_edge("M", "M", 1, cpd(PHE), cpd(COUMAROYL_COA), PHENYLPROPANOID)
    assert result.ok and result.kind == "substrate_product" and result.steps == 3
    assert result.intermediates == (CINNAMATE, COUMARATE) and result.genes == ()
    # upstream of the source is not downstream
    assert match_edge("M", "M", 1, cpd(COUMAROYL_COA), cpd(PHE),
                      PHENYLPROPANOID).reason == NO_MATCH


def test_catabolic_enzyme_upstream_substrate():
    # Real ath00860: chlorophyll a -(CLH)-> chlorophyllide a -(SGR)-> pheophorbide a -(PAO)->
    # red chlorophyll catabolite. Chlorophyll a is two reactions upstream of PAO's substrate.
    g = kgml_graph("ath00860.kgml.xml")
    result = match_edge("G", "M", -1, gene(PAO), cpd(CHL_A), g)
    assert result.ok and result.kind == "enzyme_substrate"
    assert result.steps == 3
    assert result.reactions == ("R05618", "R09033", "R08921")
    assert result.intermediates == (CHLIDE_A, PHEOPHORBIDE_A)
    assert result.genes == (PAO,)
    # PAO's direct substrate: one step
    assert match_edge("G", "M", -1, gene(PAO), cpd(PHEOPHORBIDE_A), g).steps == 1
    # PAO -> its product is a sign contradiction for an inhibition edge
    assert match_edge("G", "M", -1, gene(PAO), cpd(RCC), g).reason == SIGN_CONTRADICTS


def test_upstream_compound_with_plus_rejected():
    result = match_edge("G", "M", 1, gene(F3H), cpd(NARINGENIN), PHENYLPROPANOID)
    assert not result.ok and result.reason == SIGN_CONTRADICTS == "sign contradicts reaction"


def test_other_branch_rejected():
    # FLS1 and DFR share dihydrokaempferol; FLS1 makes kaempferol, leucopelargonidin is DFR's branch.
    g = kgml_graph("ath00941.kgml.xml")
    result = match_edge("G", "M", 1, gene(FLS1), cpd(LEUCOPELARGONIDIN), g)
    assert not result.ok and result.reason == NO_MATCH


def test_cofactor_not_a_bridge():
    g = graph(rxn("R1", {"C90001", NADP}, {"C90002", NADPH}, {"ath:G1"}),
              rxn("R2", {NADPH, "C90003"}, {"C90004", NADP}, {"ath:G2"}))
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90004"), g).reason == NO_MATCH
    assert match_edge("M", "M", 1, cpd("C90001"), cpd("C90004"), g).reason == NO_MATCH
    # a cofactor is never the matched compound either
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd(NADPH), g).reason == NO_MATCH


def test_reversible_flagged():
    forward = rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"})
    drawn_back = rxn("R2", {"C90003"}, {"C90002"}, {"ath:G2"}, reversible=True)
    g = graph(forward, drawn_back)
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90003"), g)
    assert result.ok and result.reversible and result.reactions == ("R1", "R2")
    # an irreversible reaction is never crossed backwards
    g_irrev = graph(forward, rxn("R2", {"C90003"}, {"C90002"}, {"ath:G2"}))
    assert match_edge("M", "M", 1, cpd("C90001"), cpd("C90003"), g_irrev).reason == NO_MATCH
    # a forward-only path is not flagged
    assert not match_edge("M", "M", 1, cpd("C90003"), cpd("C90002"), g).reversible


def test_compound_on_both_sides_treated_as_reversible():
    # A merged reaction whose sides share a compound (missed flip in map merging): crossed
    # C90003 -> C90001 backwards, then on to C90004. Nothing leads back, so the edge stands.
    g = graph(rxn("R1", {"C90001", "C90002"}, {"C90002", "C90003"}, {"ath:G1"}),
              rxn("R2", {"C90001"}, {"C90004"}, {"ath:G2"}))
    result = match_edge("M", "M", 1, cpd("C90003"), cpd("C90004"), g)
    assert result.ok and result.reversible and result.reactions == ("R1", "R2")


def test_shortest_path_wins_then_fewer_backward_then_reaction_id():
    g = graph(rxn("R9", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R5", {"C90002"}, {"C90001"}, {"ath:G1"}, reversible=True),
              rxn("R7", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R3", {"C90001"}, {"C90009"}, {"ath:G1"}),
              rxn("R4", {"C90009"}, {"C90002"}, {"ath:G1"}))
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90002"), g)
    assert result.steps == 1 and result.reactions == ("R7",) and not result.reversible


def test_paralogs_any_gene_matches_and_matching_genes_recorded():
    g = kgml_graph("ath00941.kgml.xml")
    result = match_edge("G", "M", 1, gene(DFR, FLS1, "ath:AT9G99999"), cpd(LEUCOPELARGONIDIN), g)
    assert result.ok and result.genes == (DFR,)


def test_hormone_target_and_multiple_compound_ids():
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}))
    result = match_edge("G", "H", 1, gene("ath:G1"), cpd("C90002", "C90005"), g)
    assert result.ok and result.kind == "enzyme_product"


def test_m_inhibits_m_contradicts():
    result = match_edge("M", "M", -1, cpd(PHE), cpd(CINNAMATE), PHENYLPROPANOID)
    assert not result.ok and result.reason == SIGN_CONTRADICTS


def test_synthesising_enzyme_inhibits_product_contradicts():
    result = match_edge("G", "M", -1, gene(PAL1), cpd(CINNAMATE), PHENYLPROPANOID)
    assert not result.ok and result.reason == SIGN_CONTRADICTS


def test_gene_to_gene_out_of_scope():
    result = match_edge("G", "G", 1, gene(PAL1), gene(C4H), PHENYLPROPANOID)
    assert not result.ok and result.reason == OUT_OF_SCOPE == "out of scope"


@pytest.mark.parametrize("src_type,tgt_type", [("M", "G"), ("R", "M"), ("G", "P"), ("H", "M"),
                                               ("H", "H"),
                                               ("E", "M"), ("G", "PR"), ("H", "G")])
def test_other_type_pairs_out_of_scope(src_type, tgt_type):
    src = gene(PAL1) if src_type == "G" else cpd(PHE)
    tgt = gene(C4H) if tgt_type == "G" else cpd(CINNAMATE)
    assert match_edge(src_type, tgt_type, 1, src, tgt, PHENYLPROPANOID).reason == OUT_OF_SCOPE


def test_unresolved_hit_reports_its_reason():
    unresolved = GeneHit(ids=frozenset(), org="ath", foreign=False, reason="gene not resolved")
    result = match_edge("G", "M", 1, unresolved, cpd(CINNAMATE), PHENYLPROPANOID)
    assert not result.ok and result.reason == "gene not resolved"


# ------------------------------------------------------------------ carriers

THPP, HETHPP, GSH, GAMMA_GLU_CYS, GLY = "C00068", "C05125", "C00051", "C00669", "C00037"
PYRUVATE, ACETOLACTATE = "C00022", "C06010"


def test_carrier_is_not_walked_through():
    # Pyruvate decarboxylation loads ThPP's hydroxyethyl adduct; an unrelated ThPP enzyme
    # releases ThPP. Without the carrier rule, pyruvate -> ThPP -> C90002 would be a 2-step walk.
    g = graph(rxn("R00014", {PYRUVATE, THPP}, {HETHPP, "C00011"}, {"ath:PDH"}),
              rxn("R04673", {HETHPP, PYRUVATE}, {ACETOLACTATE, THPP}, {"ath:ALS"}),
              rxn("R1", {"C90001", THPP}, {"C90002"}, {"ath:G1"}))
    assert match_edge("M", "M", 1, cpd(PYRUVATE), cpd("C90002"), g).reason == NO_MATCH
    assert match_edge("G", "M", 1, gene("ath:ALS"), cpd("C90002"), g).reason == NO_MATCH
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd(PYRUVATE), g).reason == NO_MATCH
    # the pathway itself still walks: pyruvate -> acetolactate in one reaction
    assert match_edge("M", "M", 1, cpd(PYRUVATE), cpd(ACETOLACTATE), g).steps == 1


def test_carrier_can_be_matched_endpoint():
    # Glutathione synthetase makes GSH; GSH content nodes still ground.
    g = graph(rxn("R00497", {GAMMA_GLU_CYS, GLY, "C00002"}, {GSH, "C00008", "C00009"},
                  {"ath:GSH2"}),
              rxn("R1", {GSH, "C90001"}, {"C90002"}, {"ath:GST"}))
    assert match_edge("G", "M", 1, gene("ath:GSH2"), cpd(GSH), g).ok
    assert match_edge("M", "M", 1, cpd(GAMMA_GLU_CYS), cpd(GSH), g).ok
    assert match_edge("G", "M", -1, gene("ath:GST"), cpd(GSH), g).ok
    # a named carrier source walks on
    assert match_edge("M", "M", 1, cpd(GSH), cpd("C90002"), g).ok
    # ... but never through it
    assert match_edge("M", "M", 1, cpd(GAMMA_GLU_CYS), cpd("C90002"), g).reason == NO_MATCH


# ------------------------------------------------------------------ reversible sign

def test_backward_only_match_with_forward_opposite_contradicts():
    # G1's only reaction is reversible A <=> B, drawn A -> B.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True))
    # G1 -> A matches only by reading R1 backwards; G1 -| A matches as drawn.
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90001"), g).reason == SIGN_CONTRADICTS
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd("C90002"), g).reason == SIGN_CONTRADICTS
    as_drawn = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90002"), g)
    assert as_drawn.ok and not as_drawn.reversible and not as_drawn.also_opposite


def test_backward_only_match_without_forward_opposite_kept():
    # G1: A <=> B (reversible, drawn A -> B); G2: A -> C. G1 -> C only via B -> A -> C.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90001"}, {"C90003"}, {"ath:G2"}))
    result = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90003"), g)
    assert result.ok and result.reversible and result.steps == 2
    assert not result.also_opposite


def test_backward_match_with_shorter_forward_opposite_contradicts():
    # G1 -> D: B -> A (R1 read backwards) -> D (R2): 2 steps. G1 -| D as drawn: R3 consumes D.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90001"}, {"C90004"}, {"ath:G2"}),
              rxn("R3", {"C90004"}, {"C90005"}, {"ath:G1"}))
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90004"), g).reason == SIGN_CONTRADICTS


def test_backward_match_with_longer_forward_opposite_kept():
    # G1: P <=> Q drawn P -> Q. G1 -> T: Q -> P (R1 backwards) -> T (R2): 2 steps.
    # G1 -| T as drawn: T -> X -> P, then R1: 3 steps, longer, so the edge stands.
    g = graph(rxn("R1", {"C90010"}, {"C90011"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90010"}, {"C90012"}, {"ath:G2"}),
              rxn("R3", {"C90012"}, {"C90013"}, {"ath:G3"}),
              rxn("R4", {"C90013"}, {"C90010"}, {"ath:G4"}))
    result = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90012"), g)
    assert result.ok and result.reversible and result.steps == 2
    assert not result.also_opposite   # the opposite path (3 steps) is longer


def test_multi_reaction_enzyme_also_opposite():
    # A bifunctional enzyme makes B (R1) and uses B (R2), both irreversible.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R2", {"C90002"}, {"C90003"}, {"ath:G1"}))
    plus = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90002"), g)
    minus = match_edge("G", "M", -1, gene("ath:G1"), cpd("C90002"), g)
    assert plus.ok and plus.also_opposite and not plus.reversible
    assert minus.ok and minus.also_opposite
    # downstream end product only: no opposite reading
    assert not match_edge("G", "M", 1, gene("ath:G1"), cpd("C90003"), g).also_opposite


def test_hormone_source_out_of_scope():
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}))
    assert match_edge("H", "M", 1, cpd("C90001"), cpd("C90002"), g).reason == OUT_OF_SCOPE
    assert match_edge("M", "H", 1, cpd("C90001"), cpd("C90002"), g).ok


def test_loop_through_other_enzyme_not_also_opposite():
    # Live ath case: DFR makes leucocyanidin from dihydroquercetin (R03636); ANS turns
    # leucocyanidin back into dihydroquercetin (R05723). DFR -| leucocyanidin forwards takes
    # 2 reactions, longer than DFR -> leucocyanidin (1), so it is not flagged.
    g = graph(rxn("R03636", {"C01617", NADPH}, {"C05906", NADP}, {DFR}),
              rxn("R05723", {"C05906", "C00026", "C00007"}, {"C01617", "C00042"},
                  {"ath:AT4G22880"}))
    result = match_edge("G", "M", 1, gene(DFR), cpd("C05906"), g)
    assert result.ok and result.steps == 1 and not result.also_opposite


GLU, GLN, PRO_P5C, OXO_ACID, AMINO_ACID = "C00025", "C00064", "C03912", "C90020", "C90021"


def test_glutamate_glutamine_are_ends_not_bridges():
    g = graph(rxn("R1", {OXO_ACID, GLU}, {AMINO_ACID, "C00026"}, {"ath:AT1"}),   # transaminase
              rxn("R2", {GLN, "C90030"}, {GLU, "C90031"}, {"ath:GOGAT"}),        # amidotransfer
              rxn("R3", {GLU}, {PRO_P5C}, {"ath:P5CS"}))
    # Glu named as source or target still grounds
    assert match_edge("M", "M", 1, cpd(GLU), cpd(PRO_P5C), g).ok
    assert match_edge("G", "M", 1, gene("ath:GOGAT"), cpd(GLU), g).ok
    # ... except through its own transamination (Glu and 2-oxoglutarate on opposite sides)
    assert match_edge("G", "M", -1, gene("ath:AT1"), cpd(GLU), g).reason == NO_MATCH
    # ... but no path runs through Glu: Gln -> Glu -> P5C, or amidotransfer -> Glu -> amino acid
    assert match_edge("M", "M", 1, cpd(GLN), cpd(PRO_P5C), g).reason == NO_MATCH
    assert match_edge("G", "M", 1, gene("ath:GOGAT"), cpd(AMINO_ACID), g).reason == NO_MATCH


def test_inhibits_direct_product_via_longer_loop_contradicts():
    # G1 makes B from A (R1). B -> X -> A loops back, so G1 -| B fits in 3 steps
    # (B upstream of G1's substrate A) -- but G1 -> B is 1 step: the edge contradicts.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R2", {"C90002"}, {"C90003"}, {"ath:G2"}),
              rxn("R3", {"C90003"}, {"C90001"}, {"ath:G3"}))
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd("C90002"), g).reason == SIGN_CONTRADICTS
    # and + its own direct substrate A, reached forwards via A -> B -> X -> A (3 steps)
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90001"), g).reason == SIGN_CONTRADICTS
    # the edge's own sign, as drawn, still grounds
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90002"), g).ok


def test_equal_length_opposite_kept_with_flag():
    # An enzyme that makes B (R1) and uses B (R2): both readings are 1 step, so the edge
    # stands and is flagged for separate counting.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R2", {"C90002"}, {"C90003"}, {"ath:G1"}))
    result = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90002"), g)
    assert result.ok and result.steps == 1 and result.also_opposite


def test_equal_length_backward_own_vs_forward_opposite_contradicts():
    # G1: A <=> B (R1, reversible, drawn A -> B); B -> C -> A loops back (R2, R3).
    # G1 -> A: 1 step reading R1 backwards (a 3-step forward loop also exists);
    # G1 -| A: 1 step reading R1 forwards. Equal length: the forward reading wins.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90002"}, {"C90003"}, {"ath:G2"}),
              rxn("R3", {"C90003"}, {"C90001"}, {"ath:G3"}))
    result = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90001"), g)
    assert not result.ok and result.reason == SIGN_CONTRADICTS


def test_equal_length_both_backward_contradicts():
    # Reviewer probe: G1 has two reversible reactions, A <=> B (R1) and Z <=> Y (R4), drawn
    # left to right; G2: A -> X; G3: X -> Y. G1 -> X: B -> A (R1 backwards) -> X, 2 steps.
    # G1 -| X: X -> Y, then R4 consumes Y backwards, 2 steps. Both signs fit only through
    # reverse readings at equal length: neither grounds.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True),
              rxn("R4", {"C90026"}, {"C90025"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90001"}, {"C90024"}, {"ath:G2"}),
              rxn("R3", {"C90024"}, {"C90025"}, {"ath:G3"}))
    assert match_edge("G", "M", 1, gene("ath:G1"), cpd("C90024"), g).reason == SIGN_CONTRADICTS
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd("C90024"), g).reason == SIGN_CONTRADICTS


def test_equal_length_own_forward_opposite_backward_kept_unflagged():
    # G1: A -> B (R1, irreversible) and C <=> B (R2, reversible, drawn C -> B).
    # G1 -> B: R1 forwards, 1 step. G1 -| B: R2 read backwards consumes B, 1 step.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R2", {"C90003"}, {"C90002"}, {"ath:G1"}, reversible=True))
    result = match_edge("G", "M", 1, gene("ath:G1"), cpd("C90002"), g)
    assert result.ok and not result.reversible and not result.also_opposite
    # and the reverse-only reading is the one that contradicts
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd("C90002"), g).reason == SIGN_CONTRADICTS


# ------------------------------------------------------------------ metabolite edge direction

DHQ, LEUCOCYANIDIN = "C01617", "C05906"
CONIFERALDEHYDE, FERULATE, FERULOYL_COA = "C02666", "C01494", "C00406"


def test_substrate_product_forward_path_stands_against_shorter_return():
    # Live pop sides (lignin): R05700 coniferaldehyde -> ferulate, R02194 ferulate ->
    # feruloyl-CoA (4CL), R02193 feruloyl-CoA -> coniferaldehyde (CCR): a cycle.
    g = graph(rxn("R05700", {CONIFERALDEHYDE}, {FERULATE}, {"pop:7458755"}),
              rxn("R02194", {FERULATE}, {FERULOYL_COA}, {"pop:18100511"}),
              rxn("R02193", {FERULOYL_COA}, {CONIFERALDEHYDE}, {"pop:7465142"}))
    # Coniferaldehyde -> feruloyl-CoA: 2 forward steps; the 1-step return is flagged only.
    result = match_edge("M", "M", 1, cpd(CONIFERALDEHYDE), cpd(FERULOYL_COA), g)
    assert result.ok and result.steps == 2 and result.also_opposite
    # The CCR direction: 1 step; the 2-step forward return is flagged (any length).
    result = match_edge("M", "M", 1, cpd(FERULOYL_COA), cpd(CONIFERALDEHYDE), g)
    assert result.ok and result.steps == 1 and result.reactions == ("R02193",)
    assert result.also_opposite and not result.reversible


def test_substrate_product_equal_length_both_forward_flagged():
    # Live ath sides: DFR R03636 dihydroquercetin -> leucocyanidin; LDOX side activity
    # R05723 leucocyanidin -> dihydroquercetin. Both directions are one forward reaction:
    # each edge stands and is flagged for separate counting.
    g = graph(rxn("R03636", {DHQ}, {LEUCOCYANIDIN}, {DFR}),
              rxn("R05723", {LEUCOCYANIDIN}, {DHQ}, {"ath:AT4G22880"}))
    for source, target, reaction in ((DHQ, LEUCOCYANIDIN, "R03636"),
                                     (LEUCOCYANIDIN, DHQ, "R05723")):
        result = match_edge("M", "M", 1, cpd(source), cpd(target), g)
        assert result.ok and result.steps == 1 and result.reactions == (reaction,)
        assert result.also_opposite and not result.reversible


def test_substrate_product_equal_length_backward_own_contradicts():
    # A <=> B (reversible, drawn A -> B). B -> A needs the reverse reading; A -> B is as
    # drawn: the drawn direction wins at equal length, and is not flagged.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True))
    assert match_edge("M", "M", 1, cpd("C90002"), cpd("C90001"), g).reason == SIGN_CONTRADICTS
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90002"), g)
    assert result.ok and not result.reversible and not result.also_opposite


def test_substrate_product_reverse_beyond_step_limit_ignored():
    # A -> B -> C -> D and D -> A: A -> D is 3 forward steps, the 1-step return is flagged.
    # With the loop back 4 steps long (D -> E -> F -> G -> A) it is out of reach: no flag.
    chain = [rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
             rxn("R2", {"C90002"}, {"C90003"}, {"ath:G2"}),
             rxn("R3", {"C90003"}, {"C90004"}, {"ath:G3"})]
    short_loop = graph(*chain, rxn("R4", {"C90004"}, {"C90001"}, {"ath:G4"}))
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90004"), short_loop)
    assert result.ok and result.steps == 3 and result.also_opposite
    long_loop = graph(*chain, rxn("R4", {"C90004"}, {"C90005"}, {"ath:G4"}),
                      rxn("R5", {"C90005"}, {"C90006"}, {"ath:G5"}),
                      rxn("R6", {"C90006"}, {"C90007"}, {"ath:G6"}),
                      rxn("R7", {"C90007"}, {"C90001"}, {"ath:G7"}))
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90004"), long_loop)
    assert result.ok and result.steps == 3 and not result.also_opposite


# ------------------------------------------------------------------ carrier endpoints

TWO_OG, PHENYLPYRUVATE, PHE_, GAMMA_GLU_P, GSA, GSSG = (
    "C00026", "C00166", "C00079", "C03287", "C01165", "C00127")


def test_carrier_pairs_table():
    from kegg.names import CARRIER_PAIRS, CARRIERS
    assert CARRIER_PAIRS == {"C00025": "C00026",    # L-glutamate -> 2-oxoglutarate
                             "C00064": "C00025",    # L-glutamine -> L-glutamate
                             "C00051": "C00127"}    # glutathione -> glutathione disulfide
    assert set(CARRIER_PAIRS) <= CARRIERS


def _transamination_and_p5cs():
    # Phenylalanine transamination as the aminotransferase maps draw it (Glu and
    # 2-oxoglutarate on the sides), then PAL and C4H; and the P5CS route Glu ->
    # gamma-glutamyl phosphate -> glutamate 5-semialdehyde (live ath R00239, R03313).
    return graph(rxn("R00694", {PHE_, TWO_OG}, {PHENYLPYRUVATE, GLU}, {"ath:TAT"},
                     reversible=True),
                 rxn("R00697", {PHE_}, {CINNAMATE, "C00014"}, {PAL1}),
                 rxn("R02253", {CINNAMATE, NADPH, "C00007"}, {COUMARATE, NADP}, {C4H}),
                 rxn("R00239", {GLU, "C00002"}, {GAMMA_GLU_P, "C00008"}, {"ath:P5CS1"}),
                 rxn("R03313", {GAMMA_GLU_P, NADPH}, {GSA, NADP, "C00009"}, {"ath:P5CS1"}))


def test_glutamate_to_coumarate_via_transamination_rejected():
    g = _transamination_and_p5cs()
    result = match_edge("M", "M", 1, cpd(GLU), cpd(COUMARATE), g)
    assert not result.ok and result.reason == NO_MATCH
    # The same walk from phenylpyruvate (not a carrier) still runs through R00694.
    assert match_edge("M", "M", 1, cpd(PHENYLPYRUVATE), cpd(COUMARATE), g).steps == 3
    # The aminotransferase is not a glutamate source either way.
    assert match_edge("G", "M", 1, gene("ath:TAT"), cpd(GLU), g).reason == NO_MATCH
    assert match_edge("G", "M", -1, gene("ath:TAT"), cpd(GLU), g).reason == NO_MATCH


def test_glutamate_route_without_transamination_matches():
    g = _transamination_and_p5cs()
    result = match_edge("M", "M", 1, cpd(GLU), cpd(GSA), g)
    assert result.ok and result.steps == 2 and result.reactions == ("R00239", "R03313")
    assert result.carrier_endpoint
    assert match_edge("G", "M", -1, gene("ath:P5CS1"), cpd(GLU), g).carrier_endpoint
    # an edge without a carrier end is not tagged
    assert not match_edge("M", "M", 1, cpd(GAMMA_GLU_P), cpd(GSA), g).carrier_endpoint


def test_glutamine_and_glutathione_pairs():
    g = graph(rxn("R00253", {"C00014", GLU}, {GLN}, {"ath:GS"}),               # GS
              rxn("R00115", {NADPH, GSSG}, {NADP, GSH}, {"ath:GR"}),           # GR
              rxn("R00497", {GAMMA_GLU_CYS, GLY, "C00002"}, {GSH, "C00008", "C00009"},
                  {"ath:GSH2"}))
    # Synthesis of the carrier from its form, with no third compound, is not a transfer.
    assert match_edge("G", "M", 1, gene("ath:GS"), cpd(GLN), g).ok
    assert match_edge("G", "M", 1, gene("ath:GR"), cpd(GSH), g).ok
    assert match_edge("G", "M", 1, gene("ath:GSH2"), cpd(GSH), g).ok
    # Glu end: GS's Glu -> Gln is not its pair (2-oxoglutarate), so GS -| Glu still grounds
    assert match_edge("G", "M", -1, gene("ath:GS"), cpd(GLU), g).ok


def test_substrate_product_backward_own_vs_longer_forward_return_kept():
    # A <=> B (R1, reversible, drawn A -> B); X -> B (R5); A -> Y -> Z -> X (R6-R8).
    g2 = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}, reversible=True),
               rxn("R5", {"C90010"}, {"C90002"}, {"ath:G5"}),
               rxn("R6", {"C90001"}, {"C90011"}, {"ath:G6"}),
               rxn("R7", {"C90011"}, {"C90012"}, {"ath:G7"}),
               rxn("R8", {"C90012"}, {"C90010"}, {"ath:G8"}))
    # X(C90010) -> A(C90001): R5 then R1 backwards, 2 steps. Forward return A -> X: R6, R7,
    # R8, 3 steps, longer: the edge stands, reversible, flagged also_opposite.
    result = match_edge("M", "M", 1, cpd("C90010"), cpd("C90001"), g2)
    assert result.ok and result.reversible and result.steps == 2 and result.also_opposite


def test_substrate_product_prefers_forward_own_path():
    # B <=> A (R1, reversible, drawn B -> A); A -> C -> B (R2, R3). The shortest A -> B reads
    # R1 backwards, but a longer fully forward path exists: that one is used.
    g = graph(rxn("R1", {"C90002"}, {"C90001"}, {"ath:G1"}, reversible=True),
              rxn("R2", {"C90001"}, {"C90003"}, {"ath:G2"}),
              rxn("R3", {"C90003"}, {"C90002"}, {"ath:G3"}))
    # A -> B: R1 backwards (1) or R2, R3 forwards (2). Forward return B -> A: R1 (1).
    result = match_edge("M", "M", 1, cpd("C90001"), cpd("C90002"), g)
    assert result.ok and result.reactions == ("R2", "R3") and not result.reversible
    assert result.also_opposite


def test_gene_edges_keep_strict_direction_rule():
    # Unchanged for genes: G1 -| its own direct product contradicts despite a forward loop.
    g = graph(rxn("R1", {"C90001"}, {"C90002"}, {"ath:G1"}),
              rxn("R2", {"C90002"}, {"C90003"}, {"ath:G2"}),
              rxn("R3", {"C90003"}, {"C90001"}, {"ath:G3"}))
    assert match_edge("G", "M", -1, gene("ath:G1"), cpd("C90002"), g).reason == SIGN_CONTRADICTS


ALA, PYRUVATE_, ASP, OAA, ASC, DHA = "C00041", "C00022", "C00049", "C00036", "C00072", "C05422"


def test_carrier_synthesis_grounds_group_transfer_banned():
    # Live ath sides (KGML main compounds): GOGAT R00021, GS R00253, GR R00115 make their
    # carrier with no third compound on the other side: they ground. AlaAT R00258, AAT R00355,
    # GGAT R00372, DHAR R01108 move the group to/from a third compound: banned.
    g = graph(rxn("R00021", {TWO_OG, GLN}, {GLU}, {"ath:GOGAT"}),
              rxn("R00253", {"C00014", GLU}, {GLN}, {"ath:GS"}),
              rxn("R00115", {NADPH, GSSG}, {NADP, GSH}, {"ath:GR"}),
              rxn("R00258", {PYRUVATE_, TWO_OG}, {GLU, ALA}, {"ath:AlaAT"}, reversible=True),
              rxn("R00355", {TWO_OG, ASP}, {GLU, OAA}, {"ath:AAT"}, reversible=True),
              rxn("R00372", {GLU, "C00048"}, {TWO_OG, GLY}, {"ath:GGAT"}, reversible=True),
              rxn("R01108", {GSH, DHA}, {ASC, GSSG}, {"ath:DHAR"}, reversible=True))
    assert match_edge("G", "M", 1, gene("ath:GOGAT"), cpd(GLU), g).ok
    assert match_edge("G", "M", 1, gene("ath:GS"), cpd(GLN), g).ok
    assert match_edge("G", "M", 1, gene("ath:GR"), cpd(GSH), g).ok
    for enzyme in ("ath:AlaAT", "ath:AAT", "ath:GGAT"):
        for sign in (1, -1):
            assert not match_edge("G", "M", sign, gene(enzyme), cpd(GLU), g).ok
    for sign in (1, -1):
        assert not match_edge("G", "M", sign, gene("ath:DHAR"), cpd(GSH), g).ok
    # a banned transfer is no route between its other compounds' carrier end either
    assert match_edge("M", "M", 1, cpd(GLU), cpd(ALA), g).reason == NO_MATCH
