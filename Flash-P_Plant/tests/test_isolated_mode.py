"""`python3 -I` (2026-10-22 Haiku runs): agents follow the harness rule to run Python with -I, which
leaves the script's folder and the user's site-packages off sys.path, so the shared scripts failed
on their sibling imports and on pydantic. Each entry-point script that imports a project module or
a third-party package reruns itself as plain python3 when it is started with -I."""
import ast
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parent.parent / "Agent" / "shared"
STD = set(sys.stdlib_module_names)


def _imports_beyond_stdlib(node):
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] not in STD for a in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and (node.module or "").split(".")[0] not in STD
    return False


def _entry_points_needing_the_guard():
    """Scripts with a __main__ block that import a project module or a third-party package,
    at the top or inside a function (light_io loads schemas, and so pydantic, lazily)."""
    for p in sorted(SHARED.glob("*.py")):
        if p.name.startswith("test_"):
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        is_script = any(isinstance(n, ast.If) and "__name__" in ast.unparse(n.test) for n in tree.body)
        if is_script and any(_imports_beyond_stdlib(n) for n in ast.walk(tree)):
            yield p


SCRIPTS = list(_entry_points_needing_the_guard())


def test_there_are_entry_points_to_check():
    assert len(SCRIPTS) > 20, [p.name for p in SCRIPTS]


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_the_script_carries_the_guard_before_its_project_imports(script):
    text = script.read_text(encoding="utf-8")
    assert 'if __name__ == "__main__" and sys.flags.isolated:' in text
    guard_at = text.index("sys.flags.isolated")
    tree = ast.parse(text)
    first_project_import = min((n.lineno for n in tree.body if _imports_beyond_stdlib(n)), default=None)
    if first_project_import is not None:
        assert text[:guard_at].count("\n") + 1 < first_project_import


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_the_script_loads_under_isolated_mode(script, tmp_path):
    r = subprocess.run([sys.executable, "-I", str(script), "--help"], cwd=tmp_path,
                       capture_output=True, text=True, timeout=60)
    assert "ModuleNotFoundError" not in r.stderr and "ImportError" not in r.stderr, r.stderr[-800:]


def test_isolated_mode_passes_output_and_exit_status_through(tmp_path):
    script = SHARED / "run_folder.py"
    args = [str(script), "Grain_Size", "Oryza sativa", "--mode", "trim", "--dry-run"]
    plain = subprocess.run([sys.executable, *args], cwd=tmp_path, capture_output=True, text=True)
    isolated = subprocess.run([sys.executable, "-I", *args], cwd=tmp_path, capture_output=True, text=True)
    assert plain.returncode == isolated.returncode == 0, isolated.stderr
    assert plain.stdout.splitlines()[-1][:len("Run folder: networks/Grain_Size_Osa__trim_")] == \
        isolated.stdout.splitlines()[-1][:len("Run folder: networks/Grain_Size_Osa__trim_")]
    bad = subprocess.run([sys.executable, "-I", str(script), "Grain_Size", "Oryza sativa", "--mode", "fast"],
                         cwd=tmp_path, capture_output=True, text=True)
    assert bad.returncode == 2
