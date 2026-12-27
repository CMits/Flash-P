"""Pipeline instructions run the evidence reader (spec 2026-10-09 §9)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _t(p):
    return (ROOT / p).read_text(encoding="utf-8")


def test_orchestrator_runs_prepare_reader_compare_and_no_name_check():
    o = _t("Agent/ORCHESTRATOR.md")
    for s in ("evidence_prepare.py <NET>", "flashp-evidence-reader",
              "evidence_compare.py <NET> --apply", "--finalise", "at most 15"):
        assert s in o
    assert "declared_names.py" not in o and "Step 1.7" not in o
    assert "verify_evidence.py" not in o


def test_refinement_reads_its_new_edges_itself():
    r = _t("Agent/REFINEMENT_AGENT.md")
    assert "evidence_prepare.py <NET> --only-new" in r
    assert "Agent/EVIDENCE_READER_AGENT.md" in r and "evidence_compare.py <NET>" in r
    assert "verify_evidence.py" not in r


def test_no_names_job_left():
    assert "names" not in _t(".claude/agents/flashp-step1-worker.md").split("---")[1]
    assert "Name check" not in _t(".claude/agents/flashp-step1-worker.md")
    assert "## Name check" not in _t("Agent/LITERATURE_REVIEW_AGENT.md")


def test_claude_md_states_the_new_statuses():
    c = _t("CLAUDE.md")
    for s in ("supported", "partial", "contradicted", "unsupported", "evidence_compare.py",
              "flashp-evidence-reader"):
        assert s in c
    assert "declared_names.py" not in c and "Step 1.7" not in c


def test_step_1_6_failure_paths_are_spelled_out():
    o = _t("Agent/ORCHESTRATOR.md")
    assert "evidence_compare.py <NET> --apply --finalise" in o          # never without --apply
    assert "evidence_prepare.py <NET> 2>&1 | tail -n 3" in o            # its exit code line too
    assert "prepare exits non-zero" in o


def test_refinement_prepares_after_all_its_edges_and_stops_retrying():
    r = _t("Agent/REFINEMENT_AGENT.md")
    assert "after appending every edge of the iteration" in r
    assert "evidence_compare.py <NET> --finalise" in r
    assert "Every record" in r and "Test records" in r and "Edge records" in r
    assert "re-run evidence_prepare" in r
