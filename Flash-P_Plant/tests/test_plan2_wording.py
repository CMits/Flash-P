"""Plan 2 Task 2 — wording left over in code after Plan 1 (ruling R15 and the Plan 1
follow-ups) and the parked exit-code defect."""
import re
import subprocess
import sys

import pytest

import verify_evidence as ve

NET = "Bud_Outgrowth_In_Pea"


def test_apply_failure_with_an_empty_message_still_exits_2(net_copy, tmp_path, monkeypatch):
    """An exception whose message is empty used to read as "no apply error" (exit 1)."""
    net = net_copy(NET)

    def _boom(*a, **kw):
        raise ValueError()                     # str(exc) == ""
    monkeypatch.setattr(ve.light_io, "dump_slim", _boom)
    rc = ve.main([str(net), "--apply", "--offline", "--quiet", "--workers", "1",
                  "--cache", str(tmp_path / "papers.db")])
    assert rc == 2


@pytest.mark.parametrize("script", ["flashp_validator.py", "ode_validator.py",
                                    "rwr_validator.py"])
def test_validator_console_says_fit(shared_dir, net_copy, script):
    net = net_copy(NET)
    p = subprocess.run([sys.executable, str(shared_dir / script), str(net)],
                       capture_output=True, text=True, cwd=str(net.parent), timeout=900)
    assert p.returncode == 0, p.stderr[-2000:]
    assert "Fit, phenotype changed:" in p.stdout and "Fit, phenotype unchanged:" in p.stdout
    assert re.search(r"(?i)\baccuracy\b", p.stdout) is None, \
        [l for l in p.stdout.splitlines() if re.search(r"(?i)\baccuracy\b", l)]


def test_validator_sources_have_no_accuracy_console_text(shared_dir):
    """Covers the sensitivity and --all tables, which the run above does not print."""
    for script in ("flashp_validator.py", "ode_validator.py", "rwr_validator.py"):
        src = (shared_dir / script).read_text(encoding="utf-8")
        printed = [l for l in src.splitlines() if "print(" in l]
        bad = [l.strip() for l in printed if re.search(r"(?<![_'\[])\b[Aa]ccuracy\b(?![_'\]])", l)]
        assert not bad, f"{script}: {bad}"


def test_studio_template_wording(shared_dir):
    html = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    assert "Highest fit" in html and "Highest accuracy" not in html
    assert "<b>Not verified.</b>" not in html and "<b>Ungrounded.</b>" in html
    assert "so it was replaced with the one below" not in html
    assert "The cited DOI stays on the record" in html


def test_code_docstrings_match_the_instructions(shared_dir):
    """Docstrings the rewritten instructions would otherwise contradict."""
    src = {n: (shared_dir / n).read_text(encoding="utf-8")
           for n in ("flashp_validator.py", "verify_evidence.py", "rigor_score.py",
                     "check_network_structure.py")}
    assert "- max_iterations = 100" in src["flashp_validator.py"]      # SimulationConfig default
    assert "CLAUDE.md Rule 12" not in src["verify_evidence.py"]        # rules were renumbered
    assert "NETWORK_QUALITY_METRIC" not in src["rigor_score.py"]       # file never existed here
    assert "FLASH-P v1.0" not in src["rigor_score.py"] + src["check_network_structure.py"]


def test_resolve_docstring_uses_the_new_status_name(shared_dir):
    src = (shared_dir / "provenance" / "resolve.py").read_text(encoding="utf-8")
    assert "the record is quarantined" not in src
    assert "the record is marked ungrounded" in src
