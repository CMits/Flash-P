"""Regression checks for the native append-only Literature Judge."""
import json

import pytest

import literature_judge_append as judge
from step1_snapshot import snapshot


def save(path, value):
    path.write_text(json.dumps(value))


@pytest.fixture
def judge_data(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    metadata = {"flash_p_version": "fixture", "build_variant": "debiasing",
                "phenotype": "Tiller Number", "species": "Oryza sativa", "created": "2026-10-02",
                "phenotype_node": "Tiller_Number", "phenotype_up": "up = more tillers"}
    save(data / "curated_edges.json", {
        "metadata": metadata, "nodes": {"MOC1": "GENE", "Tiller_Number": "PHENOTYPE"},
        "edges": [{"eid": "E001", "s": "MOC1", "t": "Tiller_Number", "x": 1,
                   "d": "10.1038/a", "qt": "Fixture mechanism."}],
    })
    save(data / "perturbation_dataset.json", {
        "metadata": metadata, "perturbations": [
            {"id": "T001", "g": "MOC1", "pt": "ko", "ed": "dn", "sp": "Oryza sativa",
             "d": "10.1038/a", "qt": "The homozygous mutant had fewer tillers."}
        ],
    })
    snapshot(tmp_path)
    save(data / "literature_judge_checklist.json", {"expectations": [{"id": "C01"}]})
    save(data / "literature_judge_audit.json", {"gaps": [
        {"id": "G01", "expectation": "C01", "description": "Distinct measured contrast",
         "outcome": "closed", "reason": "A separate experimental context.", "refs": ["J001"]},
    ]})
    (data / "literature_judge_parts").mkdir()
    return data


def test_preserves_snapshot_and_distinct_source_contrast(judge_data):
    data = judge_data
    original = judge.load(data / "perturbation_dataset.json")
    contrast = dict(original["perturbations"][0], ref="J001",
                    qt="Under low nitrogen, the mutant had fewer tillers.")
    contrast.pop("id")
    save(data / "literature_judge_parts" / "part_01.json", {"tests": [contrast]})
    result = judge.assemble(data)
    assert result["perturbation_dataset.json"]["perturbations"][0] == original["perturbations"][0]
    assert result["perturbation_dataset.json"]["perturbations"][1]["id"] == "T002"
    assert result["literature_judge_summary.json"]["tests"] == 1
    assert judge.load(data / "perturbation_dataset.json") == original


def test_rejects_exact_repeat_and_unreviewed_expectation(judge_data):
    data = judge_data
    contrast = dict(judge.load(data / "perturbation_dataset.json")["perturbations"][0], ref="J001")
    contrast.pop("id")
    save(data / "literature_judge_parts" / "part_01.json", {"tests": [contrast]})
    with pytest.raises(ValueError, match="Repeated experimental record"):
        judge.assemble(data)
    save(data / "literature_judge_checklist.json", {"expectations": [{"id": "C01"}, {"id": "C02"}]})
    with pytest.raises(ValueError, match="Every checklist expectation"):
        judge.assemble(data)
