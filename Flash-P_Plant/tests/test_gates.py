"""Environment gates (spec docs/superpowers/specs/2026-11-03-environment-gates-design.md): gate
records, level resolution from the encoded evidence tests, graded openness and the same-paper
pair finder."""
import json
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Agent" / "shared"))

from gates import Gate, env_value, find_gate_pairs, load_gates, openness, resolve_levels  # noqa: E402
from schemas.network import NetworkFile  # noqa: E402

NET = {"nodes": [{"id": "Photoperiod", "ty": "E", "wt": ["Long_Day"]},
                 {"id": "High_Temperature", "ty": "E", "wt": ["Normal_Temperature"]},
                 {"id": "G", "ty": "G"}, {"id": "P", "ty": "P"}], "edges": []}


def test_openness_is_graded_and_capped():
    assert openness(0.5, open_value=0.5, closed_value=1.0) == 1.0
    assert openness(1.0, open_value=0.5, closed_value=1.0) == 0.0
    assert abs(openness(0.75, 0.5, 1.0) - math.log(0.75) / math.log(0.5)) < 1e-12
    assert openness(0.25, 0.5, 1.0) == 1.0 and openness(1.5, 0.5, 1.0) == 0.0


def test_env_value_reads_modifier_and_supply():
    assert env_value("Photoperiod", {"Photoperiod": 0.5}, {}) == 0.5
    assert env_value("High_Temperature", {}, {"High_Temperature": 1.0}) == 2.0
    assert env_value("Photoperiod", {}, {}) == 1.0


def test_resolve_levels_pair_gate_acting_under_the_condition():
    tests = [{"id": "T1", "m": {"G": 0.0, "High_Temperature": 1.0}, "exo": {}, "ed": "nc"},
             {"id": "T2", "m": {"G": 0.0}, "exo": {"High_Temperature": 1.0}, "ed": "up"}]
    g = Gate(gid="G001", node="G", env="High_Temperature", on="High_Temperature", tests=("T1", "T2"))
    (r,), skipped = resolve_levels([g], tests, NET)
    assert (r.open_value, r.closed_value, skipped) == (2.0, 1.0, [])


def test_resolve_levels_pair_gate_acting_at_wild_type():
    tests = [{"id": "T1", "m": {"G": 0.0}, "exo": {}, "ed": "up"},
             {"id": "T2", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {}, "ed": "nc"}]
    g = Gate(gid="G001", node="G", env="Photoperiod", on="Long_Day", tests=("T1", "T2"))
    (r,), _ = resolve_levels([g], tests, NET)
    assert (r.open_value, r.closed_value) == (1.0, 0.5)


def test_resolve_levels_skips_with_reasons():
    g = Gate(gid="G009", node="Missing", env="Photoperiod", on="Long_Day", tests=("T1", "T2"))
    res, skipped = resolve_levels([g], [], NET)
    assert res == [] and skipped[0]["gid"] == "G009" and skipped[0]["reason"]
    not_env = Gate(gid="G010", node="G", env="P", on="x", tests=("T1", "T2"))
    res, skipped = resolve_levels([not_env], [], NET)
    assert res == [] and "ENVIRONMENT" in skipped[0]["reason"]


def test_find_gate_pairs_same_paper_shown_tests_only():
    tests = [
        {"id": "T1", "g": "G ko", "m": {"G": 0.0}, "exo": {}, "cb": "WT", "ed": "up", "d": "10.1/A"},
        {"id": "T2", "g": "G ko + Short_Day", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {},
         "cb": "condition", "ed": "nc", "d": "10.1/a"},
        {"id": "T3", "g": "G ko + Short_Day", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {},
         "cb": "condition", "ed": "nc", "d": "10.1/B"}]
    wt = {"Photoperiod": "Long_Day"}
    (c,) = find_gate_pairs(tests, {"Photoperiod"}, held=set(), wt_names=wt)
    assert (c["n"], c["e"], c["on"], c["tests"]) == ("G", "Photoperiod", "Long_Day", ["T1", "T2"])
    assert c["ev"] == "pair" and c["gid"] == "G001"
    assert find_gate_pairs(tests, {"Photoperiod"}, held={"T2"}, wt_names=wt) == []


def test_find_gate_pairs_condition_side_changed_names_the_condition():
    tests = [
        {"id": "T1", "g": "G ko", "m": {"G": 0.0}, "exo": {}, "cb": "WT", "ed": "nc", "d": "10.1/A"},
        {"id": "T2", "g": "G ko + High_Temperature", "m": {"G": 0.0}, "exo": {"High_Temperature": 1.0},
         "cb": "condition", "ed": "up", "d": "10.1/A"}]
    (c,) = find_gate_pairs(tests, {"High_Temperature"}, held=set(), wt_names={})
    assert (c["e"], c["on"]) == ("High_Temperature", "High_Temperature")


def test_find_gate_pairs_ignores_multi_gene_duplicates_and_same_direction():
    tests = [
        {"id": "T1", "g": "G ko", "m": {"G": 0.0}, "exo": {}, "cb": "WT", "ed": "up", "d": "10.1/A"},
        {"id": "T2", "g": "G ko + Short_Day", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {},
         "cb": "condition", "ed": "up", "d": "10.1/A"},
        {"id": "T3", "g": "G H ko", "m": {"G": 0.0, "H": 0.0}, "exo": {}, "cb": "WT", "ed": "up", "d": "10.1/A"},
        {"id": "T4", "g": "G H ko + Short_Day", "m": {"G": 0.0, "H": 0.0, "Photoperiod": 0.5}, "exo": {},
         "cb": "condition", "ed": "nc", "d": "10.1/A"},
        {"id": "T5", "g": "G ko + Short_Day", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {},
         "cb": "condition", "ed": "nc", "d": "10.1/A", "fl": ["duplicate_of:T2"]}]
    assert find_gate_pairs(tests, {"Photoperiod"}, held=set(), wt_names={"Photoperiod": "Long_Day"}) == []


def test_load_gates_reads_short_and_long_keys(tmp_path):
    p = tmp_path / "network.json"
    p.write_text(json.dumps({"metadata": {}, "nodes": [], "edges": [], "gates": [
        {"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Long_Day", "ev": "pair", "d": "10.1/A",
         "tests": ["T1", "T2"]},
        {"gid": "G002", "source": "G", "target": "P", "env": "High_Temperature", "on": "heat",
         "ev": "sentence", "doi": "10.1/B", "quote": "only under heat"}]}))
    a, b = load_gates(p)
    assert (a.node, a.env, a.tests, a.ev) == ("G", "Photoperiod", ("T1", "T2"), "pair")
    assert (b.source, b.target, b.node, b.quote) == ("G", "P", None, "only under heat")
    assert load_gates(tmp_path / "missing.json") == []


def test_network_schema_accepts_gates():
    base = {"metadata": {"flash_p_version": "x", "phenotype": "p", "species": "s", "created": "2026-11-03"},
            "nodes": [{"id": "G", "ty": "G"}], "edges": []}
    ok = {**base, "gates": [{"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Long_Day", "ev": "pair",
                             "tests": ["T1", "T2"]},
                            {"gid": "G002", "s": "G", "t": "P", "e": "Photoperiod", "on": "Long_Day",
                             "ev": "sentence", "qt": "acts only under long days"}]}
    assert len(NetworkFile.model_validate(ok).gates) == 2
    bad = {**base, "gates": [{"gid": "G003", "n": "G", "s": "G", "t": "P", "e": "Photoperiod", "on": "Long_Day"}]}
    with pytest.raises(Exception):
        NetworkFile.model_validate(bad)
    assert NetworkFile.model_validate(base).gates == []


def test_gate_on_a_regulated_environment_node_is_skipped():
    net = {**NET, "edges": [{"s": "G", "t": "Photoperiod", "x": 1}]}
    tests = [{"id": "T1", "m": {"G": 0.0}, "exo": {}, "ed": "up"},
             {"id": "T2", "m": {"G": 0.0, "Photoperiod": 0.5}, "exo": {}, "ed": "nc"}]
    g = Gate(gid="G001", node="G", env="Photoperiod", on="Long_Day", tests=("T1", "T2"))
    res, skipped = resolve_levels([g], tests, net)
    assert res == [] and "regulated" in skipped[0]["reason"]


def test_load_gates_reads_a_network_file_with_a_byte_order_mark(tmp_path):
    p = tmp_path / "network.json"
    p.write_text("﻿" + json.dumps({"metadata": {}, "nodes": [], "edges": [], "gates": [
        {"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Long_Day"}]}), encoding="utf-8")
    assert load_gates(p)[0].gid == "G001"


def test_dump_slim_leaves_out_an_empty_gates_list(tmp_path):
    import light_io
    base = {"metadata": {"flash_p_version": "x", "phenotype": "p", "species": "s", "created": "2026-11-03"},
            "nodes": [{"id": "G", "ty": "G"}], "edges": []}
    light_io.dump_slim(str(tmp_path / "a.json"), base, "network")
    assert "gates" not in json.loads((tmp_path / "a.json").read_text())
    gate = {"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Long_Day", "ev": "pair", "tests": ["T1", "T2"]}
    light_io.dump_slim(str(tmp_path / "b.json"), {**base, "gates": [gate]}, "network")
    assert json.loads((tmp_path / "b.json").read_text())["gates"][0]["gid"] == "G001"
