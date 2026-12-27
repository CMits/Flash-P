import pytest

from apply_linking_review import build_edits

EDGE = {"eid": "E002", "s": "X", "t": "Hormone", "x": 1, "d": "10.1234/example", "qt": "X increases signalling."}
EXISTING = {"eid": "E001", "s": "X", "t": "Signalling", "x": 1, "d": "10.1234/other", "qt": "X activates signalling."}
CUR = {"metadata": {"phenotype_node": "Phenotype"}, "nodes": {"X": "G", "Signalling": "PR", "Hormone": "H", "Phenotype": "P"}, "edges": [EXISTING, EDGE]}
INPUT = {"cases": [{"edge": EDGE, "flag": "target quantity"}], "sources": {"10.1234/example": {"passages": ["X increases signalling."]}}}


def test_revised_edge_merges_into_existing_mechanism(tmp_path):
    decision = {"eid": "E002", "outcome": "revise", "reason": "Measured signalling", "edge": {"s": "X", "t": "Signalling", "x": 1, "d": "10.1234/example", "qt": "X increases signalling."}}
    edits, report = build_edits(tmp_path, INPUT, [decision], CUR)
    assert edits["merge_edges"] == {"E002": "E001"}
    assert not edits["set_edges"]
    assert report["records"][0]["mergedInto"] == "E001"


def test_refuses_nonverbatim_and_out_of_scope_review(tmp_path):
    with pytest.raises(ValueError, match="exactly one"):
        build_edits(tmp_path, INPUT, [], CUR)
    decision = {"eid": "E002", "outcome": "revise", "reason": "Quantity", "edge": {"s": "X", "t": "Signalling", "x": 1, "d": "10.1234/example", "qt": "X directly increases signalling."}}
    with pytest.raises(ValueError, match="not verbatim"):
        build_edits(tmp_path, INPUT, [decision], CUR)


def test_mapping_withdraws_proposed_edge(tmp_path):
    edits, report = build_edits(tmp_path, INPUT, [{"eid": "E002", "outcome": "mapping", "reason": "Documented ligand analogue"}], CUR)
    assert edits["remove_edges"] == ["E002"]
    assert report["mapping"] == 1
