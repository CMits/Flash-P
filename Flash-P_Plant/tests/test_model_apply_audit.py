import pytest

from model_judge_audit import save
from model_apply_audit import prepare, verify


def test_apply_audit_requires_complete_decisions_and_scoped_evidence(tmp_path):
    network = tmp_path / "network"
    network.mkdir()
    (tmp_path / "data").mkdir()
    e1 = {"eid": "E1", "s": "A", "t": "P", "x": 1, "d": "10.1/a"}
    e2 = {"eid": "E2", "s": "B", "t": "A", "x": -1, "d": "10.1/b"}
    nodes = [{"id": node} for node in ("A", "P")]
    original = {"nodes": nodes, "edges": [e1]}
    save(tmp_path / "data/curated_edges.json", {"edges": [e1, e2]})
    save(network / "network.json", original)
    save(network / "judge_review_iteration_1.json", {"suggestions": [
        {"type": "add_edge", "edge_ids": ["E2"]},
        {"type": "literature_gap", "edge_ids": []},
    ]})
    prepare(tmp_path)
    save(network / "network.json", {"nodes": [*nodes, {"id": "B"}], "edges": [e1, e2]})
    prepare(tmp_path)  # The native worker may call prepare after desktop preparation.
    assert (network / "apply_prior/network.json").read_bytes() != (network / "network.json").read_bytes()
    equations = {"equations": [{"n": "A", "inh": ["B"]}, {"n": "P", "a": ["A"]}, {"n": "B"}]}
    for name in ("algebraic_equations.json", "ode_equations.json"):
        save(network / name, equations)
    save(network / "node_annotations.json", {"annotations": [{"n": node} for node in ("A", "P", "B")]})
    decisions = [{"suggestion": 1, "decision": "applied", "reason": "Signed inhibition", "edge_ids": ["E2"]},
                 {"suggestion": 2, "decision": "deferred", "reason": "Missing source", "edge_ids": []}]
    save(network / "judge_apply_decisions.json", {"decisions": decisions})
    assert verify(tmp_path)["after_edges"] == 2
    save(network / "judge_apply_decisions.json", {"decisions": decisions[:1]})
    with pytest.raises(ValueError, match="Every original suggestion"):
        verify(tmp_path)
    decisions[0]["edge_ids"] = []
    save(network / "judge_apply_decisions.json", {"decisions": decisions})
    with pytest.raises(ValueError, match="Unexplained model relationship"):
        verify(tmp_path)
