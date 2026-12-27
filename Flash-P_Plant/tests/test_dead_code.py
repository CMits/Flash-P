"""Task 11: dead code gone, one DOI extractor, one DOI regex, no unused imports,
and the scripted chain still runs end to end on a fixture copy."""

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

import light_io

# Not carried over / not ours to lint: gene-ID mapping, and the propagation engine,
# which spec §1 keeps untouched (its unused imports stay as they are).
SKIP_PARTS = {"idmap", "__pycache__"}
SKIP_FILES = {"equation_executor.py"}


def _modules(shared_dir: Path):
    for p in sorted(shared_dir.rglob("*.py")):
        if SKIP_PARTS & set(p.parts) or p.name in SKIP_FILES or p.name.startswith("test_"):
            continue
        yield p


def _grep(shared_dir: Path, pattern: str):
    rx = re.compile(pattern)
    hits = []
    for p in _modules(shared_dir):
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if rx.search(line):
                hits.append(f"{p.relative_to(shared_dir).as_posix()}:{i}: {line.strip()}")
    return hits


@pytest.mark.parametrize("pattern", [
    r"\bsafe_get\b",
    r"\bfetch_paper\b",
    r"\bbuild_rigor_report\b",
    r"\bfind_network_json_path\b",
    r"\benvironment_inhibitors\b",
    r"\bextract_doi\b",
    r"\bDOI_SHAPE\b",
    r"\b_DOI_RE\b",
    r"^class (PerturbationType|EdgeEffect|Confidence|Verification|EvidenceEntry)\b",
    r'\(0\.00, "poor"\)',
])
def test_removed_names_are_gone(shared_dir, pattern):
    assert _grep(shared_dir, pattern) == []


def test_single_doi_shape_regex(shared_dir):
    literal = r"10\.\d{4,9}/\S+$"
    hits = [f"{p.relative_to(shared_dir).as_posix()}" for p in _modules(shared_dir)
            for line in p.read_text(encoding="utf-8").splitlines() if literal in line]
    assert hits == ["schemas/common.py"], hits
    import check_network_structure
    import schemas.common
    assert check_network_structure.DOI_RE is schemas.common.DOI_RE


def test_doi_extraction_goes_through_light_io(shared_dir):
    nested = re.compile(r"""\[\s*['"]source['"]\s*\]\s*\.get\(\s*['"]doi|"""
                        r"""\bsource\.get\(\s*['"]doi|\bfirst\.get\(\s*['"]doi""")
    for name in ("check_network_structure.py", "network_to_cytoscape.py", "export_supplementary.py"):
        text = (shared_dir / name).read_text(encoding="utf-8")
        assert not nested.search(text), f"{name} still walks evidence blocks for a DOI"
        assert "light_io.get_doi(" in text, name
    # every shape the removed copies handled
    assert light_io.get_doi({"doi": "10.1/a"}) == "10.1/a"
    assert light_io.get_doi({"d": "10.1/b"}) == "10.1/b"
    assert light_io.get_doi({"evidence": [{"doi": "10.1/c"}]}) == "10.1/c"
    assert light_io.get_doi({"evidence": [{"source": {"doi": "10.1/d"}}]}) == "10.1/d"
    assert light_io.get_doi({"evidence": {"source": {"doi": "10.1/e"}}}) == "10.1/e"
    assert light_io.get_doi({"evidence": []}) == ""


def _unused_imports(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported.setdefault(a.asname or a.name.split(".")[0], node.lineno)
        elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
            for a in node.names:
                if a.name != "*":
                    imported.setdefault(a.asname or a.name, node.lineno)
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    # names re-exported through __all__, and names used only in string annotations
    used |= {n.value for n in ast.walk(tree)
             if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier()}
    return sorted(f"{name} (line {ln})" for name, ln in imported.items() if name not in used)


def test_no_unused_imports(shared_dir):
    report = {p.relative_to(shared_dir).as_posix(): _unused_imports(p) for p in _modules(shared_dir)}
    assert {k: v for k, v in report.items() if v} == {}


def test_scripted_chain_smoke(net_copy, shared_dir):
    """structure -> schema -> validators -> export -> Cytoscape -> Studio -> provenance."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    py = sys.executable

    def run(*args, ok=(0,)):
        r = subprocess.run([py, *map(str, args)], capture_output=True, text=True,
                           cwd=str(net), timeout=600)
        assert "Traceback" not in r.stderr, f"{args[0]}:\n{r.stderr[-3000:]}"
        assert r.returncode in ok, f"{args[0]} exited {r.returncode}:\n{r.stdout[-2000:]}"
        return r

    run(shared_dir / "check_network_structure.py", net, ok=(0, 1))   # 1 = check 6 blocks
    run(shared_dir / "validate_schema.py", "--network", net, ok=(0, 1))
    run(shared_dir / "flashp_validator.py", net, "--csv")
    run(shared_dir / "ode_validator.py", net, "--csv")
    run(shared_dir / "rwr_validator.py", net, "--csv")
    run(shared_dir / "export_supplementary.py", net)
    run(shared_dir / "network_to_cytoscape.py", net)
    run(shared_dir / "network_to_studio.py", net.parent, "--no-open")
    run(shared_dir / "record_provenance.py", net, "--step", "6", "--model", "smoke-test")

    sup = net / "supplementary"
    for name in ("Table_S1_edges.csv", "Table_S3_reconciled_perturbations.csv",
                 "Table_S8_method_comparison.csv", "Fig_Data/network_summary.csv"):
        assert (sup / name).stat().st_size > 0, name
    assert (net.parent / "Flash-P_Studio.html").exists()
