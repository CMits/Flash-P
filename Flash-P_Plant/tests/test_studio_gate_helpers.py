"""Pure helpers the Studio page uses for gates and conditions (flashp-sim.js), run under Node."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DRIVER = ROOT / "tests" / "js" / "sim_driver.js"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def call(tmp_path, name, *args):
    p = tmp_path / "job.json"
    p.write_text(json.dumps({"call": name, "args": list(args)}))
    r = subprocess.run(["node", str(DRIVER), str(p)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


PHOTO = {"wt": "Long Day", "presets": [{"name": "Short Day", "value": 0.5}, {"name": "Long Day", "value": 1.0}]}
NITRO = {"wt": "Normal", "presets": [{"name": "Low Nitrogen", "value": 0.5}, {"name": "Normal", "value": 1.0},
                                     {"name": "High Nitrogen", "value": 2.0}]}
CONDITIONS = {"Photoperiod": PHOTO, "Nitrogen": NITRO}
NET = {"nodes": [{"id": "Photoperiod", "ty": "ENVIRONMENT"}, {"id": "Nitrogen", "ty": "ENVIRONMENT"},
                 {"id": "G", "ty": "GENE"}, {"id": "Q", "ty": "GENE"}, {"id": "Lone", "ty": "GENE"},
                 {"id": "P", "ty": "PHENOTYPE"}],
       "edges": [{"s": "G", "t": "Q", "x": 1}, {"s": "Q", "t": "P", "x": 1}, {"s": "Photoperiod", "t": "P", "x": 1}]}
ALG = {"equations": [{"n": "Photoperiod", "a": [], "inh": []}, {"n": "Nitrogen", "a": [], "inh": []},
                     {"n": "G", "a": [], "inh": []}, {"n": "Q", "a": ["G"], "inh": []}, {"n": "Lone", "a": [], "inh": []},
                     {"n": "P", "a": ["Q", "Photoperiod"], "inh": []}]}


def test_options_for_a_node_with_one_condition(tmp_path):
    assert call(tmp_path, "gateOptions", "Photoperiod", PHOTO) == [
        {"label": "Photoperiod: Short Day", "e": "Photoperiod", "on": "Short Day", "open": 0.5, "closed": 1},
        {"label": "Photoperiod: Long Day (off at Short Day)", "e": "Photoperiod", "on": "Long Day", "open": 1,
         "closed": 0.5}]


def test_options_for_a_node_with_conditions_on_both_sides(tmp_path):
    labels = [o["label"] for o in call(tmp_path, "gateOptions", "Nitrogen", NITRO)]
    assert labels == ["Nitrogen: Low Nitrogen", "Nitrogen: High Nitrogen", "Nitrogen: Normal (off at Low Nitrogen)",
                      "Nitrogen: Normal (off at High Nitrogen)"]


def test_no_options_for_a_node_with_only_its_wild_type(tmp_path):
    assert call(tmp_path, "gateOptions", "Silicon", {"wt": "Normal", "presets": [{"name": "Normal", "value": 1.0}]}) == []


OPT = {"label": "Photoperiod: Short Day", "e": "Photoperiod", "on": "Short Day", "open": 0.5, "closed": 1}


def test_user_gate_on_a_gene(tmp_path):
    out = call(tmp_path, "makeUserGate", NET, ALG, {"n": "G"}, OPT)
    assert out == {"gate": {"gid": "U:G", "n": "G", "e": "Photoperiod", "on": "Short Day", "open": 0.5,
                            "closed": 1, "source": "user"}}


def test_user_gate_on_a_gene_without_connections_is_refused(tmp_path):
    assert call(tmp_path, "makeUserGate", NET, ALG, {"n": "Lone"}, OPT) == {
        "error": "Lone has no connections in the model to gate"}


def test_user_gate_on_a_connection(tmp_path):
    out = call(tmp_path, "makeUserGate", NET, ALG, {"s": "G", "t": "Q"}, OPT)
    assert out["gate"]["gid"] == "U:G>Q" and out["gate"]["s"] == "G" and out["gate"]["t"] == "Q"
    assert call(tmp_path, "makeUserGate", NET, ALG, {"s": "G", "t": "P"}, OPT) == {
        "error": "G → P is not a connection in the model"}


def test_covered_edges(tmp_path):
    assert call(tmp_path, "coveredEdges", NET, ALG, {"n": "Q"}) == [["Q", "P"]]


def test_sanitise_drops_stale_and_malformed_gates(tmp_path):
    good = {"gid": "U:G", "n": "G", "e": "Photoperiod", "on": "Short Day", "open": 0.5, "closed": 1, "source": "user"}
    stored = [good, {**good, "gid": "U:Gone", "n": "Gone"}, {**good, "open": 0.3}, "junk", None,
              {**good, "e": "Missing_Env"}]
    assert call(tmp_path, "sanitiseUserGates", stored, NET, ALG, CONDITIONS) == [good]
    assert call(tmp_path, "sanitiseUserGates", "not a list", NET, ALG, CONDITIONS) == []


def test_describe_conditions(tmp_path):
    assert call(tmp_path, "describeConditions", {"Photoperiod": 0.5}, CONDITIONS) == "short day"
    assert call(tmp_path, "describeConditions", {"Photoperiod": 0.5, "Nitrogen": 2.0}, CONDITIONS) == \
        "short day, high nitrogen"
    assert call(tmp_path, "describeConditions", {"Photoperiod": 1.0}, CONDITIONS) == ""
    assert call(tmp_path, "describeConditions", {"Photoperiod": 0.3}, CONDITIONS) == "Photoperiod ×0.3"


SCEN = [{"name": "Short Day", "values": {"Photoperiod": 0.5}, "tests": 2},
        {"name": "Short Day + High Nitrogen", "values": {"Photoperiod": 0.5, "Nitrogen": 2.0}, "tests": 1}]


def test_match_scenario(tmp_path):
    assert call(tmp_path, "matchScenario", {}, SCEN) == "wt"
    assert call(tmp_path, "matchScenario", {"Photoperiod": 0.5}, SCEN) == 0
    assert call(tmp_path, "matchScenario", {"Nitrogen": 2.0, "Photoperiod": 0.5}, SCEN) == 1
    assert call(tmp_path, "matchScenario", {"Nitrogen": 2.0}, SCEN) == "custom"
