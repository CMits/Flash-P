"""The evidence reader's instructions name exactly the values judge.py accepts."""
import re
from pathlib import Path

from provenance import judge as J

AGENT = Path(__file__).resolve().parent.parent / ".claude" / "agents" / "flashp-evidence-reader.md"


PROTOCOL = AGENT.parents[2] / "Agent" / "EVIDENCE_READER_AGENT.md"

def _text():
    return PROTOCOL.read_text(encoding="utf-8")


def test_frontmatter_haiku_read_write_no_claude_md():
    head = AGENT.read_text(encoding="utf-8").split("---")[1]
    assert "Agent/EVIDENCE_READER_AGENT.md" in AGENT.read_text()
    assert re.search(r"^model: haiku$", head, re.M)
    assert re.search(r"^tools: Read, Write$", head, re.M)
    assert re.search(r"^omitClaudeMd: true$", head, re.M)


def test_every_enum_value_is_named():
    text = _text()
    for values in (J.PERTURBATIONS, J.TRAIT_MATCHES, J.DIRECTIONS, J.EFFECTS, J.ORIENTATIONS):
        for v in values:
            assert f"`{v}`" in text, v


def test_never_mentions_claim_answers():
    text = _text().lower()
    for word in ("expected direction", "sign of the edge", "the claim says"):
        assert word not in text


def test_trait_words_carry_no_direction_and_inverse_is_an_opposite_measure():
    text = _text()
    assert "fewer tillers retained" not in text
    assert "no direction words" in text


def test_phenotype_entry_is_filled_for_related_traits():
    assert "same`, `inverse` or `related`" in _text()


def test_benchmark_gaps_are_covered():
    """The four reader errors of the 2026-10-09 benchmark (report Table 3), one rule each."""
    text = _text()
    assert "deficiency" in text and "is a loss of the source" in text
    assert "never the opposite perturbation" in text
    assert "treated with the untreated plants of the same genotype" in text
    assert "several traits" in text


def test_run2_wording_fixes():
    text = _text()
    assert "in addition to the comparison with wild type" in text
    assert "an edge whose target is `phenotype.name`" in text
