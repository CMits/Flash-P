"""Task 2 regression tests: light_io helpers and TOON edge cases (spec §2.2, D6)."""

import hashlib
import json

import pytest

import light_io
import toon_codec

LONG_NODE_TYPES = {"GENE", "HORMONE", "METABOLITE", "ENVIRONMENT", "PROTEIN_COMPLEX",
                   "REGULATORY_RNA", "PHENOTYPE", "PROCESS"}


# ---------------------------------------------------------------------------
# get_doi
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("rec, expected", [
    ({"doi": "10.1/a", "d": "10.1/b"}, "10.1/a"),
    ({"d": "10.1/b"}, "10.1/b"),
    ({"doi": "", "d": "10.1/b"}, "10.1/b"),
    ({"doi": " 10.1/a "}, "10.1/a"),
    ({"evidence": [{"doi": "10.1/c"}, {"doi": "10.1/x"}]}, "10.1/c"),
    ({"evidence": ["junk", {"doi": "10.1/c"}]}, "10.1/c"),
    ({"evidence": [{"source": {"doi": "10.1/d"}}]}, "10.1/d"),
    ({"evidence": {"doi": "10.1/e"}}, "10.1/e"),
    ({"evidence": {"source": {"doi": "10.1/f"}}}, "10.1/f"),
    ({"evidence": "a verbatim sentence from evidence.json"}, ""),
    ({"evidence": []}, ""),
    ({}, ""),
])
def test_get_doi(rec, expected):
    assert light_io.get_doi(rec) == expected


def test_get_doi_non_dict_and_alias():
    assert light_io.get_doi(None) == ""
    assert light_io._doi_from is light_io.get_doi


# ---------------------------------------------------------------------------
# enum normalisers
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    ("up", "increased"), ("dn", "decreased"), ("nc", "unchanged"),
    ("Up", "increased"), ("INCREASED", "increased"), ("Increased", "increased"),
    ("decreased", "decreased"), ("Unchanged", "unchanged"), (" up ", "increased"),
    ("sideways", "sideways"),
])
def test_normalise_direction(raw, expected):
    assert light_io.normalise_direction(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("G", "GENE"), ("gene", "GENE"), ("GENE", "GENE"), ("Phenotype", "PHENOTYPE"),
    ("P", "PHENOTYPE"), ("PC", "PROTEIN_COMPLEX"), ("protein_complex", "PROTEIN_COMPLEX"),
    ("PR", "PROCESS"), ("R", "REGULATORY_RNA"), ("mystery", "mystery"),
])
def test_normalise_node_type(raw, expected):
    assert light_io.normalise_node_type(raw) == expected


def test_normalisers_pass_non_strings_through():
    assert light_io.normalise_direction(None) is None
    assert light_io.normalise_node_type(3) == 3


# ---------------------------------------------------------------------------
# sha256_file
# ---------------------------------------------------------------------------
def test_sha256_file(tmp_path):
    p = tmp_path / "x.bin"
    payload = b"perturbation dataset\r\n" * 1000
    p.write_bytes(payload)
    assert light_io.sha256_file(str(p)) == hashlib.sha256(payload).hexdigest()


# ---------------------------------------------------------------------------
# read_raw (public, TOON-safe)
# ---------------------------------------------------------------------------
TOON_CURATED = (
    '#meta {"metadata": {"species": "Pisum sativum"}, "nodes": {"A": "G", "B": "P"}}\n'
    "edges[2]{eid,s,t,x,d}:\n"
    "E001\tA\tB\t1\t10.1105/tpc.106.048934\n"
    "E002\tB\tA\t-1\t\n"
)


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_bytes(text.encode("utf-8"))
    return p


@pytest.mark.parametrize("variant", ["plain", "leading_blank", "crlf", "cr", "bom_crlf_blank"])
def test_read_raw_toon_variants(tmp_path, variant):
    text = TOON_CURATED
    if variant == "leading_blank":
        text = "\n  \n" + text
    elif variant == "crlf":
        text = text.replace("\n", "\r\n")
    elif variant == "cr":
        text = text.replace("\n", "\r")
    elif variant == "bom_crlf_blank":
        text = "﻿\r\n" + text.replace("\n", "\r\n")
    p = _write(tmp_path, "curated_edges.json", text)
    d = light_io.read_raw(str(p))
    assert d["metadata"]["species"] == "Pisum sativum"
    assert d["nodes"] == {"A": "G", "B": "P"}
    assert [e["eid"] for e in d["edges"]] == ["E001", "E002"]
    assert [e["x"] for e in d["edges"]] == [1, -1]
    assert d["edges"][0]["d"] == "10.1105/tpc.106.048934"
    assert d["edges"][1]["d"] == ""


def test_read_raw_json_with_crlf_and_leading_blank(tmp_path):
    p = _write(tmp_path, "network.json", '\r\n{"metadata": {},\r\n "nodes": [], "edges": []}\r\n')
    assert light_io.read_raw(str(p)) == {"metadata": {}, "nodes": [], "edges": []}


def test_read_raw_kind_defaults_and_alias(tmp_path):
    p = _write(tmp_path, "curated_edges.json", TOON_CURATED)
    assert light_io.read_raw(str(p)) == light_io.read_raw(str(p), "curated_edges")
    assert light_io._read_raw is light_io.read_raw


def test_read_raw_keeps_numeric_looking_ids_as_strings(tmp_path):
    text = ('#meta {"metadata": {}}\n'
            "perturbations[2]{id,g,pt,ed,sp,d}:\n"
            "001\t1234\tko\tup\t\t\n"
            "T002\tTrue\toe\tdn\t\t\n")
    p = _write(tmp_path, "perturbation_dataset.json", text)
    recs = light_io.read_raw(str(p))["perturbations"]
    assert recs[0]["id"] == "001" and recs[0]["g"] == "1234"
    assert recs[1]["g"] == "True"


def test_read_raw_empty_file_raises(tmp_path):
    p = _write(tmp_path, "curated_edges.json", "\n\n")
    with pytest.raises(ValueError):
        light_io.read_raw(str(p))


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_fixture_curated_edges_toon_read_raw_and_load(net_copy, name):
    root = net_copy(name)
    p = root / "data" / "curated_edges.json"
    raw = light_io.read_raw(str(p))
    full = light_io.load(str(p))
    assert len(raw["edges"]) == len(full["edges"]) > 0
    assert all(isinstance(e["eid"], str) for e in raw["edges"])
    types = {e["source_type"] for e in full["edges"]} | {e["target_type"] for e in full["edges"]}
    assert types <= LONG_NODE_TYPES
    # The same file after a Windows editor touched it reads identically.
    p.write_bytes(b"\r\n" + p.read_bytes().replace(b"\n", b"\r\n"))
    assert light_io.read_raw(str(p)) == raw


# ---------------------------------------------------------------------------
# load() uses the normalisers and the new reconciled short keys
# ---------------------------------------------------------------------------
def test_load_normalises_enum_spellings(tmp_path):
    cur = {"metadata": {}, "nodes": {"A": "gene", "B": "Phenotype"},
           "edges": [{"eid": "E1", "s": "A", "t": "B", "x": 1}]}
    p = tmp_path / "curated_edges.json"
    p.write_text(json.dumps(cur))
    d = light_io.load(str(p))
    assert d["nodes"] == {"A": "GENE", "B": "PHENOTYPE"}
    assert (d["edges"][0]["source_type"], d["edges"][0]["target_type"]) == ("GENE", "PHENOTYPE")

    net = {"metadata": {}, "nodes": [{"id": "A", "ty": "g"}, {"id": "B", "ty": "P"}], "edges": []}
    p = tmp_path / "network.json"
    p.write_text(json.dumps(net))
    assert [n["type"] for n in light_io.load(str(p))["nodes"]] == ["GENE", "PHENOTYPE"]

    pert = {"metadata": {}, "perturbations": [
        {"id": "T1", "g": "A", "pt": "ko", "ed": "Increased"},
        {"id": "T2", "g": "A", "pt": "oe", "ed": "DN"}]}
    p = tmp_path / "perturbation_dataset.json"
    p.write_text(json.dumps(pert))
    dirs = [r["expected_direction"] for r in light_io.load(str(p))["perturbations"]]
    assert dirs == ["increased", "decreased"]


def test_load_reconciled_expands_new_short_keys(tmp_path):
    rec = {"metadata": {"phenotype_node": "B"}, "perturbations": [
        {"id": "T1", "g": "A", "pt": "ko", "ed": "up", "ng": ["A"], "m": {"A": 0.0},
         "sp": "Pisum sativum", "ed0": "dn", "fl": ["opposite_class_cue"], "bm": {"A": 0.0}},
        {"id": "T2", "g": "A", "pt": "oe", "ed": "Unchanged", "ng": ["A"], "m": {"A": 2.0}}]}
    p = tmp_path / "reconciled_perturbation_dataset.json"
    p.write_text(json.dumps(rec))
    r1, r2 = light_io.load(str(p))["perturbations"]
    assert r1["species"] == "Pisum sativum"
    assert r1["expected_direction"] == "increased"
    assert r1["original_expected_direction"] == "decreased"
    assert r1["flags"] == ["opposite_class_cue"]
    assert r1["baseline_modifiers"] == {"A": 0.0}
    assert r1["phenotype_node"] == "B"
    assert r2["expected_direction"] == "unchanged"
    assert "original_expected_direction" not in r2


# ---------------------------------------------------------------------------
# toon_codec edge cases
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cell, expected", [
    ("001", "001"), ("-007", "-007"), ("00.5", "00.5"), ("E001", "E001"),
    ("0", 0), ("-1", -1), ("42", 42), ("0.5", 0.5), ("-1.25", -1.25), (".5", 0.5),
    ("True", True), ("False", False), ("", ""),
])
def test_parse_scalar_only_coerces_canonical_numbers(cell, expected):
    got = toon_codec._parse_scalar(cell)
    assert got == expected and type(got) is type(expected)


def test_decode_str_columns_are_never_coerced():
    _, _, recs = toon_codec.decode("t[1]{id,x}:\n1234\t5\n", str_columns={"id"})
    assert recs == [{"id": "1234", "x": 5}]


def test_roundtrip_keeps_leading_zero_id():
    recs = [{"eid": "001", "s": "A", "t": "B", "x": -1}]
    text = toon_codec.encode_records("edges", ["eid", "s", "t", "x"], recs)
    assert toon_codec.decode(text)[2] == recs


def test_decode_tolerates_leading_blank_lines_and_crlf():
    text = "\r\n\r\nt[2]{a,b}:\r\nx\t1\r\ny\t2\r\n"
    assert toon_codec.decode(text) == ("t", ["a", "b"], [{"a": "x", "b": 1}, {"a": "y", "b": 2}])


def test_dump_slim_writes_json_only(tmp_path, net_copy):
    net = net_copy("Bud_Outgrowth_In_Pea")               # its curated file is legacy TOON
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    out = tmp_path / "curated_edges.json"
    assert light_io.dump_slim(str(out), cur, "curated_edges") == "json"
    assert not out.read_text().startswith("#meta")
    assert json.loads(out.read_text())["edges"]
    assert light_io.load(str(out))["edges"][0]["doi"] == cur["edges"][0]["doi"]


def test_toon_helper_roundtrip(tmp_path, net_copy):
    from toon_helpers import write_toon
    net = net_copy("Stay_Green_In_Sorghum")               # JSON curated file
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    p = tmp_path / "curated_edges.json"
    write_toon(p, cur, "curated_edges")
    assert p.read_text().startswith("#meta")
    back = light_io.load(str(p))
    assert len(back["edges"]) == len(cur["edges"])
    assert back["edges"][0]["doi"] == cur["edges"][0]["doi"]
