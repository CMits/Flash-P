import json

import pytest

from builder_plan import prepare, save, verify, verify_scope


def test_construction_handoffs_preserve_blind_inputs_and_verify_coverage(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    save(data / "curated_edges.json", {
        "metadata": {"species": "Pisum sativum", "phenotype_node": "Ph"},
        "nodes": {"RMS1": "G", "MAX4": "G", "miR156": "R", "Ph": "P"},
        "fn": {"RMS1": "carotenoid cleavage dioxygenase 8"},
        "edges": [{"eid": "E1", "s": "RMS1", "t": "Ph"},
                  {"eid": "E2", "s": "MAX4", "t": "Ph"},
                  {"eid": "E3", "s": "miR156", "t": "RMS1"}],
    })
    save(data / "perturbation_dataset.json", {"perturbations": [
        {"id": "T1", "ed": "up", "g": "hidden experiment"}]})
    save(data / "evidence.json", {"edges": [{"eid": "E2", "species": "Arabidopsis thaliana"}],
                                  "perturbations": [{"id": "T1", "quote": "hidden experiment"}]})
    raw = (data / "perturbation_dataset.json").read_bytes()
    assert prepare(tmp_path) == {"candidates": 3, "curated_edges": 3}
    folder = tmp_path / "network"
    holdout = (data / "holdout.json").read_bytes()
    context = json.loads((folder / "builder_scope_context.json").read_text())
    assert {row["node"] for row in context["candidates"]} == {"RMS1", "MAX4", "miR156"}
    assert "hidden experiment" not in (folder / "builder_scope_context.json").read_text()
    assert "hidden experiment" not in (data / "builder_edge_evidence.json").read_text()
    prepare(tmp_path)
    assert (data / "perturbation_dataset.json").read_bytes() == raw
    assert (data / "holdout.json").read_bytes() == holdout

    rows = [{"node": "RMS1", "decision": "native", "reason": "Focal locus", "edge_ids": ["E1"]},
            {"node": "MAX4", "decision": "alias_candidate", "representative": "RMS1",
             "reason": "Candidate from archived evidence", "edge_ids": ["E2"]},
            {"node": "miR156", "decision": "unresolved", "reason": "Identity needs review", "edge_ids": ["E3"]}]
    save(folder / "species_scope_review.json", {"decisions": rows[:-1]})
    with pytest.raises(ValueError, match="fixed queue"):
        verify_scope(tmp_path)
    save(folder / "species_scope_review.json", {"decisions": rows})
    assert verify_scope(tmp_path)["candidates"] == 3
    (folder / "pathway_plan.md").write_text("Review E1 and E3 as candidate pathway steps.")
    assert verify(tmp_path)["verified"]
    save(data / "builder_edge_evidence.json", {"edges": []})
    with pytest.raises(ValueError, match="evidence changed"):
        verify(tmp_path)
