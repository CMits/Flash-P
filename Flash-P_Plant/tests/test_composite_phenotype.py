"""Composite traits: a result that changes the shape, not the size, gives no direction.

Grain size is length, width and thickness. A gene can make grains longer and narrower (slender)
with no change in size, and a single Grain_Size node can only go up or down. Step 1 now takes a
composite trait's direction from the measure of the whole (1000-grain weight) or from components
that move together; ``encoding_checklist.py`` flags any test whose sentence still describes a
shape and says nothing of the whole (``shape_wording``, a warning flag). Grain Size in Rice,
2026-10-08: every sentence with shape words also gave the size or weight (T094 "short and small",
T113-T115 thousand-grain weight, T044 "heavy"), so a flag on shape words alone was wrong 5 times
out of 5.
"""
import encoding_checklist as ec
import export_supplementary as ex
from schemas.literature import PerturbationDatasetMetadata

COMPOSITE = {"phenotype_node": "Grain_Size", "phenotype_components": ["grain length", "grain width",
                                                                      "grain thickness"]}
SENTENCES = {
    "T1": "Overexpression of OsMADS47 results in slender grains.",                       # shape
    "T2": "The grain length to width ratio was significantly increased in the mutant.",   # shape
    "T3": "The gw7 mutant produced longer and narrower grains than the wild type.",       # shape
    "T4": "The gse5 mutant produced wide and heavy grains.",                              # size
    "T5": "Loss of TGW6 increased grain length and 1000-grain weight.",                  # size
    "T6": "The grains of the mutant were shorter and narrower.",                          # size
    "T7": "OsMADS47 overexpression results in slender grains, whereas knockout leads to short "
          "and small grains.",                                                            # size too
    "T8": "The wtg1-1 mutant exhibits wide, thick, short and heavy grains.",              # weight
    "T9": "All NILs' grain length to width ratio was significantly increased, and v) Owning to a "
          "substantial increase in the thousand grain weight, the yields were higher.",   # weight
    # other organs: tomato fruit and leaves
    "T10": "The ovate mutant produces pear-shaped fruit.",                                # shape
    "T11": "Fruits of the sun line were longer with a smaller diameter.",                 # shape
    "T12": "The fruit shape index was increased in the transgenic lines.",                # shape
    "T13": "Overexpression increased fruit weight and fruit diameter.",                   # size
    "T14": "Leaves of the mutant were longer and narrower than the wild type.",           # shape
    "T15": "The mutant leaves were shorter and narrower.",                                # size
}


def _run(meta):
    raw = {"metadata": meta, "perturbations": [{"id": i, "qt": q} for i, q in SENTENCES.items()]}
    tests = [{"id": i, "g": i, "pt": "ko", "ed": "up", "ng": [i], "m": {i: 0.0}, "exo": {},
              "cb": "WT", "rt": "em", "d": f"10.1/{i}"} for i in SENTENCES]
    found = ec.apply_checklist(tests, None, raw)
    return found["shape_wording"], {t["id"]: t.get("fl", []) for t in tests}


def test_shape_sentences_are_flagged_for_a_composite_trait():
    ids, fl = _run(COMPOSITE)
    assert ids == ["T1", "T2", "T3", "T10", "T11", "T12", "T14"]
    assert fl["T1"] == ["shape_wording"] and fl["T4"] == []


def test_no_flag_for_a_trait_that_is_not_composite():
    assert _run({"phenotype_node": "Grain_Size"})[0] == []


def test_shape_wording_is_a_warning_flag_and_the_schema_takes_the_components():
    assert ex._is_warning_flag("shape_wording")
    assert "shape_wording" in ec.SCRIPT_FLAGS                                  # recomputed each run
    m = PerturbationDatasetMetadata.model_validate(COMPOSITE)
    assert m.phenotype_components == ["grain length", "grain width", "grain thickness"]
    assert PerturbationDatasetMetadata.model_validate({"phenotype_node": "X"}).phenotype_components == []
