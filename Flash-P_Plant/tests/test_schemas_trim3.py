"""Task 3 regression tests: schema changes (spec §2.2, §2.1 status names, D4)."""

import json

import pytest
from pydantic import ValidationError

import light_io
from schemas import (
    CuratedEdge,
    CuratedEdgesFile,
    EdgeEvidence,
    EvidenceFile,
    FixApplied,
    FlashPMetadata,
    NetworkEdge,
    ReconciledPerturbation,
    ReconciledPerturbationFile,
)
from schemas.evidence import StatusCounts
from schemas.literature import CuratedEdgesMetadata


def _edge(model, x):
    kw = {"s": "A", "t": "B", "x": x}
    if model is CuratedEdge:
        kw["eid"] = "E001"
    return model.model_validate(kw)


# ---------------------------------------------------------------------------
# sign: Literal[1, -1]
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("model", [CuratedEdge, NetworkEdge])
@pytest.mark.parametrize("raw, expected", [
    (1, 1), (-1, -1), ("1", 1), ("-1", -1), ("+1", 1), (" -1 ", -1), (1.0, 1), (-1.0, -1),
])
def test_sign_accepts_and_coerces(model, raw, expected):
    sign = _edge(model, raw).sign
    assert sign == expected and type(sign) is int


@pytest.mark.parametrize("model", [CuratedEdge, NetworkEdge])
@pytest.mark.parametrize("raw", [0, 7, -2, True, False, "0", "2", "positive", None, 0.5])
def test_sign_rejects(model, raw):
    with pytest.raises(ValidationError):
        _edge(model, raw)


# ---------------------------------------------------------------------------
# CuratedEdge.gap
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw, expected", [
    (None, False), ("", False), (False, False), (True, True), ("true", True), ("True", True),
])
def test_curated_edge_gap(raw, expected):
    kw = {"eid": "E001", "s": "A", "t": "B", "x": 1}
    if raw is not None:
        kw["gap"] = raw
    assert CuratedEdge.model_validate(kw).gap is expected


def test_gap_omitted_when_false_and_kept_when_true(tmp_path):
    data = {"metadata": {}, "nodes": {"A": "G", "B": "P"}, "edges": [
        {"eid": "E001", "s": "A", "t": "B", "x": 1, "gap": True},
        {"eid": "E002", "s": "B", "t": "A", "x": -1}]}
    p = tmp_path / "curated_edges.json"
    assert light_io.dump_slim(str(p), data, "curated_edges") == "json"
    edges = json.loads(p.read_text())["edges"]
    assert edges[0]["gap"] is True and "gap" not in edges[1]
    from toon_helpers import write_toon          # legacy TOON file: the reader must cope
    write_toon(p, data, "curated_edges")
    loaded = light_io.load(str(p))["edges"]
    assert [e["gap"] for e in loaded] == [True, False]
    CuratedEdgesFile.model_validate(light_io.read_raw(str(p)))


# ---------------------------------------------------------------------------
# ReconciledPerturbation: species/sp, original_expected_direction/ed0, flags/fl,
# baseline_modifiers/bm
# ---------------------------------------------------------------------------
BASE_TEST = {"id": "T001", "g": "RMS1", "pt": "ko", "ed": "up", "ng": ["RMS1"],
             "m": {"RMS1": 0.0}}


def test_reconciled_new_fields_short_keys():
    p = ReconciledPerturbation.model_validate(
        {**BASE_TEST, "sp": "Pisum sativum", "ed0": "decreased",
         "fl": ["opposite_class_cue"], "bm": {"RMS1": 0.0}})
    assert p.species == "Pisum sativum"
    assert p.original_expected_direction == "dn"
    assert p.flags == ["opposite_class_cue"]
    assert p.baseline_modifiers == {"RMS1": 0.0}
    dumped = p.model_dump(by_alias=True)
    assert {"sp", "ed0", "fl", "bm"} <= set(dumped)


def test_reconciled_new_fields_long_names_and_defaults():
    p = ReconciledPerturbation.model_validate(
        {**BASE_TEST, "species": "Sorghum bicolor", "original_expected_direction": "Unchanged",
         "flags": "opposite_class_cue", "baseline_modifiers": None})
    assert p.species == "Sorghum bicolor"
    assert p.original_expected_direction == "nc"
    assert p.flags == ["opposite_class_cue"]
    assert p.baseline_modifiers == {}
    plain = ReconciledPerturbation.model_validate(BASE_TEST)
    assert (plain.species, plain.original_expected_direction, plain.flags,
            plain.baseline_modifiers) == ("", None, [], {})


def test_reconciled_baseline_modifiers_scalar_rejected():
    with pytest.raises(ValidationError, match="baseline_modifiers must be a dict"):
        ReconciledPerturbation.model_validate({**BASE_TEST, "bm": 0.0})


def test_reconciled_dump_slim_omits_empty_new_fields(tmp_path):
    data = {"metadata": {"phenotype_node": "Bud_Outgrowth"}, "perturbations": [
        {**BASE_TEST, "sp": "Pisum sativum", "ed0": "dn", "fl": ["opposite_class_cue"],
         "bm": {"RMS1": 0.0}},
        {**BASE_TEST, "id": "T002"}]}
    p = tmp_path / "reconciled_perturbation_dataset.json"
    light_io.dump_slim(str(p), data, "reconciled")
    t1, t2 = json.loads(p.read_text())["perturbations"]
    assert (t1["sp"], t1["ed0"], t1["fl"], t1["bm"]) == ("Pisum sativum", "dn",
                                                         ["opposite_class_cue"], {"RMS1": 0.0})
    assert not {"sp", "ed0", "fl", "bm"} & set(t2)
    ReconciledPerturbationFile.model_validate(json.loads(p.read_text()))


# ---------------------------------------------------------------------------
# FixApplied.doi / FixApplied.quote
# ---------------------------------------------------------------------------
FIX = {"iteration": 1, "action": "perturbation_encoding", "description": "relabel T010",
       "reason": "paper reports reduced branching"}


def test_fix_applied_doi_and_quote():
    f = FixApplied.model_validate({**FIX, "doi": "10.1105/tpc.106.048934",
                                   "quote": "rms1 plants showed increased branching."})
    assert f.doi == "10.1105/tpc.106.048934"
    assert f.quote == "rms1 plants showed increased branching."
    plain = FixApplied.model_validate(FIX)
    assert (plain.doi, plain.quote) == ("", "")


def test_fix_applied_malformed_doi_rejected():
    with pytest.raises(ValidationError, match="malformed DOI"):
        FixApplied.model_validate({**FIX, "doi": "https://doi.org/10.1105/x"})


# ---------------------------------------------------------------------------
# FlashPMetadata keeps unknown fields
# ---------------------------------------------------------------------------
def test_metadata_keeps_unknown_fields():
    m = FlashPMetadata.model_validate({"species": "Pisum sativum",
                                       "perturbation_dataset_sha256": "ab" * 32})
    assert m.model_dump()["perturbation_dataset_sha256"] == "ab" * 32
    sub = CuratedEdgesMetadata.model_validate({"total_edges": 3, "note": "kept"})
    assert sub.model_dump()["note"] == "kept"


def test_dump_slim_preserves_unknown_metadata(tmp_path):
    data = {"metadata": {"species": "Pisum sativum", "custom_key": 7},
            "nodes": {"A": "G", "B": "P"}, "edges": [{"eid": "E001", "s": "A", "t": "B", "x": 1}]}
    p = tmp_path / "curated_edges.json"
    light_io.dump_slim(str(p), data, "curated_edges")
    assert light_io.read_raw(str(p))["metadata"]["custom_key"] == 7


# ---------------------------------------------------------------------------
# Evidence statuses: new AND legacy names validate
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("status", ["co-mentioned", "substituted", "ungrounded",
                                    "verified", "repaired", "quarantine"])
def test_evidence_status_new_and_legacy(status):
    rec = EdgeEvidence.model_validate({"s": "A", "t": "B", "x": 1, "verification": status})
    assert rec.verification == status


def test_evidence_status_unknown_rejected_and_default_is_new_name():
    with pytest.raises(ValidationError):
        EdgeEvidence.model_validate({"s": "A", "t": "B", "x": 1, "verification": "grounded"})
    assert EdgeEvidence.model_validate({"s": "A", "t": "B", "x": 1}).verification == "ungrounded"


def test_status_counts_accept_new_and_legacy_keys():
    c = StatusCounts.model_validate({"co-mentioned": 5, "substituted": 2, "ungrounded": 1,
                                     "verified": 9})
    assert (c.co_mentioned, c.substituted, c.ungrounded, c.verified) == (5, 2, 1, 9)


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_fixture_evidence_validates_legacy_and_renamed(net_copy, name):
    root = net_copy(name)
    d = json.loads((root / "data" / "evidence.json").read_text(encoding="utf-8"))
    EvidenceFile.model_validate(d)  # legacy names as written by the original pipeline
    rename = {"verified": "co-mentioned", "repaired": "substituted", "quarantine": "ungrounded"}
    for rec in d["edges"] + d["perturbations"]:
        rec["verification"] = rename[rec["verification"]]
        rec["direction_ok"] = None
        rec["flags"] = ["opposite_class_cue"]
    d["metadata"]["perturbation_dataset_sha256"] = "0" * 64
    for block in ("edges", "perturbations"):
        d["summary"][block] = {rename[k]: v for k, v in d["summary"][block].items()}
    EvidenceFile.model_validate(d)
