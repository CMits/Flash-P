import pytest

from model_judge_audit import load, save
from perturbation_reconciliation import merge, prepare


def test_reconciliation_preserves_sources_and_accounts_for_all_tests(tmp_path):
    data = tmp_path / "data"
    network = tmp_path / "network"
    data.mkdir()
    network.mkdir()
    raw = {"metadata":{"phenotype_node":"Trait"}, "perturbations":[
        {"id":"T001","g":"Gene","pt":"knockout","ed":"up","d":"10.1234/a","sp":"Species one","qt":"Loss increased the trait.","v":"q"},
        {"id":"T002","g":"Missing","pt":"knockout","ed":"dn","d":"10.1234/b","qt":"Loss reduced the trait."},
    ]}
    save(data / "perturbation_dataset.json", raw)
    save(network / "network.json", {"metadata":{"phenotype_node":"Trait"},"nodes":[{"id":"Gene","ty":"G","al":["Alias"]}]})
    original = (data / "perturbation_dataset.json").read_bytes()
    assert prepare(tmp_path) == (2, 1)
    folder = data / "perturbation_reconciliation"
    part = folder / "parts/part_01.json"
    row = {"id":"T001","decision":"encoded","reason":"Exact loss vs wild type.",
           "encoding":{"ng":["Gene"],"m":{"Gene":0.0},"exo":{},"cb":"WT","rt":"em"}}
    save(part, {"decisions":[row]})
    with pytest.raises(ValueError, match="Missing decisions"):
        merge(tmp_path)
    excluded = {"id":"T002","decision":"excluded","category":"no_node","reason":"Missing locus."}
    save(part, {"decisions":[row,excluded]})
    assert merge(tmp_path) == {"total":2,"encoded":1,"excluded":1}
    result = load(data / "reconciled_perturbation_dataset.json")["perturbations"][0]
    assert result["ed"] == "up" and result["d"] == "10.1234/a"
    assert result["sp"] == "Species one"
    assert result["fl"] == ["evidence_ungrounded"]
    assert merge(tmp_path, verify_only=True)["evidence_quality"] == {"ungrounded":1}
    assert (data / "perturbation_dataset.json").read_bytes() == original
    row["encoding"]["ng"] = ["Other"]
    save(part, {"decisions":[row,excluded]})
    with pytest.raises(ValueError, match="existing model nodes"):
        merge(tmp_path)
