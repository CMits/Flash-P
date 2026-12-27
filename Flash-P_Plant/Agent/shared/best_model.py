#!/usr/bin/env python3
"""
The best-model resolver: which network, equations, tests and validation results are
the model a run reports (addendum §1.1, P2).

After Step 4, ``network/``, ``validation/`` and ``data/`` are read-only. REFINEMENT works
in self-contained ``refinement/iteration_N/`` folders (see ``snapshot_iteration.py``):

    refinement/
      refinement_report.json          metadata.best_iteration points at the best model
      iteration_0/                    copy of the baseline
        network_snapshot.json
        equations_snapshot.json       algebraic equations (all three validators read them)
        reconciled_perturbation_dataset_snapshot.json
        algebraic_validation_results.json, ode_validation_results.json,
        rwr_validation_results.json
      iteration_N/ ...                same files, plus fixes_applied.json

``best_model(net_dir)`` returns the paths of the best iteration if refinement ran,
otherwise of the baseline. Export, the Studio, the visual exports and the structure check
all call it, so none of them copies anything into ``network/``.

Networks built by the original pipeline still resolve: an iteration's tests may be
``reconciled_perturbation_dataset_AFTER.json`` (or absent, when refinement left the tests
in ``data/`` -- ``ModelPaths.tests_from_baseline`` then says so), and the best network may
be ``refinement/refined_network.json``. Some original runs nested each iteration:
``iteration_N/network/{network,equations}_snapshot.json`` (or, when the original run kept
the full files instead of snapshots, ``iteration_N/network/network.json`` +
``algebraic_equations.json``, e.g. Fruit_Firmness), ``iteration_N/data/<tests snapshot>``,
results in ``iteration_N/`` or ``iteration_N/validation/``, and the baseline copy as
``iteration_0_baseline/``; those resolve as that iteration. A folder that cannot be read
(PermissionError) counts as absent.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import light_io

PathLike = Union[str, Path]

NETWORK_SNAPSHOT = "network_snapshot.json"
EQUATIONS_SNAPSHOT = "equations_snapshot.json"            # algebraic equations
TESTS_SNAPSHOT = "reconciled_perturbation_dataset_snapshot.json"
LEGACY_TESTS_SNAPSHOTS = ("reconciled_perturbation_dataset_AFTER.json",)   # pea fixture
BASELINE_CHECKSUMS = "baseline_checksums.json"            # written into iteration_0 by snapshot_iteration.py init
# method -> candidate result-file names, first existing wins. Step 4 writes
# script_validation_results.json; iterations hold algebraic_validation_results.json.
RESULT_FILES = {
    "Algebraic": ("script_validation_results.json", "algebraic_validation_results.json"),
    "ODE": ("ode_validation_results.json",),
    "RWR": ("rwr_validation_results.json",),
}
# What the validators' --iteration N writes into refinement/iteration_N/.
ITERATION_RESULT_NAMES = {"Algebraic": "algebraic_validation_results.json",
                          "ODE": "ode_validation_results.json",
                          "RWR": "rwr_validation_results.json"}
METHODS = ("Algebraic", "ODE", "RWR")
# The method a run reports and the BUILDER and REFINEMENT fit to; the other two are run
# and reported for comparison (CLAUDE.md -> Validation methods).
REPORTED_METHOD = "ODE"

# Read-only fallbacks for networks built by the original pipeline.
LEGACY_REFINED_NETWORK = "refined_network.json"
LEGACY_REFINED_EQUATIONS = "refined_equations.json"

# Nested iterations written by the original pipeline (read-only fallbacks).
NESTED_NETWORK_DIR = "network"
NESTED_TESTS_DIR = "data"
NESTED_RESULTS_DIR = "validation"
TESTS_FROM_BASELINE_NOTE = ("{label} has no tests snapshot; tests read from "
                            "data/reconciled_perturbation_dataset.json")

_ITERATION_RE = re.compile(r"^iteration_(\d+)(_baseline)?$")


@dataclass(frozen=True)
class ModelPaths:
    net_dir: Path                 # <NET>, absolute
    iteration: Optional[int]      # None = baseline (network/, data/, validation/)
    results_dir: Path             # validation/ or refinement/iteration_N/
    network: Path                 # network/network.json or iteration_N/network_snapshot.json
    equations: Path               # network/algebraic_equations.json or iteration_N/equations_snapshot.json
    tests: Path                   # data/reconciled_perturbation_dataset.json or the iteration's tests snapshot
    tests_from_baseline: bool = False   # a legacy iteration without its own tests: data/ tests

    @property
    def label(self) -> str:
        return "baseline" if self.iteration is None else f"iteration_{self.iteration}"


def _net(net_dir: PathLike) -> Path:
    return Path(net_dir).resolve()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _exists(path: Path) -> bool:
    """``Path.exists()`` that counts an unreadable folder (PermissionError) as absent."""
    try:
        return Path(path).exists()
    except OSError:
        return False


def iteration_dir(net_dir: PathLike, n: int) -> Path:
    """``refinement/iteration_N``; for an original-pipeline run without it,
    ``refinement/iteration_N_baseline`` when that exists."""
    ref = _net(net_dir) / "refinement"
    plain = ref / f"iteration_{n}"
    baseline_named = ref / f"iteration_{n}_baseline"
    if not _exists(plain) and _exists(baseline_named):
        return baseline_named
    return plain


def baseline_paths(net_dir: PathLike) -> ModelPaths:
    """The Step 2-4 model: network/, data/ and validation/."""
    net = _net(net_dir)
    return ModelPaths(
        net_dir=net, iteration=None, results_dir=net / "validation",
        network=net / "network" / "network.json",
        equations=net / "network" / "algebraic_equations.json",
        tests=net / "data" / "reconciled_perturbation_dataset.json",
    )


def iteration_paths(net_dir: PathLike, n: int) -> ModelPaths:
    """The model files of ``refinement/iteration_N/`` (whether or not they exist yet).

    Tests: the new snapshot name, else a legacy name that exists (flat, then nested in
    ``data/``), else the new name. Network and equations: the snapshots (flat, then nested
    in ``network/``); some original-pipeline runs (e.g. Fruit_Firmness) instead kept each
    iteration's full network files there, ``network/network.json`` +
    ``network/algebraic_equations.json`` (no ``*_snapshot.json``), tried next; except that
    for the best iteration of a legacy run without any of these they are
    ``refinement/refined_network.json`` and ``refined_equations.json``.
    """
    net = _net(net_dir)
    ref = net / "refinement"
    folder = iteration_dir(net, n)
    candidates = ([folder / TESTS_SNAPSHOT]
                  + [folder / name for name in LEGACY_TESTS_SNAPSHOTS]
                  + [folder / NESTED_TESTS_DIR / TESTS_SNAPSHOT])
    tests = next((p for p in candidates if _exists(p)), folder / TESTS_SNAPSHOT)
    network, equations = folder / NETWORK_SNAPSHOT, folder / EQUATIONS_SNAPSHOT
    nested = folder / NESTED_NETWORK_DIR
    if not _exists(network) and _exists(nested / NETWORK_SNAPSHOT):
        network, equations = nested / NETWORK_SNAPSHOT, nested / EQUATIONS_SNAPSHOT
    elif not _exists(network) and _exists(nested / "network.json"):
        network, equations = nested / "network.json", nested / "algebraic_equations.json"
    if (not _exists(network) and _exists(ref / LEGACY_REFINED_NETWORK)
            and n == best_iteration(net)):
        network, equations = ref / LEGACY_REFINED_NETWORK, ref / LEGACY_REFINED_EQUATIONS
    return ModelPaths(net_dir=net, iteration=n, results_dir=folder,
                      network=network, equations=equations, tests=tests)


def iteration_numbers(net_dir: PathLike) -> List[int]:
    """Sorted N of the ``refinement/iteration_N`` (or ``iteration_N_baseline``) folders."""
    ref = _net(net_dir) / "refinement"
    if not ref.is_dir():
        return []
    found = []
    for p in ref.iterdir():
        m = _ITERATION_RE.match(p.name)
        if m and p.is_dir():
            found.append(int(m.group(1)))
    return sorted(set(found))


def refinement_ran(net_dir: PathLike) -> bool:
    """True if any refinement iteration holds a network snapshot (flat or nested), or the
    nested full-file layout (``network/network.json``, e.g. Fruit_Firmness)."""
    return any(_exists(iteration_dir(net_dir, n) / NETWORK_SNAPSHOT)
               or _exists(iteration_dir(net_dir, n) / NESTED_NETWORK_DIR / NETWORK_SNAPSHOT)
               or _exists(iteration_dir(net_dir, n) / NESTED_NETWORK_DIR / "network.json")
               for n in iteration_numbers(net_dir))


def results_in(folder: Path) -> Dict[str, dict]:
    """{method: validation-results dict} for the result files present in ``folder`` (or,
    for a nested legacy iteration, its ``validation/``). A file counts only if it parses and
    has a ``metrics`` dict."""
    out: Dict[str, dict] = {}
    folder = Path(folder)
    for method, names in RESULT_FILES.items():
        for base in (folder, folder / NESTED_RESULTS_DIR):
            for name in names:
                d = _read_json(base / name) if _exists(base / name) else None
                if isinstance(d, dict) and isinstance(d.get("metrics"), dict):
                    out[method] = d
                    break
            if method in out:
                break
    return out


def fit_of(results: Optional[dict]) -> Optional[float]:
    """The reported fit (percent) as a float: ``metrics.changed_fit``, the fit on tests whose
    phenotype changed; ``metrics.overall_accuracy`` for a result file written before that
    field existed. None if absent or not a number."""
    m = (results or {}).get("metrics") or {}
    v = m.get("changed_fit", m.get("overall_accuracy"))
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def unchanged_fit_of(results: Optional[dict]) -> Optional[float]:
    """``metrics.unchanged_fit`` (percent): the fit on tests whose phenotype did not change."""
    v = ((results or {}).get("metrics") or {}).get("unchanged_fit")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def best_method(results: Dict[str, dict]) -> str:
    """Highest fit (``fit_of``); ties go to MCC, then to the order Algebraic, ODE, RWR.
    "" if no method has a fit."""
    best, best_score = "", None
    for m in METHODS:
        f = fit_of(results.get(m))
        if f is None:
            continue
        mcc = (results[m].get("metrics") or {}).get("mcc")
        score = (f, float(mcc) if isinstance(mcc, (int, float)) else float("-inf"))
        if best_score is None or score > best_score:
            best, best_score = m, score
    return best


def reported_method(results: Dict[str, dict]) -> str:
    """REPORTED_METHOD when it has a fit; else (a network validated without it) the
    highest-fit method, as ``best_method``."""
    return REPORTED_METHOD if fit_of(results.get(REPORTED_METHOD)) is not None else best_method(results)


def best_iteration(net_dir: PathLike) -> Optional[int]:
    """``refinement_report.json`` → ``metadata.best_iteration`` if that iteration has
    results, else the iteration with the highest reported-method fit (ties go to the later
    iteration). None if no iteration has results (refinement never ran)."""
    ref = _net(net_dir) / "refinement"
    report = _read_json(ref / "refinement_report.json")
    best = ((report or {}).get("metadata") or {}).get("best_iteration") if isinstance(report, dict) else None
    if isinstance(best, str) and best.strip().isdigit():
        best = int(best)
    if isinstance(best, int) and not isinstance(best, bool) and results_in(iteration_dir(net_dir, best)):
        return best
    ranked = []
    for n in iteration_numbers(net_dir):
        res = results_in(iteration_dir(net_dir, n))
        if res:
            fit = fit_of(res.get(reported_method(res)))
            ranked.append((fit if fit is not None else -1.0, n))
    return max(ranked)[1] if ranked else None


def best_model(net_dir: PathLike) -> ModelPaths:
    """The reported model: the best iteration if refinement ran, else the baseline.

    For a legacy iteration that has no tests snapshot (the original pipeline left the
    tests in ``data/``), ``tests`` is ``data/reconciled_perturbation_dataset.json``.
    """
    n = best_iteration(net_dir)
    if n is None:
        return baseline_paths(net_dir)
    paths = iteration_paths(net_dir, n)
    if not _exists(paths.tests):
        paths = ModelPaths(net_dir=paths.net_dir, iteration=n, results_dir=paths.results_dir,
                           network=paths.network, equations=paths.equations,
                           tests=baseline_paths(net_dir).tests, tests_from_baseline=True)
    return paths


# ---------------------------------------------------------------------------
# Relabels and removals: the one definition (structure check 8, export, the Studio)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class LabelChanges:
    """How the audited model's tests differ from the tests refinement started from."""
    relabels: Dict[str, str]      # test id -> original label (as written), in test order
    without_ed0: List[str]        # relabels with no ed0 kept (found by comparison only)
    removed: List[str]            # in iteration_0, missing from the audited iteration
    added: List[str]              # in the audited iteration, not in iteration_0
    has_iteration0: bool          # refinement/iteration_0/ exists
    tests_snapshot_missing: bool  # an iteration was audited and its tests file is missing


def read_test_rows(path: PathLike) -> List[Dict[str, Any]]:
    """Test rows of a reconciled tests file as stored (short keys); [] when missing or
    unreadable."""
    path = Path(path)
    if not _exists(path):
        return []
    try:
        rows = light_io.read_raw(str(path), "reconciled").get("perturbations", [])
    except (ValueError, OSError):
        return []
    return [r for r in rows or [] if isinstance(r, dict)]


def _row_id(row: Dict[str, Any]) -> str:
    return str(row.get("id", row.get("test_id", "")) or "").strip()


def _row_label(row: Dict[str, Any], *keys: str) -> str:
    return next((str(row[k]).strip() for k in keys if str(row.get(k) or "").strip()), "")


def relabels_and_removals(net_dir: PathLike, paths: ModelPaths) -> LabelChanges:
    """Relabels, removals and additions of the audited model ``paths`` (addendum P3).

    A test is relabelled when its label (``ed``) differs from any reference it has:
    ``ed0`` when recorded; for an iteration N >= 1, the same test's label in iteration_0;
    and for any iteration, once ``baseline_checksums.json`` exists (iteration_0 was a
    byte copy of the baseline at init), its label in
    ``data/reconciled_perturbation_dataset.json``. So neither an ``ed0`` set to the new
    label nor an edit to iteration_0 hides a label change. The original reported is the
    first of (iteration_0 label, data/ label, ed0) that differs from ``ed``.

    Removed: in iteration_0's tests but not in the audited iteration N >= 1 (with or
    without a test_exclusion fix). When the audited tests file is missing nothing is
    listed as removed; ``tests_snapshot_missing`` says so instead.
    """
    net = _net(net_dir)
    rows = read_test_rows(paths.tests)
    has0 = 0 in iteration_numbers(net)
    missing = paths.iteration is not None and not _exists(Path(paths.tests))
    ref0: Dict[str, str] = {}
    if paths.iteration not in (None, 0) and has0:
        ref0 = {_row_id(t): _row_label(t, "ed", "expected_direction")
                for t in read_test_rows(iteration_paths(net, 0).tests)}
    ref_data: Dict[str, str] = {}
    if (paths.iteration is not None
            and _exists(iteration_dir(net, 0) / BASELINE_CHECKSUMS)):
        ref_data = {_row_id(t): _row_label(t, "ed", "expected_direction")
                    for t in read_test_rows(baseline_paths(net).tests)}

    ndir = light_io.normalise_direction
    relabels: Dict[str, str] = {}
    without_ed0: List[str] = []
    for t in rows:
        tid, ed = _row_id(t), _row_label(t, "ed", "expected_direction")
        ed0 = _row_label(t, "ed0", "original_expected_direction")
        differing = [r for r in (ref0.get(tid, ""), ref_data.get(tid, ""), ed0)
                     if r and ndir(r) != ndir(ed)]
        if differing:
            relabels[tid] = differing[0]
            if not ed0:
                without_ed0.append(tid)

    current = [_row_id(t) for t in rows]
    present = set(current)
    removed = [] if missing else [tid for tid in ref0 if tid not in present]
    added = [tid for tid in current if ref0 and tid not in ref0]
    return LabelChanges(relabels=relabels, without_ed0=without_ed0, removed=removed,
                        added=added, has_iteration0=has0, tests_snapshot_missing=missing)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("usage: python Agent/shared/best_model.py <network_dir>")
    p = best_model(sys.argv[1])
    print(f"Model: {p.label}")
    for field in ("results_dir", "network", "equations", "tests"):
        print(f"  {field}: {getattr(p, field)}")
    if p.tests_from_baseline:
        print(f"  note: {TESTS_FROM_BASELINE_NOTE.format(label=p.label)}")
