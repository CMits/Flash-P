"""Edges into the trait are read the way tests are (2026-10-13): the reader records what was
done to the source, the trait, the trait match and the direction; the script derives the sign.

Motivation: given only `effect`, readers took "FT1 RNAi gave late flowering" as FT1 activates
flowering, the opposite of FT1 -| Days_To_Heading; 22 of 43 such edges over the wheat
heading-date runs were judged contradicted. An offline re-reading of 128 edges into the trait
(six traits, three readings each) left none contradicted for days to heading.
"""
import pytest

from provenance import judge as J

DTH = "Days_To_Heading"
FT1 = {"s": "FT1", "t": DTH, "x": -1}
ITEM = {"kind": "edge", "id": "E047", "names": ["FT1", DTH],
        "phenotype": {"name": DTH, "definition": "Days to Heading; an increase means later heading"}}


def _out(**kw):
    out = {"kind": "edge", "id": "E047", "found": {"FT1": "FT1", DTH: "flowering"},
           "effect": "activates", "orientation": "as_given",
           "perturbation": "loss", "trait": "flowering time", "trait_match": "same",
           "direction": "up", "species": "Triticum aestivum", "own_result": True, "note": ""}
    out.update(kw)
    return out


def test_a_loss_that_delays_heading_supports_a_negative_edge_whatever_the_effect_says():
    # the reader's effect ("activates" flowering) is the old error; the direction decides
    assert J.judge_edge(FT1, _out(), DTH)[0] == J.SUPPORTED
    assert J.judge_edge(FT1, _out(), "")[0] == J.CONTRADICTED   # old rule, kept for other edges


@pytest.mark.parametrize("kw, want", [
    ({"perturbation": "gain", "direction": "down"}, J.SUPPORTED),       # overexpression: earlier
    ({"perturbation": "none", "direction": "down"}, J.SUPPORTED),       # "promotes heading"
    ({"perturbation": "treatment", "direction": "down"}, J.SUPPORTED),
    ({"perturbation": "gain", "direction": "up"}, J.CONTRADICTED),
    ({"perturbation": "loss", "direction": "down"}, J.CONTRADICTED),
    ({"trait_match": "inverse", "direction": "up"}, J.CONTRADICTED),    # reversed once, by the script
    ({"trait_match": "inverse", "direction": "down"}, J.SUPPORTED),
    ({"trait_match": "inverse", "perturbation": "gain", "direction": "up"}, J.SUPPORTED),
])
def test_the_sign_is_the_direction_reversed_for_a_loss_and_an_inverse_measure(kw, want):
    assert J.judge_edge(FT1, _out(**kw), DTH)[0] == want


@pytest.mark.parametrize("kw, want, reason", [
    ({"direction": "unchanged"}, J.UNSUPPORTED, "no change in the trait"),
    ({"trait_match": "different", "trait": "plant height"}, J.UNSUPPORTED, "different trait"),
    ({"perturbation": "combination"}, J.PARTIAL, "a combined perturbation"),
    ({"perturbation": "natural_variant"}, J.PARTIAL, "natural variant"),
    ({"trait_match": "related", "trait": "spike development"}, J.PARTIAL, "related trait"),
    ({"own_result": False}, J.PARTIAL, "cited from other work"),
])
def test_other_outcomes(kw, want, reason):
    j, why, _ = J.judge_edge(FT1, _out(**kw), DTH)
    assert j == want and reason in why


def test_no_direction_falls_back_to_the_effect():
    assert J.judge_edge(FT1, _out(direction="none", effect="represses"), DTH)[0] == J.SUPPORTED
    assert J.judge_edge(FT1, _out(direction="none", effect="none"), DTH)[0] == J.UNSUPPORTED


def test_names_and_orientation_are_checked_first():
    assert J.judge_edge(FT1, _out(found={"FT1": None, DTH: "flowering"}), DTH)[0] == J.UNSUPPORTED
    assert J.judge_edge(FT1, _out(orientation="reversed"), DTH)[0] == J.UNSUPPORTED


def test_validate_requires_the_four_keys_only_for_an_edge_into_the_trait():
    assert J.validate(ITEM, _out()) == []
    bare = {k: v for k, v in _out().items() if k not in ("perturbation", "trait", "trait_match", "direction")}
    assert len(J.validate(ITEM, bare)) == 4
    assert J.validate(ITEM, _out(direction="sideways")) != []
    other = dict(ITEM, names=["PHYB", "TB1"])
    assert J.validate(other, dict(bare, found={"PHYB": "phyB", "TB1": "TB1"})) == []


def test_reader_instructions():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "Agent/EVIDENCE_READER_AGENT.md").read_text()
    assert "Such an edge also takes four keys" in text
    assert "never reversed for a loss of the source" in text
    assert "germination time" in text and "pod filling" in text   # examples beyond flowering


def test_environment_nodes_get_a_direction_and_the_reader_reads_conditions_on_it():
    """2026-10-13: soybean Photoperiod edges were contradicted ("FT accumulated under short
    days" read as Photoperiod activates FT); environment nodes keep their scale names (the
    BUILDER's `wt`), Step 1's full name says which way is higher, and the reader reads a lower
    value as a loss of the source."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    step1 = (root / "Agent/LITERATURE_REVIEW_AGENT.md").read_text()
    assert "Every ENVIRONMENT node gets one" in step1
    assert '"Photoperiod": "day length; higher = longer days"' in step1
    assert "which way is higher for an ENVIRONMENT node" in (root / "Agent/LITERATURE_REVIEW_JUDGE_AGENT.md").read_text()
    reader = (root / "Agent/EVIDENCE_READER_AGENT.md").read_text()
    assert "a lower value\n  (short days for day length, cold for temperature, shade for light) is a loss" in reader
    assert "or a lower value of a quantity (short days for\n    day length), is `loss`" in reader
