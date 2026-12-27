"""Plan 3 Task 1: composite members (mb), inverse measure (inv), phenotype orientation
metadata, FixApplied.test_id, the composite_collapse failure category and the LEXICON rows
(addendum P2, P3, P5, P6)."""

import json
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

import light_io
from schemas import (
    FixApplied,
    NetworkFile,
    NetworkNode,
    PerturbationDatasetFile,
    RawPerturbation,
    ReconciledPerturbation,
    ReconciledPerturbationFile,
)
from schemas.literature import CuratedEdgesMetadata, PerturbationDatasetMetadata
from schemas.validation import FailureEntry

sys.path.insert(0, str(Path(__file__).resolve().parent / "instruction_lint"))
import lint  # noqa: E402


# ---------------------------------------------------------------------------
# NetworkNode.members / mb
# ---------------------------------------------------------------------------
def _node(**kw):
    return NetworkNode.model_validate({"id": "SMXL678", "ty": "G", **kw})


def test_members_short_and_long_key():
    assert _node(mb=["SMXL6", "SMXL7", "SMXL8"]).members == ["SMXL6", "SMXL7", "SMXL8"]
    assert _node(members=["CKX1", "CKX2"]).members == ["CKX1", "CKX2"]


@pytest.mark.parametrize("raw", [None, "", []])
def test_members_absent_or_blank_means_not_composite(raw):
    kw = {} if raw is None else {"mb": raw}
    assert _node(**kw).members == []


def test_members_are_stripped():
    assert _node(mb=[" SMXL6", "SMXL7 "]).members == ["SMXL6", "SMXL7"]


@pytest.mark.parametrize("raw, message", [
    (["SMXL6"], "at least 2"),
    (["SMXL6", "smxl6"], "duplicate"),
    (["SMXL6", "SMXL678"], "own id"),
    (["SMXL6", "  "], "empty"),
])
def test_members_rejected(raw, message):
    with pytest.raises(ValidationError, match=message):
        _node(mb=raw)


def _network(nodes):
    return {"metadata": {"species": "Pisum sativum"},
            "nodes": nodes,
            "edges": [{"s": "SMXL678", "t": "BRC1", "x": -1, "eid": "E001",
                       "d": "10.1105/tpc.113.115139"}]}


def test_network_dump_slim_omits_empty_members(tmp_path):
    p = tmp_path / "network.json"
    light_io.dump_slim(str(p), _network([
        {"id": "SMXL678", "ty": "G", "src": True, "mb": ["SMXL6", "SMXL7", "SMXL8"]},
        {"id": "BRC1", "ty": "G", "src": False}]), "network")
    composite, plain = json.loads(p.read_text())["nodes"]
    assert composite["mb"] == ["SMXL6", "SMXL7", "SMXL8"]
    assert "mb" not in plain
    NetworkFile.model_validate(json.loads(p.read_text()))


def test_network_load_expands_members_and_round_trips(tmp_path):
    """check_network_structure --fix loads the long form and writes it back with dump_slim."""
    p = tmp_path / "network.json"
    light_io.dump_slim(str(p), _network([
        {"id": "SMXL678", "ty": "G", "mb": ["SMXL6", "SMXL7"]},
        {"id": "BRC1", "ty": "G"}]), "network")
    loaded = light_io.load(str(p))
    assert loaded["nodes"][0]["members"] == ["SMXL6", "SMXL7"]
    light_io.dump_slim(str(p), loaded, "network")
    assert json.loads(p.read_text())["nodes"][0]["mb"] == ["SMXL6", "SMXL7"]


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_fixture_networks_have_no_members_after_dump(net_copy, name, tmp_path):
    net = net_copy(name)
    out = tmp_path / "network.json"
    light_io.dump_slim(str(out), light_io.load(str(net / "network" / "network.json")), "network")
    assert not any("mb" in n for n in json.loads(out.read_text())["nodes"])


# ---------------------------------------------------------------------------
# inverse_measure / inv on Step 1 and reconciled tests
# ---------------------------------------------------------------------------
RAW = {"id": "T001", "g": "SbSGR", "pt": "kd", "ed": "up", "sp": "Sorghum bicolor",
       "d": "10.1111/tpj.12345"}
RECON = {"id": "T001", "g": "SbSGR", "pt": "kd", "ed": "up", "ng": ["SGR"], "m": {"SGR": 0.1}}


@pytest.mark.parametrize("model, base", [(RawPerturbation, RAW), (ReconciledPerturbation, RECON)])
def test_inverse_measure_keys_and_default(model, base):
    assert model.model_validate({**base, "inv": True}).inverse_measure is True
    assert model.model_validate({**base, "inverse_measure": True}).inverse_measure is True
    assert model.model_validate(base).inverse_measure is False


@pytest.mark.parametrize("model, base", [(RawPerturbation, RAW), (ReconciledPerturbation, RECON)])
@pytest.mark.parametrize("raw, expected", [("", False), (None, False), ("true", True),
                                           ("True", True), (False, False)])
def test_inverse_measure_blank_is_false(model, base, raw, expected):
    # A legacy TOON row decodes a missing cell as "" when another row set the column.
    assert model.model_validate({**base, "inv": raw}).inverse_measure is expected


@pytest.mark.parametrize("kind, fname, base, long_model", [
    ("perturbation_dataset", "perturbation_dataset.json", RAW, PerturbationDatasetFile),
    ("reconciled", "reconciled_perturbation_dataset.json", RECON, ReconciledPerturbationFile),
])
def test_inv_omitted_when_false_and_expanded_on_load(tmp_path, kind, fname, base, long_model):
    p = tmp_path / fname
    light_io.dump_slim(str(p), {"metadata": {}, "perturbations": [
        {**base, "inv": True}, {**base, "id": "T002"}]}, kind)
    t1, t2 = json.loads(p.read_text())["perturbations"]
    assert t1["inv"] is True and "inv" not in t2
    long_model.model_validate(json.loads(p.read_text()))
    loaded = light_io.load(str(p))["perturbations"]
    assert loaded[0]["inverse_measure"] is True and "inverse_measure" not in loaded[1]


# ---------------------------------------------------------------------------
# phenotype_node / phenotype_up in the metadata of both Step 1 files
# ---------------------------------------------------------------------------
ORIENTATION = {"phenotype_node": "Stay_Green",
               "phenotype_up": "up = more green leaf area retained late in development"}


@pytest.mark.parametrize("meta_model", [PerturbationDatasetMetadata, CuratedEdgesMetadata])
def test_phenotype_orientation_fields_declared(meta_model):
    fields = meta_model.model_fields
    assert fields["phenotype_node"].default == "" and fields["phenotype_up"].default == ""
    assert fields["phenotype_node"].description and fields["phenotype_up"].description


@pytest.mark.parametrize("kind, fname, body", [
    ("perturbation_dataset", "perturbation_dataset.json", {"perturbations": [RAW]}),
    ("curated_edges", "curated_edges.json",
     {"nodes": {"SGR": "G", "Stay_Green": "P"},
      "edges": [{"eid": "E001", "s": "SGR", "t": "Stay_Green", "x": -1}]}),
])
def test_phenotype_orientation_round_trips(tmp_path, kind, fname, body):
    p = tmp_path / fname
    light_io.dump_slim(str(p), {"metadata": dict(ORIENTATION), **body}, kind)
    meta = light_io.read_raw(str(p))["metadata"]
    assert meta["phenotype_node"] == "Stay_Green"
    assert meta["phenotype_up"].startswith("up = more green leaf area")
    assert light_io.load(str(p))["metadata"]["phenotype_node"] == "Stay_Green"


# ---------------------------------------------------------------------------
# FixApplied.test_id and the action / category descriptions
# ---------------------------------------------------------------------------
FIX = {"iteration": 1, "action": "test_relabel", "description": "relabel T010",
       "reason": "paper reports reduced branching"}


def test_fix_applied_test_id():
    assert FixApplied.model_validate({**FIX, "test_id": "T010"}).test_id == "T010"
    assert FixApplied.model_validate(FIX).test_id == ""


def test_fix_applied_action_lists_relabel_and_exclusion():
    desc = FixApplied.model_fields["action"].description
    for action in ("edge_removal", "edge_addition", "perturbation_encoding", "sign_change",
                   "test_relabel", "test_exclusion"):
        assert action in desc


def test_failure_category_lists_composite_collapse():
    desc = FailureEntry.model_fields["category"].description
    for category in ("framework_limitation", "composite_collapse", "epistasis_complexity",
                     "combined_perturbation", "edge_case"):
        assert category in desc


# ---------------------------------------------------------------------------
# light_io key maps and LEXICON
# ---------------------------------------------------------------------------
def test_light_io_key_maps():
    assert light_io._NODE["mb"] == "members"
    assert light_io._PERT["inv"] == "inverse_measure"
    assert light_io._RECON["inv"] == "inverse_measure"


def test_lexicon_lists_mb_and_inv():
    assert {"mb", "inv"} <= lint.lexicon_keys()
    assert not lint.shape_key_problems("X.md", "nodes:[{id,ty,fn,src,mb}] perturbations:[{id,g,inv}]")
