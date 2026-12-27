#!/usr/bin/env python3
"""
Network merge, scoring: every trait's own tests on the merged network and on that trait's
single network, under both ODE propagators.

    python3 Agent/shared/merge_score.py <MERGED_DIR> [--single-cache FILE] [--workers N]

Reads the merged run folder (merge_networks.py) and its source runs, found by the absolute
``dir`` of each entry in ``data/merge_log.json``. Writes
``<MERGED_DIR>/validation/merge_scores.csv`` (one row per test and propagator) and
``<MERGED_DIR>/validation/merge_summary.json`` (fit per propagator and trait at three stages:
single, merged and repaired, how many tests the merge flipped, and how many merge-broken
tests the repair put right; and ``repair``, what the repair did: kept, kept_nothing,
no_targets, refused or not_run, read from data/repair_log.json).

Repaired is the merged folder's best model after ``merge_repair.py apply`` (its
refinement_report.json best_iteration, which best_model must resolve to as well); a merged
folder without refinement/ was not repaired, so repaired equals merged. The repaired network
is scored like the merged one: every test, held-back included, with its own K, n sweep.

The validators leave some tests unscored (a ``duplicate_of:`` encoding, a conflicting set,
a test whose gene is not in the network). Such a row has no prediction on that side and is
left out of that side's fits: each fit comes with its ``n``, and per trait ``scored`` (both
sides), ``scored_one_side`` and ``not_scored`` say how many tests each fit stands on. Flips
are counted only on tests both sides scored.

K and n are swept separately for the merged network and for each single network with the
validators' own rule (selection_fit on the shown tests that changed the phenotype), so
neither side is handicapped by the other's parameters. The grid points of a sweep run on a
worker pool (--workers, default up to 8), one ODE validation each; the choice is made in grid
order, so the rows are those of a serial sweep.

--single-cache FILE keeps each single network's sweep (K, n, rows) in FILE, keyed by the
sha256 of what it scored (the source run's best-model files and holdout list, the propagator
and the grid). run_merge.sh scores twice per run and the source runs do not change in between,
so the second run reuses them; it deletes FILE at the start of each run. An entry whose key no
longer matches is swept again and replaced.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
from ode_validator import SWEEP_K, SWEEP_N, validate_network_silent
from validation_common import held_out_ids, selection_fit

PROPAGATORS = {"hill": {"model": "hill"},
               "loglinear": {"model": "loglinear", "ko_clamp": True}}
CHANGED = ("increased", "decreased")
FIT_KEYS = ("fit_all", "fit_shown", "fit_held", "fit_changed", "fit_no_change")
COLUMNS = ["trait", "test_id", "held_out", "expected", "propagator", "scored",
           "repaired_scored", "single_pred", "merged_pred", "repaired_pred",
           "single_K", "single_n", "merged_K", "merged_n", "merged_converged",
           "repaired_K", "repaired_n", "repaired_converged", "new_edges_on_paths"]


class ScoreError(ValueError):
    """The merged folder or one of its source runs cannot be scored."""


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ScoreError(f"cannot read {path}: {exc}")


DEFAULT_WORKERS = min(8, os.cpu_count() or 1)


def _grid_point(task) -> dict:
    """One ODE validation of the K, n grid. Only what the sweep reads travels back from a
    worker process: the rows, and the metrics selection_fit falls back to without rows."""
    net_dir, paths, variant, K, n = task
    report = validate_network_silent(str(net_dir), K=K, n=n, paths=paths, variant=variant)
    if "error" in report:
        return {"error": report["error"]}
    return {"detailed_results": report["detailed_results"], "metrics": report.get("metrics")}


def sweep(net_dir: Path, variant: dict, paths=None, held: Optional[Set[str]] = None,
          pool: Optional[ProcessPoolExecutor] = None) -> Tuple[float, int, dict]:
    """Best K, n and its report over SWEEP_K x SWEEP_N; the first grid point wins a tie. With
    ``pool`` the grid points run on it; they are judged in grid order either way."""
    held = held_out_ids(net_dir) if held is None else held
    grid = [(K, n) for K in SWEEP_K for n in SWEEP_N]
    tasks = [(net_dir, paths, variant, K, n) for K, n in grid]
    reports = pool.map(_grid_point, tasks) if pool is not None else map(_grid_point, tasks)
    best = None
    for (K, n), report in zip(grid, reports):
        if "error" in report:
            raise ScoreError(f"{net_dir}: {report['error']}")
        fit = selection_fit(report, held)
        if best is None or fit > best[0]:
            best = (fit, K, n, report)
    return best[1], best[2], best[3]


def _rows_by_id(report: dict) -> Dict[str, dict]:
    return {r["test_id"]: r for r in report["detailed_results"]}


# ---------------------------------------------------------------------------
# routes the merge added
# ---------------------------------------------------------------------------

def _reach(start: Set[str], adjacency: Dict[str, Set[str]]) -> Set[str]:
    seen, todo = set(start), list(start)
    while todo:
        for nxt in adjacency.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def _new_edges_on_paths(test: dict, abbr: str, edges: List[dict]) -> str:
    """Merged edges that none of the test's own network supplied and that lie on a directed
    path from a perturbed node to the trait: the routes only the merge can have opened."""
    forward: Dict[str, Set[str]] = {}
    backward: Dict[str, Set[str]] = {}
    for e in edges:
        forward.setdefault(e["s"], set()).add(e["t"])
        backward.setdefault(e["t"], set()).add(e["s"])
    perturbed = set(test.get("ng", [])) | set(test.get("exo", {}))
    downstream = _reach(perturbed, forward)
    upstream = _reach({test["phenotype_node"]}, backward)
    return ";".join(f"{e['s']}>{e['t']}" for e in edges
                    if e["s"] in downstream and e["t"] in upstream
                    and not any(f["net"] == abbr for f in e["from"]))


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------

def _source_dirs(log: dict) -> Dict[str, Path]:
    """Source runs by the absolute ``dir`` the merge log recorded; they may live in another
    repository than the merged folder."""
    out = {}
    for s in log["source_networks"]:
        if not s.get("dir"):
            raise ScoreError(f"merge_log.json has no dir for source run {s['run']}")
        path = Path(s["dir"])
        if not path.is_dir():
            raise ScoreError(f"source run {s['run']} not found at {path}")
        out[s["abbr"]] = path
    return out


def repaired_model(merged_dir: Path) -> Optional[best_model.ModelPaths]:
    """The repaired model (merge_repair.py apply), or None when the folder was not repaired.
    A refinement/ without a report, or a report best_model does not resolve to, is refused:
    scoring the baseline as "repaired" would hide a failed or half-made apply."""
    ref = Path(merged_dir) / "refinement"
    if not ref.exists():
        return None
    report = _read(ref / "refinement_report.json")
    best = (report.get("metadata") or {}).get("best_iteration")
    if not isinstance(best, int) or isinstance(best, bool) or best < 1:
        raise ScoreError(f"{ref / 'refinement_report.json'} has no repaired best_iteration")
    resolved = best_model.best_iteration(merged_dir)
    if resolved != best:
        raise ScoreError(f"refinement_report.json names iteration {best} but best_model "
                         f"resolves iteration {resolved} (missing results?)")
    return best_model.iteration_paths(merged_dir, best)


# The note run_merge.sh writes to data/repair_log.json when the merge broke no shown test
NO_TARGETS_NOTE = "no merge-broken shown tests"


def repair_outcome(merged_dir: Path) -> str:
    """What the repair did to this merged folder, from its data/repair_log.json: "not_run"
    (no log: --no-repair, another --root, or scored before the repair), "no_targets",
    "refused" (apply refused; repaired = merged), "kept_nothing" or "kept". A log that says
    none of these, or that disagrees with refinement/, is refused rather than guessed at."""
    merged_dir = Path(merged_dir)
    path = merged_dir / "data" / "repair_log.json"
    if not path.is_file():
        outcome = "not_run"
    else:
        log = _read(path)
        if not isinstance(log, dict):
            raise ScoreError(f"{path} is not an object")
        kept = log.get("kept")
        if "refused" in log:
            outcome = "refused"
        elif log.get("note") == NO_TARGETS_NOTE:
            outcome = "no_targets"
        elif isinstance(kept, int) and not isinstance(kept, bool) and kept >= 0:
            outcome = "kept" if kept else "kept_nothing"
        else:
            raise ScoreError(f"{path} records no repair outcome (refused, no targets or kept)")
    repaired = (merged_dir / "refinement").exists()
    if repaired != (outcome == "kept"):
        raise ScoreError(f"repair outcome {outcome!r} ({path}) but refinement/ "
                         f"{'exists' if repaired else 'is missing'}")
    return outcome


def _single_key(run_dir: Path, paths: best_model.ModelPaths, variant: dict) -> str:
    """sha256 of what a single network's sweep rests on."""
    h = hashlib.sha256()
    for path in (paths.network, paths.equations, paths.tests, Path(run_dir) / "data" / "holdout.json"):
        h.update(str(path).encode("utf-8") + b"\0")
        h.update(path.read_bytes() if path.is_file() else b"<missing>")
    h.update(json.dumps([variant, list(SWEEP_K), list(SWEEP_N)], sort_keys=True).encode("utf-8"))
    return h.hexdigest()


def _single_sweeps(sources: Dict[str, Path], cache_path: Optional[Path],
                   pool) -> Dict[Tuple[str, str], Tuple[float, int, Dict[str, dict]]]:
    """Each single network's sweep per propagator, from the cache where its key matches."""
    cache = {}
    if cache_path is not None and cache_path.is_file():
        cache = _read(cache_path)
    out, fresh = {}, {}
    for prop, variant in PROPAGATORS.items():
        for abbr, run_dir in sources.items():
            paths = best_model.best_model(run_dir)
            key, slot = _single_key(run_dir, paths, variant), f"{prop}/{abbr}"
            hit = cache.get(slot)
            if isinstance(hit, dict) and hit.get("key") == key:
                K, n, rows = hit["K"], hit["n"], hit["rows"]
            else:
                K, n, report = sweep(run_dir, variant, paths=paths, held=held_out_ids(run_dir),
                                     pool=pool)
                rows = _rows_by_id(report)
            out[prop, abbr] = (K, n, rows)
            fresh[slot] = {"key": key, "K": K, "n": n, "rows": rows}
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(fresh), encoding="utf-8")
    return out


def score(merged_dir: Path, workers: int = DEFAULT_WORKERS,
          single_cache: Optional[Path] = None) -> List[dict]:
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            return _score(Path(merged_dir), pool, single_cache)
    return _score(Path(merged_dir), None, single_cache)


def _score(merged_dir: Path, pool, single_cache: Optional[Path]) -> List[dict]:
    log = _read(merged_dir / "data" / "merge_log.json")
    tests = _read(merged_dir / "data" / "reconciled_perturbation_dataset.json")["perturbations"]
    edges = _read(merged_dir / "network" / "network.json")["edges"]
    abbr_of_run = {s["run"]: s["abbr"] for s in log["source_networks"]}
    sources = _source_dirs(log)
    held = held_out_ids(merged_dir)
    repaired_paths = repaired_model(merged_dir)

    single = _single_sweeps(sources, single_cache, pool)

    rows = []
    for prop, variant in PROPAGATORS.items():
        mK, mn, mreport = sweep(merged_dir, variant, held=held, pool=pool)
        merged = _rows_by_id(mreport)
        if repaired_paths is None:
            rK, rn, repaired = mK, mn, merged
        else:
            rK, rn, rreport = sweep(merged_dir, variant, paths=repaired_paths, held=held,
                                    pool=pool)
            repaired = _rows_by_id(rreport)
        for t in tests:
            abbr = abbr_of_run[t["source_run"]]
            sK, sn, srows = single[prop, abbr]
            own_id = t["id"][len(abbr) + 1:]
            s, m, r = srows.get(own_id), merged.get(t["id"]), repaired.get(t["id"])
            # A side without a result row did not score the test; say so, so it is never
            # compared against None.
            scored = {(True, True): "both", (True, False): "single_only",
                      (False, True): "merged_only", (False, False): "neither"}[s is not None,
                                                                               m is not None]
            rows.append({
                "trait": t["phenotype_node"], "test_id": t["id"], "held_out": t["id"] in held,
                "expected": (m or s or {}).get("expected_direction"), "propagator": prop,
                "scored": scored, "repaired_scored": r is not None,
                "single_pred": s and s["predicted_direction"],
                "merged_pred": m and m["predicted_direction"],
                "repaired_pred": r and r["predicted_direction"],
                "single_K": sK, "single_n": sn, "merged_K": mK, "merged_n": mn,
                "merged_converged": m and m["converged"],
                "repaired_K": rK, "repaired_n": rn, "repaired_converged": r and r["converged"],
                "new_edges_on_paths": _new_edges_on_paths(t, abbr, edges)})
    return rows


def _scored_by(row: dict, side: str) -> bool:
    if side == "repaired":
        return row.get("repaired_scored") is True
    return row["scored"] in ("both", f"{side}_only")


def _fit(rows: List[dict], side: str) -> Dict[str, Optional[float]]:
    """Fit per class over the rows this side scored, each with its n."""
    rows = [r for r in rows if _scored_by(r, side)]
    classes = {"all": rows,
               "shown": [r for r in rows if not r["held_out"]],
               "held": [r for r in rows if r["held_out"]],
               "changed": [r for r in rows if r["expected"] in CHANGED],
               "no_change": [r for r in rows if r["expected"] == "unchanged"]}
    out: Dict[str, Optional[float]] = {}
    for name, sub in classes.items():
        right = sum(r[f"{side}_pred"] == r["expected"] for r in sub)
        out[f"fit_{name}"] = round(100.0 * right / len(sub), 1) if sub else None
        out[f"n_{name}"] = len(sub)
    return out


def _repair_counts(rows: List[dict]) -> Dict[str, int]:
    """Merge-broken tests (both sides scored, right single, wrong merged) the repair put right,
    and tests right merged that the repair turned wrong; a test the repaired network does not
    score counts as wrong, as in the keep rule. Shown tests (the repair's targets) and held-back
    tests (the trust check) are counted apart."""
    def right(r, side):
        return _scored_by(r, side) and r[f"{side}_pred"] == r["expected"]
    out = {}
    for suffix, held in (("", False), ("_held", True)):
        sub = [r for r in rows if bool(r["held_out"]) is held]
        out["repair_put_right" + suffix] = sum(
            r["scored"] == "both" and right(r, "single") and not right(r, "merged")
            and right(r, "repaired") for r in sub)
        out["repair_newly_wrong" + suffix] = sum(
            right(r, "merged") and not right(r, "repaired") for r in sub)
    return out


def summarise(rows: List[dict]) -> dict:
    """Per propagator and trait: fit of the single, merged and repaired network, the tests the
    merge turned from right to wrong or wrong to right (tests both sides scored), and the
    merge-broken tests the repair put right (_repair_counts)."""
    out: dict = {}
    for prop in PROPAGATORS:
        for trait in dict.fromkeys(r["trait"] for r in rows):
            sub = [r for r in rows if r["propagator"] == prop and r["trait"] == trait]
            both = [r for r in sub if r["scored"] == "both"]
            right = lambda r, side: r[f"{side}_pred"] == r["expected"]
            out.setdefault(prop, {})[trait] = {
                "tests": len(sub), "scored": len(both),
                "scored_one_side": sum(r["scored"] in ("single_only", "merged_only") for r in sub),
                "not_scored": sum(r["scored"] == "neither" for r in sub),
                "single": _fit(sub, "single"), "merged": _fit(sub, "merged"),
                "repaired": _fit(sub, "repaired"), **_repair_counts(sub),
                "flipped_right_to_wrong": sum(right(r, "single") and not right(r, "merged")
                                              for r in both),
                "flipped_wrong_to_right": sum(right(r, "merged") and not right(r, "single")
                                              for r in both),
                "not_converged": sum(r["merged_converged"] is False for r in sub)}
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Score a merged network against its sources.")
    ap.add_argument("merged_dir")
    ap.add_argument("--single-cache", default=None,
                    help="keep the single networks' sweeps in this file (run_merge.sh)")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                    help="parallel grid points (default: up to 8)")
    args = ap.parse_args(argv)
    merged_dir = Path(args.merged_dir)
    try:
        rows = score(merged_dir, workers=args.workers,
                     single_cache=Path(args.single_cache) if args.single_cache else None)
    except ScoreError as exc:
        print(f"merge scoring refused: {exc}", file=sys.stderr)
        return 1
    try:
        outcome = repair_outcome(merged_dir)
    except ScoreError as exc:
        print(f"merge scoring refused: {exc}", file=sys.stderr)
        return 1
    out = merged_dir / "validation"
    out.mkdir(parents=True, exist_ok=True)
    with (out / "merge_scores.csv").open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    summary = summarise(rows)
    (out / "merge_summary.json").write_text(
        json.dumps({"repair": outcome, **summary}, indent=1), encoding="utf-8")
    for prop, traits in summary.items():
        for trait, t in traits.items():
            print(f"{prop:9s} {trait}: fit single {t['single']['fit_all']}% "
                  f"(n={t['single']['n_all']}) -> merged {t['merged']['fit_all']}% "
                  f"(n={t['merged']['n_all']}) -> repaired {t['repaired']['fit_all']}% "
                  f"(n={t['repaired']['n_all']}); {t['flipped_right_to_wrong']} right-to-wrong, "
                  f"{t['flipped_wrong_to_right']} wrong-to-right; {t['not_scored']} not scored, "
                  f"{t['scored_one_side']} scored on one side; repair put right "
                  f"{t['repair_put_right']}, newly wrong {t['repair_newly_wrong']}")
    print(f"repair: {outcome}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
