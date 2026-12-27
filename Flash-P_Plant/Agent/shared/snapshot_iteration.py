#!/usr/bin/env python3
"""
Make one self-contained refinement iteration (addendum §1.1, P2).

USAGE (from the project root):
    python Agent/shared/snapshot_iteration.py <NET> init
        Copy the baseline into <NET>/refinement/iteration_0/: network/network.json ->
        network_snapshot.json, network/algebraic_equations.json -> equations_snapshot.json,
        data/reconciled_perturbation_dataset.json ->
        reconciled_perturbation_dataset_snapshot.json, and the validation/ results under
        the names the validators' --iteration writes. Records baseline_checksums.json
        (sha256 of the three baseline model files) so later edits to them can be reported.
        Refuses if iteration_0 already exists.

    python Agent/shared/snapshot_iteration.py <NET> next [--from K]
        Create iteration_<max+1>/ with copies of iteration K's network, equations and
        tests snapshots (default K: the highest iteration). Results and fixes_applied.json
        are not copied: REFINEMENT edits the snapshots, writes fixes_applied.json, then
        runs the three validators with --iteration N.

Writes only inside <NET>/refinement/. Prints the new folder's path.
Exit codes: 0 done; 1 refused or a source file is missing; 2 <NET> missing or bad usage.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict, Optional

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import light_io

# baseline file (relative to <NET>) -> name inside iteration_0 (a byte copy at init, so
# baseline_checksums.json also holds the checksum of each iteration_0 snapshot)
BASELINE_MODEL = {
    "network/network.json": best_model.NETWORK_SNAPSHOT,
    "network/algebraic_equations.json": best_model.EQUATIONS_SNAPSHOT,
    "data/reconciled_perturbation_dataset.json": best_model.TESTS_SNAPSHOT,
}


class SnapshotError(Exception):
    """The iteration cannot be made (it exists, or a source file is missing)."""


def _copy_all(folder: Path, sources: Dict[Path, str]) -> None:
    """Create ``folder`` and copy each source to its name; nothing is left on failure."""
    folder.mkdir(parents=True)
    try:
        for src, name in sources.items():
            shutil.copyfile(src, folder / name)
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
        raise


def _require(paths) -> None:
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise SnapshotError("missing: " + ", ".join(missing))


def init_iteration0(net_dir) -> Path:
    """Copy the baseline model and its results into ``refinement/iteration_0/``."""
    base = best_model.baseline_paths(net_dir)
    net = base.net_dir
    folder = net / "refinement" / "iteration_0"
    if folder.exists():
        raise SnapshotError(f"{folder} already exists; refinement has already started")
    model = {net / rel: name for rel, name in BASELINE_MODEL.items()}
    _require(model)
    sources = dict(model)
    for method, names in best_model.RESULT_FILES.items():
        src = next((base.results_dir / n for n in names if (base.results_dir / n).is_file()), None)
        if src is not None:
            sources[src] = best_model.ITERATION_RESULT_NAMES[method]
    selected_ode = base.results_dir / "ode_equations.json"
    if selected_ode.is_file():
        sources[selected_ode] = "ode_equations.json"
    _copy_all(folder, sources)
    sums = {rel: light_io.sha256_file(str(net / rel)) for rel in BASELINE_MODEL}
    (folder / best_model.BASELINE_CHECKSUMS).write_text(
        json.dumps(sums, indent=2) + "\n", encoding="utf-8")
    return folder


def next_iteration(net_dir, from_n: Optional[int] = None) -> Path:
    """Create ``refinement/iteration_<max+1>/`` from iteration ``from_n`` (default: the
    highest) — network, equations and tests snapshots only."""
    net = best_model.baseline_paths(net_dir).net_dir
    numbers = best_model.iteration_numbers(net)
    if 0 not in numbers:
        raise SnapshotError(f"{net / 'refinement' / 'iteration_0'} is missing; "
                            f"run snapshot_iteration.py {net_dir} init first")
    k = max(numbers) if from_n is None else from_n
    if k not in numbers:
        raise SnapshotError(f"{net / 'refinement' / f'iteration_{k}'} does not exist")
    src = best_model.iteration_paths(net, k)
    sources = {src.network: best_model.NETWORK_SNAPSHOT,
               src.equations: best_model.EQUATIONS_SNAPSHOT,
               src.tests: best_model.TESTS_SNAPSHOT}
    _require(sources)
    folder = net / "refinement" / f"iteration_{max(numbers) + 1}"
    _copy_all(folder, sources)
    return folder


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Create a self-contained refinement iteration folder.")
    ap.add_argument("network_dir", help="the run folder <NET>")
    ap.add_argument("command", choices=("init", "next"))
    ap.add_argument("--from", dest="from_n", type=int, default=None,
                    help="next only: copy iteration K (default: the highest)")
    args = ap.parse_args(argv)
    net = Path(args.network_dir)
    if not net.is_dir():
        print(f"ERROR: network folder not found: {net}", file=sys.stderr)
        return 2
    if args.command == "init" and args.from_n is not None:
        print("ERROR: --from is only valid with next", file=sys.stderr)
        return 2
    try:
        folder = init_iteration0(net) if args.command == "init" else next_iteration(net, args.from_n)
    except SnapshotError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(folder)
    return 0


if __name__ == "__main__":
    sys.exit(main())
