"""Task 6 — provenance text matching (survey E1, E7, C3). Offline."""
import subprocess
import sys

from provenance.ground import split_sentences
from provenance.sentence import Claim, aliases_for, best_support, species_prefixes


# --- E1: abbreviation guards in the sentence splitter ---------------------------------
def test_split_does_not_break_on_abbreviations():
    text = ("Bud outgrowth was enhanced (Fig. 2A) in rms1 mutants, as reported by "
            "Beveridge et al. (2000). Hormones such as auxin (e.g. IAA) and cytokinin "
            "(i.e. BAP) act antagonistically vs. WT controls, cf. Fig. 3. The allele was "
            "first described by J. Smith and colleagues. Arabidopsis thaliana cv. Columbia "
            "and Pisum sp. Torsdag plants were used.")
    assert split_sentences(text) == [
        "Bud outgrowth was enhanced (Fig. 2A) in rms1 mutants, as reported by "
        "Beveridge et al. (2000).",
        "Hormones such as auxin (e.g. IAA) and cytokinin (i.e. BAP) act antagonistically "
        "vs. WT controls, cf. Fig. 3.",
        "The allele was first described by J. Smith and colleagues.",
        "Arabidopsis thaliana cv. Columbia and Pisum sp. Torsdag plants were used.",
    ]


def test_split_still_splits_real_sentence_ends():
    assert split_sentences("Auxin was high. Cytokinin was low. 5 buds grew.") == [
        "Auxin was high.", "Cytokinin was low.", "5 buds grew."]


def test_ground_self_test_passes(shared_dir):
    out = subprocess.run([sys.executable, str(shared_dir / "provenance" / "ground.py")],
                         capture_output=True, text=True, cwd=shared_dir / "provenance")
    assert "ground self-test: OK" in out.stdout, out.stdout + out.stderr


# --- E7: one mention must not satisfy both entities ----------------------------------
def _claim(a, b, sign=1, species=""):
    return Claim(entity_a=a, entity_b=b, sign=sign, species=species,
                 aliases_a=aliases_for(a), aliases_b=aliases_for(b))


def test_nested_names_need_two_separate_mentions():
    abstract = "Here we characterise auxin transport in roots."
    assert best_support(_claim("Auxin", "Auxin_Transport"), abstract) is None
    assert best_support(_claim("Auxin_Transport", "Auxin"), abstract) is None


def test_separate_mentions_still_ground():
    abstract = "Auxin promotes its own polar auxin transport in pea stems."
    s = best_support(_claim("Auxin", "Auxin_Transport"), abstract)
    assert s is not None and s.quote == abstract


def test_sentence_self_test_passes(shared_dir):
    out = subprocess.run([sys.executable, str(shared_dir / "provenance" / "sentence.py")],
                         capture_output=True, text=True, cwd=shared_dir / "provenance")
    assert "sentence self-test: OK" in out.stdout, out.stdout + out.stderr


# --- C3: species prefixes derived from the claim / network species -------------------
def test_species_prefixes_from_binomials():
    assert species_prefixes("Gossypium hirsutum") == {"Gh", "Ghi"}
    assert species_prefixes("Brassica napus (oilseed rape)") == {"Bn", "Bna"}
    assert species_prefixes("Pisum sativum; Arabidopsis thaliana") == {"Ps", "Psa", "At", "Ath"}
    assert species_prefixes("") == set()
    assert species_prefixes("pea") == set()


def test_prefix_stripped_only_with_matching_species():
    assert "MYB25" in aliases_for("GhMYB25", species="Gossypium hirsutum")
    assert "FLC1" in aliases_for("BnaFLC1", species="Brassica napus")
    assert "FLC1" not in aliases_for("BnaFLC1")          # Bna is not a built-in prefix
    assert "EPF2" in aliases_for("ZmEPF2")               # built-in list still applies
    # a two-letter node is never read as prefix + symbol
    assert "Ca" in aliases_for("Ca", "Calcium", species="Capsicum annuum")
    assert "M" not in aliases_for("CaM", species="Capsicum annuum")


def test_species_prefix_lets_cotton_claim_ground():
    abstract = "MYB25 overexpression increased fibre length in cotton."
    c = Claim(entity_a="GhMYB25", entity_b="Fibre_Length", sign=1,
              species="Gossypium hirsutum",
              aliases_a=aliases_for("GhMYB25", species="Gossypium hirsutum"),
              aliases_b=aliases_for("Fibre_Length"))
    assert best_support(c, abstract) is not None


def _write_cotton_net(root):
    """A two-node network whose gene carries a prefix only the species implies."""
    import json
    data = root / "data"
    data.mkdir(parents=True)
    meta = {"phenotype": "Fibre Length", "species": "Gossypium hirsutum"}
    (data / "curated_edges.json").write_text(json.dumps({
        "metadata": meta, "nodes": {"GhMYB25": "G", "Fibre_Length": "P"},
        "edges": [{"eid": "E001", "s": "GhMYB25", "t": "Fibre_Length", "x": 1, "d": ""}]}))
    (data / "perturbation_dataset.json").write_text(json.dumps({
        "metadata": meta,
        "perturbations": [{"id": "T001", "g": "GhMYB25", "pt": "overexpression",
                           "ed": "up", "d": ""}]}))
    return root


def test_verify_evidence_passes_network_species_to_aliases(tmp_path):
    import verify_evidence as ve
    edges, tests, _ = ve.collect_claims(str(_write_cotton_net(tmp_path / "Cotton")))
    assert "MYB25" in edges[0]["claim"].aliases_a
    assert "MYB25" in tests[0]["claim"].aliases_a
