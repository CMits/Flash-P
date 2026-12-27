"""The Studio payload carries each ENVIRONMENT node's condition presets (read from the tests'
encoding) and any network gates with their levels resolved (spec 2026-11-03 §5, §7)."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Agent" / "shared"))

import network_to_studio as studio  # noqa: E402

NODES = [{"id": "Photoperiod", "ty": "E", "wt": ["Long_Day"]}, {"id": "High_Temperature", "ty": "E"},
         {"id": "X", "ty": "G"}, {"id": "Y", "ty": "G"}, {"id": "P", "ty": "P"}]


def t(tid, g, m=None, exo=None, ed="up", cb="WT", d="10.1/a"):
    return {"id": tid, "g": g, "m": m or {}, "exo": exo or {}, "ed": ed, "cb": cb, "d": d}


def test_presets_come_from_the_tests():
    tests = [t("T1", "X ko + Short_Day", {"X": 0.0, "Photoperiod": 0.5}, cb="condition"),
             t("T2", "X ko + Short_Day", {"X": 0.0, "Photoperiod": 0.5}, cb="condition"),
             t("T3", "Y oe + High_Temperature", {"Y": 2.0}, {"High_Temperature": 1.0}, cb="condition")]
    c = studio._conditions({"nodes": NODES, "edges": []}, tests)
    assert c["Photoperiod"] == {"wt": "Long Day", "presets": [{"name": "Short Day", "value": 0.5},
                                                              {"name": "Long Day", "value": 1.0}]}
    assert c["High_Temperature"] == {"wt": "Normal", "presets": [{"name": "Normal", "value": 1.0},
                                                                 {"name": "High Temperature", "value": 2.0}]}


def test_preset_name_skips_parts_naming_the_perturbed_gene():
    nodes = NODES + [{"id": "MIR157C", "ty": "G"}]
    tests = [t(f"T{i}", "MIR157C ko + Short_Day", {"MIR157C": 0.0, "Photoperiod": 0.5}) for i in range(3)]
    tests.append(t("T9", "Short_Day", {"Photoperiod": 0.5}))
    c = studio._conditions({"nodes": nodes, "edges": []}, tests)
    assert c["Photoperiod"]["presets"][0] == {"name": "Short Day", "value": 0.5}


def test_unnamed_level_falls_back_to_node_and_value():
    c = studio._conditions({"nodes": NODES, "edges": []}, [t("T1", "X ko", {"X": 0.0, "Photoperiod": 0.75})])
    assert {"name": "Photoperiod ×0.75", "value": 0.75} in c["Photoperiod"]["presets"]


def test_at_most_six_presets():
    tests = [t(f"T{i}", f"Level_{i}", {"Photoperiod": v}) for i, v in enumerate((0.1, 0.2, 0.3, 0.4, 0.6, 0.8, 1.5, 2.0))]
    c = studio._conditions({"nodes": NODES, "edges": []}, tests)
    assert len(c["Photoperiod"]["presets"]) == 6
    assert {"name": "Long Day", "value": 1.0} in c["Photoperiod"]["presets"]


def test_no_environment_nodes_no_conditions():
    assert studio._conditions({"nodes": [{"id": "X", "ty": "G"}], "edges": []}, []) == {}


PAIR = [t("T1", "X ko", {"X": 0.0}, ed="up", cb="WT"),
        t("T2", "X ko + Short_Day", {"X": 0.0, "Photoperiod": 0.5}, ed="nc", cb="condition")]


def test_network_gates_are_embedded_with_resolved_levels():
    network = {"nodes": NODES, "edges": [{"s": "X", "t": "P", "x": 1}],
               "gates": [{"gid": "G001", "n": "X", "e": "Photoperiod", "on": "Long_Day", "ev": "pair",
                          "d": "10.1/a", "tests": ["T1", "T2"]}]}
    gates, skipped = studio._gates(network, PAIR)
    assert skipped == []
    assert gates == [{"gid": "G001", "n": "X", "e": "Photoperiod", "on": "Long_Day", "open": 1.0, "closed": 0.5,
                      "source": "literature", "papers": 1, "doi": "10.1/a"}]


def test_unresolvable_gate_is_left_out_and_reported():
    network = {"nodes": NODES, "edges": [], "gates": [{"gid": "G002", "n": "Missing", "e": "Photoperiod",
                                                       "on": "Long_Day", "tests": ["T1", "T2"]}]}
    gates, skipped = studio._gates(network, PAIR)
    assert gates == [] and skipped[0]["gid"] == "G002" and "Missing" in skipped[0]["reason"]


def test_no_gates_key_gives_nothing():
    assert studio._gates({"nodes": NODES, "edges": []}, PAIR) == ([], [])


def _run_folder(root: Path, with_gate=True) -> Path:
    net = root / "Gated_Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"flash_p_version": "test", "phenotype": "P", "species": "Oryza sativa", "created": "2026-11-03",
            "phenotype_node": "P"}
    network = {"metadata": meta, "nodes": [{**n, "src": n["ty"] != "P"} for n in NODES],
               "edges": [{"s": "X", "t": "P", "x": 1, "eid": "E001", "d": "10.1/a"},
                         {"s": "Photoperiod", "t": "P", "x": 1, "eid": "E002", "d": "10.1/a"}]}
    if with_gate:
        network["gates"] = [{"gid": "G001", "n": "X", "e": "Photoperiod", "on": "Long_Day", "ev": "pair",
                             "d": "10.1/a", "tests": ["T1", "T2"]}]
    (net / "network" / "network.json").write_text(json.dumps(network))
    eqs = [{"n": n["id"], "ty": n["ty"], "src": n["ty"] != "P", "a": ["X", "Photoperiod"] if n["id"] == "P" else [],
            "inh": [], "f": ""} for n in NODES]
    (net / "network" / "algebraic_equations.json").write_text(json.dumps({"metadata": meta, "equations": eqs}))
    rows = [{**r, "pt": "ko", "ng": sorted(r["m"]), "rt": "em", "sp": "Oryza sativa"} for r in PAIR]
    (net / "data" / "reconciled_perturbation_dataset.json").write_text(
        json.dumps({"metadata": meta, "perturbations": rows}))
    return net


def _payload(root: Path) -> dict:
    r = subprocess.run([sys.executable, str(ROOT / "Agent" / "shared" / "network_to_studio.py"), str(root),
                        "--no-open", "--lean"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    html = (root / "Flash-P_Studio.html").read_text(encoding="utf-8")
    start = html.index('<script id="flashp-data" type="application/json">')
    blob = html[html.index(">", start) + 1: html.index("</script>", start)]
    return json.loads(blob.replace("<\\/", "</"))


def test_studio_html_carries_conditions_and_gates(tmp_path):
    _run_folder(tmp_path)
    entry = _payload(tmp_path)["networks"][0]
    assert entry["conditions"]["Photoperiod"]["presets"] == [{"name": "Short Day", "value": 0.5},
                                                             {"name": "Long Day", "value": 1.0}]
    assert entry["gates"][0]["gid"] == "G001" and entry["gates"][0]["closed"] == 0.5


def test_network_without_gates_has_no_gates_key(tmp_path):
    _run_folder(tmp_path, with_gate=False)
    entry = _payload(tmp_path)["networks"][0]
    assert "gates" not in entry and "conditions" in entry


def test_preset_named_like_the_wild_type_gets_its_level():
    tests = [t("T1", "Long_Day", {}, {"Photoperiod": 1.0}), t("T2", "X ko + Short_Day", {"X": 0.0, "Photoperiod": 0.5})]
    names = [p["name"] for p in studio._conditions({"nodes": NODES, "edges": []}, tests)["Photoperiod"]["presets"]]
    assert names == ["Short Day", "Long Day", "Long Day (×2)"]


def test_two_levels_with_one_name_are_told_apart():
    tests = [t("T1", "Chilling", {"Photoperiod": 0.5}), t("T2", "Chilling", {"Photoperiod": 0.5}),
             t("T3", "Chilling", {"Photoperiod": 2.0})]
    names = [p["name"] for p in studio._conditions({"nodes": NODES, "edges": []}, tests)["Photoperiod"]["presets"]]
    assert names == ["Chilling", "Long Day", "Chilling (×2)"]


# ---- named combinations of conditions (scenarios) --------------------------------------------
def test_scenarios_are_the_tests_combinations_most_used_first():
    tests = [t("T1", "X ko + Short_Day", {"X": 0.0, "Photoperiod": 0.5}),
             t("T2", "Y ko + Short_Day", {"Y": 0.0, "Photoperiod": 0.5}),
             t("T3", "X ko + Short_Day + High_Temperature", {"X": 0.0, "Photoperiod": 0.5}, {"High_Temperature": 1.0}),
             t("T4", "X ko", {"X": 0.0})]
    net = {"nodes": NODES, "edges": []}
    cond = studio._conditions(net, tests)
    assert studio._scenarios(cond, tests) == [
        {"name": "Short Day", "values": {"Photoperiod": 0.5}, "tests": 2},
        {"name": "Short Day + High Temperature", "values": {"Photoperiod": 0.5, "High_Temperature": 2.0}, "tests": 1}]


def test_scenarios_skip_levels_without_a_preset_and_cap_at_twelve():
    tests = [t(f"T{i}", "x", {"Photoperiod": 0.5 + i / 100}) for i in range(20)]
    net = {"nodes": NODES, "edges": []}
    cond = studio._conditions(net, tests)          # 6 presets: wild type + 5 levels
    scen = studio._scenarios(cond, tests)
    assert len(scen) == 5 and all(len(s["values"]) == 1 for s in scen)
    many = [t(f"T{i}", "x", {"Photoperiod": v}, {"High_Temperature": h})
            for i, (v, h) in enumerate([(a, b) for a in (0.5, 2.0) for b in (0.5, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0)])]
    assert len(studio._scenarios(studio._conditions(net, many), many)) <= 12


def test_studio_entry_carries_scenarios(tmp_path):
    _run_folder(tmp_path)
    entry = _payload(tmp_path)["networks"][0]
    assert entry["scenarios"] == [{"name": "Short Day", "values": {"Photoperiod": 0.5}, "tests": 1}]


def test_preset_name_prefers_a_label_part_about_its_own_node():
    tests = [t("T1", "X ko + Short_Day + High_Temperature", {"X": 0.0, "Photoperiod": 0.5}, {"High_Temperature": 1.0})]
    c = studio._conditions({"nodes": NODES, "edges": []}, tests)
    assert {"name": "High Temperature", "value": 2.0} in c["High_Temperature"]["presets"]
    assert {"name": "Short Day", "value": 0.5} in c["Photoperiod"]["presets"]
