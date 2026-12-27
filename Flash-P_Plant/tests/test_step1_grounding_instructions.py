"""Step 1 grounding rules: gene-family nodes, compound-class nodes; mutant-paper phenotype edges are NOT a rule."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _flat(rel):
    return re.sub(r"\s+", " ", (ROOT / rel).read_text())


LIT = "Agent/LITERATURE_REVIEW_AGENT.md"


def _has(rel, needle):
    assert needle in _flat(rel), needle


def _p1():
    t = _flat(LIT)
    i = t.index("**Gene-family nodes for family-level evidence.**")
    return t[i:t.index("###", i)]


# P1
def test_p1_leadin_and_example():
    _has(LIT, "**Gene-family nodes for family-level evidence.**")
    _has(LIT, '"fn": {"Aux_IAA": "Aux/IAA proteins (IAA3, IAA14, IAA19, IAA28)"}')
    assert "`ETR`" in _p1()


def test_p1_never_replace_member_edge():
    _has(LIT, "Never replace a member edge that a member-level sentence supports")


def test_p1_caveat_is_fm_paralog_modifier():
    p = _p1()
    assert "(`rt: fm`)" in p and "paralog modifier" in p and "not a whole-family knockout" in p


def test_p1_does_not_use_ckx():
    assert "CKX" not in _p1()


# P2
def test_p2_class_node_rule():
    _has(LIT, "**Name the compound in a metabolic step.**")
    _has(LIT, "Prefer the specific compound whenever a sentence names it")
    _has(LIT, "compound-class nodes (type `M`: `Dihydroflavonols`, `Leucoanthocyanidins`)")


def test_p2_fn_example():
    _has(LIT, '"fn": {"Leucoanthocyanidins": "leucoanthocyanidins (leucocyanidin, leucodelphinidin, leucopelargonidin)"}')


def test_p2_class_sentence_discipline_and_variant_pathway():
    _has(LIT, "Never put a class sentence on a specific compound")
    _has(LIT, "grounds nothing in this trait's pathway")


# P3 is dropped
def test_p3_is_absent():
    t = _flat(LIT)
    assert "Gene → trait edges from mutant papers" not in t
    assert "CHS → Anthocyanin" not in t
    assert "keep the gene through its mutant phenotype edge" not in t


# BUILDER and PERTURBATION
def test_builder_family_node_without_mb():
    _has("Agent/BUILDER_AGENT.md", "A family or compound-class node curated in Step 1 whose members are not curated enters the network as an ordinary node with no `mb`")
    _has("Agent/BUILDER_AGENT.md", "A family or class node from Step 1 whose members are not curated stays an ordinary node with no `mb`")


def test_perturbation_family_node_paralog_modifier():
    _has("Agent/PERTURBATION_AGENT.md", "takes the paralog modifier for one member (`PIPELINE_REFERENCE.md` → *Paralog and redundancy modifiers*, 0.997), not the knockout modifier 0.0")


def test_perturbation_flags_family_node_without_mb():
    _has("Agent/PERTURBATION_AGENT.md", "and add `paralog_suspect` (*Encoding flags*) when the family node has no `mb`")
    _has("Agent/PERTURBATION_AGENT.md", "or a member's test is mapped onto a family node that has no `mb`;")
    _has("Agent/PERTURBATION_AGENT.md", "a knockout of all the members its `fn` lists takes 0.0; of some, as a single member (*Composite nodes*)")


def test_p2_chain_stays_at_class_level():
    _has(LIT, "Once a chain goes to class level, keep it there until a sentence names the specific compound; never join a class node to one of its own members by an edge.")


def test_pipeline_reference_family_node_no_mb():
    _has("Agent/shared/PIPELINE_REFERENCE.md", "A family or compound-class node curated in Step 1 whose members are not curated enters the network as an ordinary node with no `mb`.")


def test_builder_mb_paragraph_consistent():
    _has("Agent/BUILDER_AGENT.md", "every composite node you build lists its members in `mb`")
    assert "every composite or family node lists its members" not in _flat("Agent/BUILDER_AGENT.md")


def test_pipeline_reference_paralog_suspect_covers_family_node():
    _has("Agent/shared/PIPELINE_REFERENCE.md", "some but not all members of a composite, or a member's test is mapped onto a family node that has no `mb`)")
