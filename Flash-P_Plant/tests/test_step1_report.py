"""data/step1_report.json — Step 1's own account of its test discovery.

The report preserves which tests came from the knowledge draft and which were added during
*Test discovery*, together with the draft coverage checklist when recorded.
"""
import json
import subprocess
import sys

import pytest
from pydantic import ValidationError

from schemas import Step1ReportFile

GOOD = {
    "metadata": {"flash_p_version": "x", "phenotype": "Stay Green", "species": "Sorghum bicolor"},
    "draft": {"edges": 40, "tests": 22},
    "discovery_queries": [
        {"query": "sorghum mutant stay green", "family": "genetic", "tests": ["T023", "T024"]},
        {"query": "drought stay green sorghum", "family": "treatment", "tests": []},
        {"query": "NAP double mutant senescence", "family": "combination", "tests": ["T025"]},
    ],
    "new_genes": [{"name": "NAP", "tests": ["T025"], "linking_edges": ["E041"]},
                  {"name": "UF", "tests": ["T024"], "linking_edges": []}],
}


def test_a_full_report_validates():
    rep = Step1ReportFile.model_validate(GOOD)
    assert rep.draft.tests == 22
    assert [q.family for q in rep.discovery_queries] == ["genetic", "treatment", "combination"]
    assert rep.new_genes[1].linking_edges == []


def test_empty_lists_are_allowed():
    rep = Step1ReportFile.model_validate({**GOOD, "discovery_queries": [], "new_genes": []})
    assert rep.discovery_queries == [] and rep.new_genes == []


@pytest.mark.parametrize("bad", [
    {**GOOD, "discovery_queries": [{"query": "q", "family": "hormone", "tests": []}]},
    {**GOOD, "discovery_queries": [{"query": "q", "family": "genetic", "tests": ["23"]}]},
    {**GOOD, "new_genes": [{"name": "NAP", "tests": [], "linking_edges": ["41"]}]},
    {k: v for k, v in GOOD.items() if k != "draft"},
])
def test_bad_reports_are_rejected(bad):
    with pytest.raises(ValidationError):
        Step1ReportFile.model_validate(bad)


def test_validate_schema_checks_the_report(tmp_path, shared_dir):
    f = tmp_path / "step1_report.json"
    f.write_text(json.dumps({**GOOD, "draft": {"edges": "many", "tests": 1}}), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(shared_dir / "validate_schema.py"), str(f)],
                          capture_output=True, text=True)
    assert proc.returncode != 0 and "draft" in proc.stdout + proc.stderr
    f.write_text(json.dumps(GOOD), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(shared_dir / "validate_schema.py"), str(f)],
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_draft_coverage_supports_progress_and_legacy_reports():
    assert Step1ReportFile.model_validate(GOOD).draft.coverage == []
    coverage = [
        {"topic": "Chlorophyll turnover", "modality": "metabolic", "status": "active"},
        {"topic": "Senescence signalling", "modality": "hormonal", "status": "unresolved",
         "note": "Species-specific mechanism still needs evidence."},
    ]
    report = {**GOOD, "draft": {"edges": 0, "tests": 0, "coverage": coverage}}
    draft = Step1ReportFile.model_validate(report).draft
    assert [item.status for item in draft.coverage] == ["active", "unresolved"]
    assert draft.coverage[1].note == coverage[1]["note"]
    with pytest.raises(ValidationError):
        Step1ReportFile.model_validate({**report, "draft": {
            **report["draft"], "coverage": [{**coverage[0], "status": "unknown"}]}})


def test_mechanism_coverage_requires_evidence_and_reports_partial_topics(tmp_path):
    from validate_draft_coverage import validate_coverage

    data = tmp_path / 'data'
    data.mkdir()
    metadata = GOOD['metadata']
    edge = {"eid": "E001", "s": "NAP", "t": "Senescence", "x": 1,
            "d": "10.1234/example", "qt": "Test fixture for a sourced edge."}
    test = {"id": "T001", "g": "NAP", "pt": "ko", "ed": "up", "sp": metadata['species'],
            "d": "10.1234/example", "qt": "Test fixture for a sourced experiment."}
    (data / 'curated_edges.json').write_text(json.dumps({"metadata": metadata, "edges": [edge]}))
    (data / 'perturbation_dataset.json').write_text(json.dumps({"metadata": metadata, "perturbations": [test]}))
    topic = {"topic": "Senescence signalling", "modality": "transcriptional", "status": "partial",
             "targets": [{"relationship": {"source": "NAP", "target": "Senescence", "sign": 1}, "status": "supported", "records": ["E001"]},
                         {"experiment": {"gene": "NAP", "perturbation_type": "ko"}, "status": "supported", "records": ["T001"]},
                         {"relationship": {"source": "ABA", "target": "NAP"}, "status": "unresolved", "note": "Direct evidence missing."}]}
    report = {"metadata": metadata, "draft": {"edges": 1, "tests": 1, "coverage": [topic]}}
    report_file = data / 'step1_report.json'
    report_file.write_text(json.dumps(report))
    errors, counts = validate_coverage(tmp_path)
    assert not errors
    assert counts == {"supported": 2, "unresolved": 1, "planned": 0}

    topic['status'] = 'covered'
    with pytest.raises(ValidationError, match='topic status must be partial'):
        Step1ReportFile.model_validate(report)
    topic['status'] = 'partial'
    topic['targets'][0]['records'] = ['E999']
    report_file.write_text(json.dumps(report))
    assert any('E999' in error for error in validate_coverage(tmp_path)[0])
    topic['targets'][0]['records'] = ['E001']
    report_file.write_text(json.dumps(report))
    topic['targets'][0]['relationship']['source'] = 'OtherTF'
    report_file.write_text(json.dumps(report))
    assert any('does not match' in error for error in validate_coverage(tmp_path)[0])
    topic['targets'][0]['relationship']['source'] = 'NAP'
    report_file.write_text(json.dumps(report))
    edge['gap'] = True
    (data / 'curated_edges.json').write_text(json.dumps({"metadata": metadata, "edges": [edge]}))
    assert any('E001' in error for error in validate_coverage(tmp_path)[0])
