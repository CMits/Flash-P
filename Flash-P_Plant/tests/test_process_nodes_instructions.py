"""Process nodes (Option B, 2026-10-10): Step 1 proposes PROCESS nodes that a search-hit sentence
names; the builder routes genes through them and resolves opposite-sign routes into them."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read(rel):
    # whitespace collapsed, so a phrase wrapped across lines in the Markdown still matches
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


def test_step1_draft_asks_for_processes():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "### Process nodes" in text
    assert "processes** the trait is explained" in text
    assert "The sentence must name the process" in text
    assert "bud dormancy is `Bud_Outgrowth` with `x: -1`" in text
    assert "Not a process:" in text
    assert "or the process its paper says it drives" in text
    assert "**Developmental — grain size and the cell-number / cell-size split (rice)**" in text
    assert "Four short instances" in text and "Three short instances" not in text


def test_node_naming_has_a_process_row():
    text = _read("Agent/shared/PIPELINE_REFERENCE.md")
    assert "| PROCESS | Title_Case, the process as papers name it | Cell_Proliferation, Bud_Outgrowth, Grain_Filling |" in text


def test_literature_judge_asks_for_processes():
    text = _read("Agent/LITERATURE_REVIEW_JUDGE_AGENT.md")
    assert "developmental or cellular processes the trait is explained through" in text
    assert "a missing process is a gap only when a searchable sentence names it" in text


def test_builder_routes_through_processes_and_resolves_conflicts():
    text = _read("Agent/BUILDER_AGENT.md")
    assert "Never coin a new process node" in text          # §9.4 unchanged
    assert "**Routing through a curated PROCESS node.**" in text
    assert "only when at least two curated inputs reach it" in text
    assert "**Resolve opposite-sign routes into a PROCESS node from the evidence**" in text
    assert "IPA1 → D53 → Bud_Outgrowth" in text
    assert "A gene's direct edge into a process stays" in text


# --- Final-review fixes (2026-10-10)

def test_evidence_reader_counts_process_synonyms():
    text = _read("Agent/EVIDENCE_READER_AGENT.md")
    assert "For an edge end named for a process" in text
    assert '"cell division" or "cell number" for `Cell_Proliferation`' in text
    assert "promoting dormancy represses `Bud_Outgrowth`" in text


def test_step1_processes_only_where_the_trait_has_them_and_pathways_are_not_processes():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "processes** the trait is explained through, where it has them," in text
    assert "a biosynthetic, transport or signalling pathway whose steps are already nodes" in text


def test_shortcut_rule_keeps_gene_to_process_edges():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "Example keep: `SGR → Chlorophyll_Degradation`" in text


# --- 2026-10-12 (user): the gene -> process exemption kept DEP1 -> Grain_Filling, whose own sentence
# says DEP1 acts "primarily through auxin and cytokinin" (DEP1 -> Auxin/Cytokinin -> Grain_Filling are
# in the network). Narrowed: a gene -> process edge is a shortcut when its sentence names a node on the
# other path as the means; a mutant-cytology sentence names no means and keeps its edge.

def test_shortcut_rule_removes_gene_to_process_edge_whose_sentence_names_the_mediator():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "is never a shortcut" not in text
    assert "unless that sentence names a node on the other path as the means" in text
    assert "Example remove: `DEP1 → Grain_Filling`" in text
    assert "names no means: keep that edge" in text
    assert "remove it only when the quote names a node on the other path as the means" in text


# --- Revision B (user, 2026-10-11): processes may form a chain on the route to the trait; a process
# whose out-edge is negative takes at most one activating input. Revision A's single layer removed
# sorghum's Stg -| Tillering -> Canopy_Size -| Water_Availability -> Stay_Green chain; the collapse
# (heading date: Floral_Transition with 5 activators -| Days_To_Heading) needs several activators.

def test_step1_allows_a_process_chain_with_no_activator_limit():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "**Where it sits.**" in text
    assert "takes at most one activating input" not in text
    assert "Stg1 ⊣ Tillering → Canopy_Size ⊣ Water_Availability → Stay_Green" in text
    assert "Never draft an edge out of a process to any other node" not in text
    assert "directly above the trait" not in text
    assert "for a timing trait, the floral transition" not in text


def test_step1_separates_components_from_traits_on_the_route():
    text = _read("Agent/LITERATURE_REVIEW_AGENT.md")
    assert "a component the trait is computed from (grain number and grain weight for grain yield)" in text
    assert "a measured component trait (grain number, plant height)" not in text
    assert "another measured trait that a paper names as a step on the route" in text


def test_literature_judge_asks_for_processes_and_chains():
    text = _read("Agent/LITERATURE_REVIEW_JUDGE_AGENT.md")
    assert "the floral transition) as PROCESS nodes" not in text
    assert "through several activators is not a gap" not in text


def test_builder_has_no_lowering_process_limit():
    text = _read("Agent/BUILDER_AGENT.md")
    assert "takes at most one activating input" not in text
    assert "A PROCESS node sits directly above the PHENOTYPE node" not in text


def test_pipeline_reference_has_no_lowering_hub_report():
    text = _read("Agent/shared/PIPELINE_REFERENCE.md")
    assert "a PROCESS node with a negative out-edge and more than one activating input" not in text
