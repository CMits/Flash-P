"""Regression tests for the final-branch-review fix wave (2026-09-28):

  I1 — Studio summary card must classify direction through the shared JS
       classifier (SIM.classifyDirection), not a hard-coded 0.05 literal.
  I4 — RWR results must report real skipped_tests / unknown_modifier_nodes,
       like the algebraic and ODE validators.
  M1 — check_network_structure.py --fix must not crash with a traceback on a
       malformed (doi:-prefixed / URL-form) DOI; it normalises first, and
       reports cleanly if that still isn't enough.
  M4 — DEFAULT_NETWORKS_DIR is script-relative (ruling R8); the comments must
       say so, not "relative to the cwd".

See .superpowers/sdd/2026-09-28-trim3-plan1-baseline-and-code-fixes/
final-fix-findings.md for the full write-up of each finding.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest


# --------------------------------------------------------------------------- I1
def test_studio_direction_no_hardcoded_reference_threshold_literals(shared_dir):
    """Only the shared classifier may spell out the direction cutoff. A bare
    ``> 1.05`` / ``< 0.95`` comparison (the old Studio summary-card logic) must
    not reappear anywhere under visual/*.js or studio_template.html. Unrelated
    numeric literals (colour-space constants, animation checkpoints) are not
    matched because the pattern requires a comparison operator immediately
    before the number."""
    pattern = re.compile(r"[<>]=?\s*1\.05\b|[<>]=?\s*0\.95\b")
    paths = sorted((shared_dir / "visual").glob("*.js")) + \
        [shared_dir / "visual" / "studio_template.html"]
    hits = []
    for p in paths:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if pattern.search(line):
                hits.append(f"{p.name}:{i}: {line.strip()}")
    assert hits == [], hits


def test_studio_summary_card_uses_shared_classifier(shared_dir):
    html = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    assert "SIM.classifyDirection(ratio)" in html


# --------------------------------------------------------------------------- I4
def test_rwr_reports_skipped_tests_and_unknown_modifier_nodes(net_copy):
    """A perturbation whose only gene is absent from the network must show up in
    metrics.skipped_tests; one that mixes a real network gene with an absent one
    must be scored anyway (existing behaviour) but list the absent one under
    metrics.unknown_modifier_nodes, mirroring flashp_validator / ode_validator."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    recon_path = net / "data" / "reconciled_perturbation_dataset.json"
    data = json.loads(recon_path.read_text(encoding="utf-8"))
    data["perturbations"].append({
        "id": "T900", "g": "RMS1", "pt": "ko", "ed": "up",
        "ng": ["RMS1"], "m": {"RMS1": 0.0, "Totally_Unknown_Gene_XYZ": 0.0},
        "exo": {}, "cb": "WT", "rt": "em", "d": "10.1104/pp.109.135475",
    })
    data["perturbations"].append({
        "id": "T901", "g": "Not_A_Real_Node_ZZZ", "pt": "ko", "ed": "up",
        "ng": ["Not_A_Real_Node_ZZZ"], "m": {"Not_A_Real_Node_ZZZ": 0.0},
        "exo": {}, "cb": "WT", "rt": "em", "d": "10.1104/pp.109.135475",
    })
    recon_path.write_text(json.dumps(data), encoding="utf-8")

    import rwr_validator
    report = rwr_validator.validate_network(str(net))
    metrics = report["metrics"]

    assert "T901" in metrics["skipped_tests"]
    assert "T900" in metrics["unknown_modifier_nodes"]
    assert "Totally_Unknown_Gene_XYZ" in metrics["unknown_modifier_nodes"]["T900"]


# --------------------------------------------------------------------------- M1
def test_fix_normalises_doi_prefixed_form_and_does_not_crash(net_copy, shared_dir):
    """A kept edge with a doi:-prefixed DOI (never touched by this --fix run,
    since --fix only auto-repairs connectivity/is_source) must not make
    dump_slim's schema validation raise a raw traceback out of --fix. Either the
    fix applies cleanly (the value is normalised first) or a clear message is
    printed and the process exits non-zero."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    p = net / "network" / "network.json"
    raw = json.loads(p.read_text(encoding="utf-8"))
    raw["nodes"].append({"id": "Orphan_Gene", "ty": "G", "fn": "", "src": True})  # floating -> auto-fixable
    for e in raw["edges"]:
        if e.get("d"):
            e["d"] = "doi:" + e["d"]
            break
    else:
        pytest.fail("fixture has no edge DOI to mangle")
    p.write_text(json.dumps(raw, indent=2), encoding="utf-8")

    # --baseline: the fixture has refinement/, and --fix edits network/network.json only.
    r = subprocess.run([sys.executable, str(shared_dir / "check_network_structure.py"),
                        str(net), "--fix", "--baseline"], capture_output=True, text=True,
                       cwd=str(net))
    assert "Traceback" not in r.stderr, r.stderr
    assert r.returncode in (0, 1), f"unexpected crash exit {r.returncode}:\n{r.stderr}"

    out = json.loads(p.read_text(encoding="utf-8"))
    # Whichever edge carried the mangled DOI, dump_slim's schema never writes a
    # doi:-prefixed value back to disk.
    assert all(not str(e.get("d", "")).startswith("doi:") for e in out["edges"])


# --------------------------------------------------------------------------- M4
def test_default_networks_dir_comment_is_not_stale(shared_dir):
    stale = "default ./networks relative to the cwd"
    for name in ("ode_validator.py", "rwr_validator.py"):
        text = (shared_dir / name).read_text(encoding="utf-8")
        assert stale not in text, name
        assert "script-relative <pipeline root>/networks" in text, name
        assert "ruling R8" in text, name
