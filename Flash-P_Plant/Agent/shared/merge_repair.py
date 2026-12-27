#!/usr/bin/env python3
"""
Merge repair: a work folder that holds only what the repair agent may see, and the agent's
per-iteration commands on it.

    python3 Agent/shared/merge_repair.py prepare <MERGED_DIR>
    python3 Agent/shared/merge_repair.py validate <WORK> <N>
    python3 Agent/shared/merge_repair.py decide <WORK> <N>
    python3 Agent/shared/merge_repair.py apply <WORK> <MERGED_DIR> [--agent-exit N]

Reads a scored merged folder (merge_networks.py, merge_score.py) and writes the sibling
``Repair_<name>`` (``Merged_`` prefix dropped): the merged network, equations, curated edges,
evidence and tests with every held-back test removed, an empty holdout, the merge-broken shown
tests as ``data/repair_targets.json``, and ``refinement/iteration_0/`` made as for a single
network (the ODE validator with its K, n sweep runs on the work folder first).

A merge-broken test is shown (not held back), scored on both sides, right on its single
network and wrong on the merged one, read from the log-linear rows of merge_scores.csv.
The held-back tests are the merge's independent check; nothing in the work folder, its
validator outputs included, may name one.

validate N sweeps K and n (log-linear, knockout clamp) for refinement/iteration_N/ on the
fixed set's tests whose trait changed, writes iteration_N/ode_validation_results.json (with the
sha256 of the snapshots it scored) and compares it with iteration 0. decide N applies the keep
rule against the best iteration so far and records the decision (fixes_applied.json results,
refinement_report.json); it refuses results whose snapshots changed after validate. Both
refuse, with exit 2, a folder that is not a work folder, and with exit 1 an iteration above
MAX_ITERATIONS (2); decide also refuses an iteration of fewer than MIN_FIXES (1) or more than
MAX_FIXES (5) fixes.

The keep rule: an iteration is kept iff it puts right at least 2 more merge-broken shown tests
than it turns wrong among all fixed-set tests, no trait's fit on its fixed-set tests whose
trait changed falls, and every fix is allowed (check_fixes). A fixed-set test that is not
scored, or not converged, counts as wrong.

apply (run by run_merge.sh after the agent, not by the agent) replays the kept fixes onto the
full merged folder <MERGED_DIR>, which run_merge.sh names: it must be the work folder's own
(work_path) and the one repair_marker.json records, and the work folder's iteration 0 must be
that folder's baseline (network and equations byte for byte, the tests as prepare writes
them). The decisions it reads are the agent's to write, so it trusts none of
them. Every kept iteration is re-checked as decide checked it: check_fixes, with the name map
and the existing edges' judgements read from the merged folder; the undeclared-change diff;
and the keep rule, re-scored by validate's own sweep against the iteration it was compared
with. The report's best_iteration must be the last iteration recorded as kept. On any problem
apply refuses and writes nothing. The best iteration and each kept iteration it builds on
(fixes_applied.json results.compared_with_iteration) are replayed in order onto the merged
baseline, held-back tests included, as the merged folder's refinement/iteration_1 (iteration_0
is the baseline). The ODE validator then scores both. The merged folder's data/repair_log.json
says what was kept ("kept" = number of fixes) and the repair agent's exit status
(--agent-exit, from run_merge.sh; null when no agent ran). When nothing was kept, that log is
the only write. A refused apply writes only the log, {"refused": <reason>, "agent_exit": N}.
apply refuses a merged folder that already has refinement/ (and leaves its log alone).

Fixes are replayed by one function for decide and apply (replay_snapshots). A node split
re-points every edge on the joined node by its source networks: an edge from several is
duplicated onto each network's node, sign kept. Equations follow their edges, and every test
naming the node, held-back or shown, follows its own source network. An edge the repair adds
names the post-split IDs, so it comes after the split.
"""

from __future__ import annotations

import contextlib
import copy
import csv
import datetime
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from pydantic import ValidationError

import best_model
import flashp_version
import light_io
import merge_networks
import snapshot_iteration
from merge_names import DATABASE, JUDGEMENTS_GROUNDED, evidence_confirmed, evidence_status
from ode_validator import SWEEP_K, SWEEP_N, validate_network, validate_network_silent
from schemas.refinement import FixApplied, RefinementReportFile

# The propagator the repair is judged on (merge_score.PROPAGATORS["loglinear"]); the ODE
# validator's CLI runs it with the knockout clamp on.
PROPAGATOR = "loglinear"
VARIANT = {"model": "loglinear", "ko_clamp": True}      # merge_score.PROPAGATORS["loglinear"]
ODE_VALIDATOR = Path(__file__).with_name("ode_validator.py")
# Files copied unchanged. name_map.json and merge_log.json stay: node splits and the
# name-sync decisions (name_sync_cid) are read from them.
COPIED = ("network/network.json", "network/algebraic_equations.json",
          "data/curated_edges.json", "data/merge_log.json", "data/name_map.json")


class RepairError(Exception):
    """The work folder cannot be made (it exists, the merged folder is not ready, or a
    held-back test would leak into it), or a repair command cannot run on it."""


class NotWorkFolder(RepairError):
    """An agent-facing command was pointed at a folder that is not a work folder (exit 2):
    run on the merged folder it would read held-back tests."""


def work_path(merged_dir: Path) -> Path:
    merged_dir = Path(merged_dir)
    return merged_dir.parent / ("Repair_" + merged_dir.name.removeprefix("Merged_"))


def is_work_folder(path) -> bool:
    return (Path(path) / "data" / "repair_marker.json").is_file()


def require_work_folder(path) -> Path:
    path = Path(path).resolve()
    if not is_work_folder(path):
        raise NotWorkFolder(f"{path} is not a repair work folder (no data/repair_marker.json); "
                            f"run merge_repair.py prepare on the merged folder first")
    return path


def _read(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RepairError(f"cannot read {path}: {exc}")


def _dump(data) -> str:
    return json.dumps(data, indent=1) + "\n"


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dump(data), encoding="utf-8")


def _score_rows(merged_dir: Path) -> List[dict]:
    path = merged_dir / "validation" / "merge_scores.csv"
    if not path.is_file():
        raise RepairError(f"{path} is missing; run merge_score.py first")
    with path.open(newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if r["propagator"] == PROPAGATOR]


def _plan(rows: List[dict]) -> dict:
    """Fixed set and targets from the shown rows both sides scored."""
    shown = [r for r in rows if r["held_out"] != "True" and r["scored"] == "both"]
    return {"fixed_set": [r["test_id"] for r in shown],
            "targets": [{"test_id": r["test_id"], "trait": r["trait"], "expected": r["expected"],
                         "single_pred": r["single_pred"], "merged_pred": r["merged_pred"],
                         "new_edges_on_paths": [e for e in r["new_edges_on_paths"].split(";") if e]}
                        for r in shown
                        if r["single_pred"] == r["expected"] != r["merged_pred"]]}


RECORD_KEYS = ("id", "test_id")


def _held_records(node, held: set, where: str = "") -> List[str]:
    """Places in parsed JSON where a held-back test has a record: a dict whose id/test_id is
    held, or a dict keyed by a held ID (per-test dumps). A held ID inside a flag string
    (twin:/duplicate_of:) is a reference from a shown test, not a record, and is allowed."""
    found = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key in held:
                found.append(f"{where}/{key}")
            if key in RECORD_KEYS and isinstance(value, str) and value in held:
                found.append(f"{where}/{key}={value}")
            found += _held_records(value, held, f"{where}/{key}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            found += _held_records(value, held, f"{where}[{i}]")
    return found


def _csv_held_records(path: Path, held: set) -> List[str]:
    with path.open(newline="", encoding="utf-8", errors="ignore") as fh:
        reader = csv.DictReader(fh)
        cols = [c for c in (reader.fieldnames or []) if c in RECORD_KEYS]
        return [f"row {i}" for i, row in enumerate(reader, 2)
                if any(row.get(c) in held for c in cols)]


def _doi_key(doi) -> str:
    """A DOI as compared here: papers keys and evidence rows may differ in case."""
    return str(doi or "").strip().lower()


def _cited(rows) -> Set[str]:
    """DOIs (doi, previous_doi) evidence rows cite, their source records (``from``) included."""
    out = set()
    for row in rows:
        records = row.get("from") if isinstance(row.get("from"), list) else []
        for rec in (row, *records):
            if isinstance(rec, dict):
                out.update(_doi_key(rec.get(k)) for k in ("doi", "previous_doi") if rec.get(k))
    return out


def _check_no_leak(work: Path, held: set, held_only_dois: Set[str] = frozenset()) -> None:
    """No record of a held-back test (its row, expected direction or evidence) anywhere in
    the work folder: tests, evidence, targets and every validator output; and no paper
    (title, abstract) that only held-back tests cite as a key of evidence.json's papers."""
    for path in sorted(p for p in work.rglob("*") if p.is_file()):
        if path.suffix == ".json":
            try:
                hits = _held_records(json.loads(path.read_text(encoding="utf-8")), held)
            except ValueError as exc:
                raise RepairError(f"{path.relative_to(work)} is not valid JSON: {exc}")
        elif path.suffix == ".csv":
            hits = _csv_held_records(path, held)
        else:
            continue
        if hits:
            raise RepairError(f"held-back test record in {path.relative_to(work)}: "
                              + ", ".join(hits[:3]))
    plan = _read(work / "data" / "repair_targets.json")
    leaked = held.intersection(plan["fixed_set"])
    if leaked:
        raise RepairError(f"held-back test in repair_targets.json fixed_set: {sorted(leaked)}")
    evidence = work / "data" / "evidence.json"
    papers = (_read(evidence).get("papers") or {}) if evidence.is_file() else {}
    leaked = sorted(doi for doi in papers if _doi_key(doi) in held_only_dois)
    if leaked:
        raise RepairError(f"evidence.json papers holds a paper only held-back tests cite: "
                          f"{', '.join(leaked[:3])}")


def _read_held(merged_dir: Path) -> set:
    """The merged folder's held-back list, read strictly: validation_common.held_out_ids
    returns an empty set for a missing file, which here would let held tests into the
    shown-only folder unnoticed."""
    path = merged_dir / "data" / "holdout.json"
    data = _read(path)
    held = data.get("held_out") if isinstance(data, dict) else None
    if not isinstance(held, list):
        raise RepairError(f"{path} has no held_out list")
    return set(held)


def _run_ode_validator(work: Path, iteration: Optional[int] = None) -> None:
    """The single pipeline's validator with its K, n sweep: on the baseline it writes
    validation/ode_validation_results.json (init copies it into iteration_0); with an
    iteration, into refinement/iteration_N/."""
    extra = [] if iteration is None else ["--iteration", str(iteration)]
    proc = subprocess.run([sys.executable, str(ODE_VALIDATOR), str(work), "--sensitivity",
                           "--propagation", PROPAGATOR, *extra], capture_output=True, text=True)
    if proc.returncode != 0:
        where = work if iteration is None else f"{work} iteration {iteration}"
        raise RepairError(f"ODE validator failed on {where}: "
                          f"{(proc.stderr or proc.stdout).strip()[-500:]}")


def _shown_tests(merged_dir: Path, held: set) -> Tuple[dict, List[dict]]:
    """The merged tests file with every held-back test removed, as the work folder holds it
    (prepare writes it; apply checks iteration 0 against it), and the held-back tests."""
    tests = _read(merged_dir / "data" / "reconciled_perturbation_dataset.json")
    held_tests = [t for t in tests["perturbations"] if t["id"] in held]
    tests["perturbations"] = [t for t in tests["perturbations"] if t["id"] not in held]
    tests.setdefault("metadata", {})["total_tested"] = len(tests["perturbations"])
    return tests, held_tests


def prepare(merged_dir) -> Path:
    merged_dir = Path(merged_dir).resolve()
    work = work_path(merged_dir)
    if (merged_dir / "refinement").exists():
        raise RepairError(f"{merged_dir / 'refinement'} exists: this merged folder was already "
                          f"repaired, so it cannot be repaired again")
    if work.exists():
        raise RepairError(f"{work} already exists")
    held = _read_held(merged_dir)
    plan = _plan(_score_rows(merged_dir))
    tests, held_tests = _shown_tests(merged_dir, held)
    evidence = _read(merged_dir / "data" / "evidence.json")
    held_rows = [t for t in evidence.get("perturbations", []) if t["id"] in held]
    evidence["perturbations"] = [t for t in evidence.get("perturbations", [])
                                 if t["id"] not in held]
    # A paper's abstract tells the result of the tests that cite it: keep only the papers a
    # kept edge row or a shown test row cites
    cited = _cited(evidence.get("edges", [])) | _cited(evidence["perturbations"])
    held_only = (_cited(held_rows) | {_doi_key(t.get("d")) for t in held_tests if t.get("d")}) - cited
    if "papers" in evidence:
        evidence["papers"] = {doi: paper for doi, paper in evidence["papers"].items()
                              if _doi_key(doi) in cited}
    try:
        for rel in COPIED:
            dst = work / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(merged_dir / rel, dst)
        _write(work / "data" / "reconciled_perturbation_dataset.json", tests)
        _write(work / "data" / "evidence.json", evidence)
        _write(work / "data" / "holdout.json", {"fraction": 0.0, "held_out": []})
        _write(work / "data" / "repair_targets.json", plan)
        _write(work / "data" / "repair_marker.json",
               {"merged_dir": str(merged_dir),
                "prepared": datetime.datetime.now().isoformat(timespec="seconds")})
        _run_ode_validator(work)
        try:
            snapshot_iteration.init_iteration0(work)
        except snapshot_iteration.SnapshotError as exc:
            raise RepairError(str(exc))
        _check_no_leak(work, held, held_only)
    except (OSError, RepairError):
        # a half-made folder would block the next attempt and could hold a held-back test
        shutil.rmtree(work, ignore_errors=True)
        raise
    return work


# ---------------------------------------------------------------------------
# comparing iterations on the fixed set
# ---------------------------------------------------------------------------

CHANGED = ("increased", "decreased")
KEEP_MARGIN = 2           # puts right - newly wrong must reach this (spec: a design call)
MAX_ITERATIONS = 2        # stop after 2 iterations or 2 consecutive reverts
MAX_CONSECUTIVE_REVERTS = 2
# Fixes per iteration. The spec asks for 2-5 related fixes; 1 is allowed so that a single
# decisive fix (one shortcut removal putting several targets right) can be kept (design call).
MIN_FIXES, MAX_FIXES = 1, 5
REPORT = Path("refinement") / "refinement_report.json"
RESULTS = "ode_validation_results.json"
# Iteration 0 scored by validate's own sweep (prepare's validator run chose K, n on a slightly
# different set of tests); every comparison uses this, never prepare's results file.
REFERENCE = "repair_reference.json"
DEFAULT_WORKERS = min(8, os.cpu_count() or 1)


def rows_by_id(report: dict) -> Dict[str, dict]:
    return {r["test_id"]: r for r in report.get("detailed_results") or []}


def _pct(right: int, total: int) -> Optional[float]:
    return round(100.0 * right / total, 1) if total else None


def iteration_results(work: Path, n: int) -> dict:
    """Iteration N's ODE results as validate wrote them (N >= 1)."""
    path = best_model.iteration_dir(work, n) / RESULTS
    if not path.is_file():
        raise RepairError(f"{path} is missing; run merge_repair.py validate {work} {n} first")
    return _read(path)


def _load(path: Path) -> dict:
    try:
        return light_io.load(str(path))
    except (OSError, ValueError, KeyError) as exc:
        raise RepairError(f"cannot read {path}: {exc}")


class Reference:
    """The fixed set and iteration 0 as validate scores it: each test's expected direction and
    trait (from iteration 0's tests; merge repair may not relabel), the merge-broken targets,
    and iteration 0's K, n and rows from validate's sweep. A target already right there is
    flagged (``already_right``) and never counted as put right."""

    def __init__(self, plan: dict, tests0: Dict[str, dict]):
        self.fixed: List[str] = list(plan["fixed_set"])
        self.all_targets: List[str] = [t["test_id"] for t in plan["targets"]]
        if not self.fixed:
            raise RepairError("the fixed set is empty: there is nothing to repair")
        outside = sorted(set(self.all_targets) - set(self.fixed))
        if outside:
            raise RepairError(f"targets outside the fixed set in repair_targets.json: {outside[:5]}")
        missing = [t for t in self.fixed if t not in tests0]
        if missing:
            raise RepairError(f"fixed-set tests missing from iteration_0's tests: {missing[:5]}")
        self.expected = {t: tests0[t]["expected_direction"] for t in self.fixed}
        self.trait = {t: tests0[t]["phenotype_node"] for t in self.fixed}
        changed = [t for t in self.fixed if self.expected[t] in CHANGED]
        # as selection_fit: the tests whose trait changed, or every test when none did
        self.selection = changed or self.fixed
        self.K = self.n = None
        self.rows0: Dict[str, dict] = {}
        self.already_right: List[str] = []
        self.targets: List[str] = list(self.all_targets)

    def set_baseline(self, K, n, rows0: Dict[str, dict]) -> None:
        self.K, self.n, self.rows0 = K, n, rows0
        self.already_right = [t for t in self.all_targets if self.right(rows0, t)]
        self.targets = [t for t in self.all_targets if t not in self.already_right]

    @classmethod
    def load(cls, work: Path, workers: int = DEFAULT_WORKERS) -> "Reference":
        """The cached reference, or validate's sweep on iteration 0 (then cached). A cache made
        from other iteration_0 snapshots is refused, not silently replaced."""
        paths = best_model.iteration_paths(work, 0)
        tests0 = {t["test_id"]: t for t in _load(paths.tests)["perturbations"]}
        ref = cls(_read(work / "data" / "repair_targets.json"), tests0)
        cache = paths.results_dir / REFERENCE
        if cache.is_file():
            data = _read(cache)
            recorded, now = data.get("snapshot_sha256") or {}, snapshot_sums(work, 0)
            changed = [name for name in now if recorded.get(name) != now[name]]
            if changed:
                raise RepairError(f"{', '.join(changed)} changed after {cache.name} was made; "
                                  f"iteration 0 and the fixed set are the baseline and must "
                                  f"not be edited")
            if data.get("rows_sha256") != _rows_sum(data):
                raise RepairError(f"{cache.name} was edited after validate wrote it (its K, n "
                                  f"or rows no longer match their checksum)")
            ref.set_baseline(data["K"], data["n"], rows_by_id(data))
            return ref
        K, n, report = sweep(work, 0, ref, workers)
        write_reference(work, K, n, report["detailed_results"])
        ref.set_baseline(K, n, rows_by_id(report))
        return ref

    def right(self, rows: Dict[str, dict], tid: str) -> bool:
        """Right only if scored and converged: a test that stops being scored counts as wrong."""
        r = rows.get(tid)
        return (r is not None and r.get("converged") is not False
                and r.get("predicted_direction") == self.expected[tid])

    def selected_right(self, rows: Dict[str, dict]) -> int:
        return sum(self.right(rows, t) for t in self.selection)

    def fit(self, rows: Dict[str, dict]) -> float:
        """Fit (percent) on the fixed set's tests whose trait changed."""
        return _pct(self.selected_right(rows), len(self.selection))

    def by_trait(self, rows: Dict[str, dict]) -> Dict[str, Tuple[int, int]]:
        out: Dict[str, Tuple[int, int]] = {}
        for t in self.selection:
            right, total = out.get(self.trait[t], (0, 0))
            out[self.trait[t]] = (right + self.right(rows, t), total + 1)
        return out

    def compare(self, base: Dict[str, dict], new: Dict[str, dict]) -> dict:
        before, after = self.by_trait(base), self.by_trait(new)
        return {
            "put_right": [t for t in self.targets if not self.right(base, t) and self.right(new, t)],
            "newly_wrong": [t for t in self.fixed if self.right(base, t) and not self.right(new, t)],
            "fits": {tr: {"before": _pct(*before[tr]), "after": _pct(*after[tr]),
                          "n": before[tr][1]} for tr in before},
            # compared as counts over the same tests, so rounding cannot hide a fall
            "falls": [tr for tr in before if after[tr][0] < before[tr][0]]}


def snapshot_sums(work: Path, n: int) -> Dict[str, str]:
    """sha256 of what iteration N's scores rest on: its three snapshots and the fixed set
    with its targets (data/repair_targets.json)."""
    paths = best_model.iteration_paths(work, n)
    files = (paths.equations, paths.tests, paths.network, work / "data" / "repair_targets.json")
    return {p.name: light_io.sha256_file(str(p)) for p in files}


def _rows_sum(data: dict) -> str:
    """sha256 of the reference's own K, n and rows. The cache sits in a folder the agent can
    write, so an edited row must be caught rather than trusted."""
    body = json.dumps({"K": data.get("K"), "n": data.get("n"),
                       "detailed_results": data.get("detailed_results")}, sort_keys=True)
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def write_reference(work: Path, K, n, detailed_results: List[dict]) -> Path:
    path = best_model.iteration_dir(work, 0) / REFERENCE
    data = {"K": K, "n": n, "detailed_results": detailed_results}
    _write(path, {**data, "selected_on": "fixed set's tests whose trait changed",
                  "snapshot_sha256": snapshot_sums(work, 0), "rows_sha256": _rows_sum(data)})
    return path


def rows_of(work: Path, ref: Reference, n: int) -> Dict[str, dict]:
    """Result rows of iteration N: the reference for 0, validate's results otherwise."""
    return ref.rows0 if n == 0 else rows_by_id(iteration_results(work, n))


def _ids(ids: List[str], limit: int = 8) -> str:
    more = f" and {len(ids) - limit} more" if len(ids) > limit else ""
    return ", ".join(ids[:limit]) + more


def _fit_lines(fits: dict, limit: int = 10) -> List[str]:
    return [f"  {tr}: fit on fixed-set tests whose trait changed {f['before']} -> {f['after']} "
            f"(n={f['n']})" for tr, f in list(fits.items())[:limit]]


def already_right_line(ref: Reference) -> List[str]:
    if not ref.already_right:
        return []
    return [f"  targets already right at iteration 0 (not counted as put right): "
            f"{_ids(ref.already_right)}"]


def _iteration_cap(iteration: int) -> Optional[str]:
    if iteration > MAX_ITERATIONS:
        return (f"iteration {iteration} is above the cap of {MAX_ITERATIONS} iterations "
                f"(MAX_ITERATIONS): stop; the best iteration so far is what run_merge.sh applies")
    return None


def _fix_cap(n_fixes: int) -> Optional[str]:
    if not MIN_FIXES <= n_fixes <= MAX_FIXES:
        return (f"{n_fixes} fixes; an iteration holds {MIN_FIXES} to {MAX_FIXES} fixes "
                f"(MAX_FIXES): a package of related fixes, or one decisive fix")
    return None


def _check_iteration(work: Path, iteration: int) -> Path:
    if iteration < 1:
        raise RepairError("iteration 0 is the merged baseline (scored by validate's sweep "
                          "and cached as the reference); repair iterations start at 1")
    capped = _iteration_cap(iteration)
    if capped:
        raise RepairError(capped)
    folder = best_model.iteration_dir(work, iteration)
    if not folder.is_dir():
        raise RepairError(f"{folder} does not exist; create it with "
                          f"snapshot_iteration.py {work} next")
    return folder


def _decided(work: Path) -> Dict[int, dict]:
    path = work / REPORT
    if not path.is_file():
        return {}
    return {r["iteration"]: r for r in _read(path)["iteration_history"] if r["iteration"] > 0}


# ---------------------------------------------------------------------------
# validate
# ---------------------------------------------------------------------------

def _sweep_point(task) -> dict:
    work, paths, K, n = task
    report = validate_network_silent(str(work), K=K, n=n, paths=paths, variant=VARIANT)
    # only the rows travel back from a worker process
    return {"error": report["error"]} if "error" in report else {
        "detailed_results": report["detailed_results"]}


def sweep(work: Path, iteration: int, ref: Reference, workers: int = DEFAULT_WORKERS):
    """(K, n, rows) over SWEEP_K x SWEEP_N, chosen on the fixed set's tests whose trait
    changed (unscored = wrong); the first grid point wins a tie. One run of a five-trait merge
    takes ~10 s, so the 24 grid points run in parallel to stay inside the agent's command
    time limit."""
    paths = best_model.iteration_paths(work, iteration)
    grid = [(K, n) for K in SWEEP_K for n in SWEEP_N]
    tasks = [(work, paths, K, n) for K, n in grid]
    if workers > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            reports = list(pool.map(_sweep_point, tasks))
    else:
        reports = [_sweep_point(t) for t in tasks]
    best = None
    for (K, n), report in zip(grid, reports):
        if "error" in report:
            raise RepairError(f"iteration_{iteration} at K={K}, n={n}: {report['error']}")
        right = ref.selected_right(rows_by_id(report))
        if best is None or right > best[0]:
            best = (right, K, n, report)
    return best[1], best[2], best[3]


def validate(work, iteration: int, workers: int = DEFAULT_WORKERS) -> dict:
    """Sweep K and n for iteration N on the fixed set, write its ODE results and compare them
    with iteration 0 scored the same way."""
    work = require_work_folder(work)
    folder = _check_iteration(work, iteration)
    if iteration in _decided(work):
        raise RepairError(f"iteration {iteration} was already decided; re-scoring it would "
                          f"leave the recorded decision without its results")
    ref = Reference.load(work, workers)
    K, n, _ = sweep(work, iteration, ref, workers)
    # the full report builder prints its own long summary; the agent reads only ours
    with contextlib.redirect_stdout(io.StringIO()):
        report = validate_network(str(work), K=K, n=n,
                                  paths=best_model.iteration_paths(work, iteration),
                                  variant=VARIANT)
    if "error" in report:
        raise RepairError(f"iteration_{iteration} at K={K}, n={n}: {report['error']}")
    # what these results scored: decide refuses them once a snapshot has changed since
    report["snapshot_sha256"] = snapshot_sums(work, iteration)
    _write(folder / RESULTS, report)
    cmp = ref.compare(ref.rows0, rows_by_id(report))
    return {"K": K, "n": n, "fit_changed_by_trait": cmp["fits"],
            "targets_put_right": len(cmp["put_right"]),
            "shown_newly_wrong": len(cmp["newly_wrong"]),
            "put_right_ids": cmp["put_right"], "newly_wrong_ids": cmp["newly_wrong"],
            "targets_right_at_iteration_0": ref.already_right,
            "reference_K": ref.K, "reference_n": ref.n,
            "selection_tests": len(ref.selection), "targets": len(ref.targets)}


def _validate_lines(iteration: int, out: dict) -> List[str]:
    lines = [f"iteration {iteration}: K={out['K']}, n={out['n']} (swept on "
             f"{out['selection_tests']} fixed-set tests whose trait changed); results in "
             f"refinement/iteration_{iteration}/{RESULTS}; compared with iteration 0 "
             f"(same sweep: K={out['reference_K']}, n={out['reference_n']}):"]
    lines += _fit_lines(out["fit_changed_by_trait"])
    lines.append(f"  merge-broken shown tests put right: {out['targets_put_right']} of "
                 f"{out['targets']}" + (f": {_ids(out['put_right_ids'])}"
                                        if out["put_right_ids"] else ""))
    lines.append(f"  fixed-set tests newly wrong: {out['shown_newly_wrong']}"
                 + (f": {_ids(out['newly_wrong_ids'])}" if out["newly_wrong_ids"] else ""))
    if out["targets_right_at_iteration_0"]:
        lines.append(f"  targets already right at iteration 0 (not counted as put right): "
                     f"{_ids(out['targets_right_at_iteration_0'])}")
    return lines[:15]


# ---------------------------------------------------------------------------
# snapshots: the declared fixes must explain every change (Ruling V)
# ---------------------------------------------------------------------------

SNAPSHOT_KINDS = ("network", "algebraic_equations", "reconciled")


def _raw_snapshots(paths) -> Tuple[dict, dict, dict]:
    """The three model files as stored (short keys), for replaying fixes on them."""
    out = []
    for path, kind in zip((paths.network, paths.equations, paths.tests), SNAPSHOT_KINDS):
        try:
            out.append(light_io.read_raw(str(path), kind))
        except (OSError, ValueError) as exc:
            raise RepairError(f"cannot read {path}: {exc}")
    return tuple(out)


def _model_of(net: dict, eqs: dict, tests: dict) -> dict:
    """Stored snapshots as comparable values (long keys): each node's type and source
    networks (``in``), each edge's sign and source networks (``from``: a later node split
    re-points by them, so an edit to them is a change), each equation's type, inputs and
    source flag, and the tests."""
    net, eqs, tests = (light_io._expand(copy.deepcopy(d), kind)
                       for d, kind in zip((net, eqs, tests), SNAPSHOT_KINDS))
    return {"nodes": {x["id"]: {"type": x.get("type"), "in": tuple(sorted(set(x.get("in") or [])))}
                      for x in net["nodes"]},
            # the edge ID keys its evidence judgement, so a renamed ID is a change too
            "edges": {(e["source"], e["target"]): {"sign": 1 if e.get("sign", 1) >= 0 else -1,
                                                   "edge_id": e.get("edge_id"),
                                                   "from": _from_records(e)}
                      for e in net["edges"]},
            "inputs": {e["node"]: {"type": light_io.normalise_node_type(e.get("type")),
                                   "activators": set(e.get("activators") or []),
                                   "inhibitors": set(e.get("inhibitors") or []),
                                   # the log-linear ODE reads the exogenous lists too
                                   "exogenous_positive": set(e.get("exogenous_positive") or []),
                                   "exogenous_negative": set(e.get("exogenous_negative") or []),
                                   "is_source": bool(e.get("is_source"))}
                       for e in eqs["equations"]},
            "tests": {t["test_id"]: t for t in tests["perturbations"]}}


def _model(work: Path, n: int) -> dict:
    """Iteration N's three snapshots as sets: nodes, signed edges, equation inputs, tests."""
    return _model_of(*_raw_snapshots(best_model.iteration_paths(work, n)))


# A declared encoding fix may change its test's encoding (flags included: encoding_checklist
# recomputes them there), never its label or the trait and network it belongs to; any field of
# any other test, flags too, is compared.
LABEL_FIELDS = ("test_id", "expected_direction", "original_expected_direction",
                "phenotype_node", "source_run")


class ReplayError(RepairError):
    """The declared fixes cannot be replayed on the snapshots (a fix names an edge, node,
    equation or test that is not there, or a split cannot tell which network a record is in)."""


# Stored files use short keys; a hand-edited snapshot may use the long ones (light_io reads
# both). Each pair is (short, long).
_S, _T, _X, _EID = ("s", "source"), ("t", "target"), ("x", "sign"), ("eid", "edge_id")
_N, _A, _INH, _F = ("n", "node"), ("a", "activators"), ("inh", "inhibitors"), ("f", "formula")
_TID = ("id", "test_id")
_SRC = ("src", "is_source")
# test fields that name nodes: one name, a list of names, or dicts keyed by node
_TEST_NODE_STR = (("g", "gene"),)
_TEST_NODE_LIST = (("ng", "network_gene"),)
_TEST_NODE_DICT = (("m", "gene_modifiers"), ("exo", "exogenous_supply"),
                   ("bm", "baseline_modifiers"), ("be", "baseline_exogenous"))


def _key(rec: dict, pair: Tuple[str, str]) -> str:
    short, long = pair
    return long if long in rec and short not in rec else short


def _get(rec: dict, pair: Tuple[str, str], default=None):
    return rec.get(_key(rec, pair), default)


def _sign_of(value) -> int:
    return 1 if (value if value is not None else 1) >= 0 else -1


def _from_records(edge: dict) -> Tuple[Tuple[str, str], ...]:
    """An edge's source records as sorted (network, that network's edge ID) pairs."""
    return tuple(sorted((str(f.get("net")), str(f.get("eid")))
                        for f in edge.get("from") or [] if isinstance(f, dict)))


def _edge_nets(edge: dict) -> List[str]:
    """The source networks an edge came from (its ``from`` records), in order."""
    return list(dict.fromkeys(f.get("net") for f in edge.get("from") or []
                              if isinstance(f, dict) and f.get("net")))


class _Replay:
    """The declared fixes applied in order to stored snapshots (one definition: decide's diff
    and apply both use it). ``networks`` maps each source network's abbreviation to its run
    (name_map.json); ``encodings`` maps a test ID to its record after an encoding fix, or is
    None (decide compares only the label of such a test)."""

    def __init__(self, net: dict, eqs: dict, tests: dict, networks: Dict[str, str],
                 encodings: Optional[Dict[str, dict]] = None):
        self.net, self.eqs, self.tests = (copy.deepcopy(d) for d in (net, eqs, tests))
        self.run_abbr = {run: abbr for abbr, run in networks.items()}
        self.encodings = encodings
        self.test_meta = self.tests.get("metadata", {})
        # edges the fixes add: the replay names them (R001, ...), the agent may name them
        # otherwise, so their ID is compared only once they are in a base iteration
        self.added: Set[Tuple[str, str]] = set()

    # --- lookups --------------------------------------------------------------------
    def _nodes(self) -> List[dict]:
        return self.net.setdefault("nodes", [])

    def _edges(self) -> List[dict]:
        return self.net.setdefault("edges", [])

    def _edge(self, s: str, t: str) -> Optional[dict]:
        return next((e for e in self._edges() if (_get(e, _S), _get(e, _T)) == (s, t)), None)

    def _equation(self, node: str) -> dict:
        eq = next((q for q in self.eqs.get("equations", []) if _get(q, _N) == node), None)
        if eq is None:
            raise ReplayError(f"no equation of {node}")
        return eq

    def _inputs(self, eq: dict) -> Tuple[List[str], List[str]]:
        return (eq.setdefault(_key(eq, _A), []), eq.setdefault(_key(eq, _INH), []))

    def _set_inputs(self, eq: dict, act: List[str], inh: List[str]) -> None:
        """New inputs, formula and source flag of an equation the fixes touched. A node is a
        source iff it has no activators or inhibitors (as merge_networks derives it), so a
        removal can make a source and an addition can end one (Ruling AD)."""
        eq[_key(eq, _A)], eq[_key(eq, _INH)] = act, inh
        eq[_key(eq, _F)] = merge_networks.format_algebraic(_get(eq, _N), act, inh)
        source = not (act or inh)
        eq[_key(eq, _SRC)] = source
        node = next((n for n in self._nodes() if n.get("id") == _get(eq, _N)), None)
        if node is not None and _key(node, _SRC) in node:
            node[_key(node, _SRC)] = source

    # --- edge fixes -----------------------------------------------------------------
    def _wire(self, s: str, t: str, sign: int) -> None:
        """s becomes an activator (sign 1) or an inhibitor (-1) of t, and nothing else."""
        eq = self._equation(t)
        act, inh = self._inputs(eq)
        act, inh = [x for x in act if x != s], [x for x in inh if x != s]
        (act if sign > 0 else inh).append(s)
        self._set_inputs(eq, act, inh)

    def add_edge(self, fix: dict) -> None:
        s, t, sign = fix.get("source"), fix.get("target"), _sign_of(fix.get("sign"))
        ids = {n.get("id") for n in self._nodes()}
        missing = [x for x in (s, t) if x not in ids]
        if missing:
            raise ReplayError(f"{', '.join(missing)} is not a node")
        if self._edge(s, t) is not None:
            raise ReplayError(f"the network already has an edge {s} -> {t}")
        taken = {_get(e, _EID) for e in self._edges()}
        eid = next(f"R{i:03d}" for i in range(1, len(taken) + 2) if f"R{i:03d}" not in taken)
        doi = fix.get("doi") or ""
        # no source network supplied it: "from" stays empty, and the repair's fix records why
        self._edges().append({"eid": eid, "s": s, "t": t, "x": sign, "d": doi,
                              "dois": [doi] if doi else [], "from": []})
        self.added.add((s, t))
        self._wire(s, t, sign)

    def resign_edge(self, fix: dict) -> None:
        s, t, sign = fix.get("source"), fix.get("target"), _sign_of(fix.get("sign"))
        edge = self._edge(s, t)
        if edge is None:
            raise ReplayError(f"no edge {s} -> {t}")
        edge[_key(edge, _X)] = sign
        self._wire(s, t, sign)

    def remove_edge(self, fix: dict) -> None:
        s, t = fix.get("source"), fix.get("target")
        edge = self._edge(s, t)
        if edge is None:
            raise ReplayError(f"no edge {s} -> {t}")
        self._edges().remove(edge)
        eq = self._equation(t)
        act, inh = self._inputs(eq)
        self._set_inputs(eq, [x for x in act if x != s], [x for x in inh if x != s])

    # --- node split (Ruling AA) -----------------------------------------------------
    def split(self, fix: dict) -> None:
        """The joined node becomes one node per source network. Every edge on it is re-pointed
        by its ``from`` networks (an edge listed for several is duplicated onto each network's
        node, sign kept); equations follow their edges; every test naming it is re-pointed by
        its own source network."""
        node, into = fix.get("split_node"), dict(fix.get("split_into") or {})
        rec = next((n for n in self._nodes() if n.get("id") == node), None)
        if rec is None:
            raise ReplayError(f"no node {node}")
        if light_io.normalise_node_type(rec.get("ty", rec.get("type"))) == PHENOTYPE:
            # tests and metadata name a trait by its ID; a split trait would leave them stale
            raise ReplayError(f"{node} is a trait node, which is never split")
        at = self._nodes().index(rec)
        self._nodes()[at:at + 1] = [{**copy.deepcopy(rec), "id": new, "in": [abbr]}
                                    for abbr, new in into.items()]
        # edges
        moved: Dict[Tuple[str, str], List[Tuple[str, str]]] = {}   # old (s, t) -> new keys
        edges = []
        for e in self._edges():
            s, t = _get(e, _S), _get(e, _T)
            if node not in (s, t):
                edges.append(e)
                continue
            nets = _edge_nets(e)
            if not nets:
                raise ReplayError(f"edge {s} -> {t} names {node} but no source network: an "
                                  f"edge the repair adds must name the post-split IDs")
            unknown = [a for a in nets if a not in into]
            if unknown:
                raise ReplayError(f"edge {s} -> {t} comes from {', '.join(unknown)}, which "
                                  f"split_into does not name")
            for abbr in nets:
                new = into[abbr]
                copy_e = copy.deepcopy(e)
                copy_e[_key(e, _S)] = new if s == node else s
                copy_e[_key(e, _T)] = new if t == node else t
                copy_e["from"] = [f for f in e["from"] if f.get("net") == abbr]
                if len(nets) > 1:
                    copy_e[_key(e, _EID)] = f"{_get(e, _EID)}_{abbr}"
                edges.append(copy_e)
                moved.setdefault((s, t), []).append(
                    (_get(copy_e, _S), _get(copy_e, _T)))
        self.net["edges"] = edges
        self._split_equations(node, into, moved)
        self._split_tests(node, into)

    def _split_equations(self, node: str, into: Dict[str, str],
                         moved: Dict[Tuple[str, str], List[Tuple[str, str]]]) -> None:
        """Each input of an equation names its edge; the edge's re-pointed copies say which
        node(s) the input becomes. An input without an edge cannot be placed and is refused."""
        def sources(s: str, t: str, new_t: Optional[str] = None) -> List[str]:
            if (s, t) not in moved:
                raise ReplayError(f"{s} is an input of {t} with no edge {s} -> {t}, so the "
                                  f"split cannot tell which network it belongs to")
            return [ns for ns, nt in moved[(s, t)] if new_t is None or nt == new_t]

        rows = []
        for eq in self.eqs.get("equations", []):
            for key in ("exogenous_positive", "exogenous_negative"):
                if node in (eq.get(key) or []):
                    raise ReplayError(f"{node} is in the {key} list of {_get(eq, _N)}; the "
                                      f"split cannot tell which network it belongs to")
            target = _get(eq, _N)
            act, inh = self._inputs(eq)
            if target == node:
                for abbr, new in into.items():
                    copy_q = copy.deepcopy(eq)
                    copy_q[_key(eq, _N)] = new
                    pick = lambda xs: [ns for s in xs for ns in sources(s, node, new)]
                    self._set_inputs(copy_q, pick(act), pick(inh))
                    rows.append(copy_q)
                continue
            if node in act or node in inh:
                swap = lambda xs: [ns for s in xs
                                   for ns in (sources(s, target) if s == node else [s])]
                self._set_inputs(eq, swap(act), swap(inh))
            rows.append(eq)
        self.eqs["equations"] = rows

    def _split_tests(self, node: str, into: Dict[str, str]) -> None:
        for test in self.tests.get("perturbations", []):
            if not self._names(test, node):
                continue
            tid, run = _get(test, _TID), test.get("source_run")
            abbr = self.run_abbr.get(run)
            if abbr is None or not str(tid).startswith(f"{abbr}_"):
                raise ReplayError(f"test {tid} names {node} but its source network is unclear "
                                  f"(source_run {run!r})")
            if abbr not in into:
                raise ReplayError(f"test {tid} names {node}, which {abbr} did not have")
            self._rename_in_test(test, node, into[abbr])

    @staticmethod
    def _names(test: dict, node: str) -> bool:
        return (any(_get(test, p) == node for p in _TEST_NODE_STR)
                or any(node in (_get(test, p) or []) for p in _TEST_NODE_LIST + _TEST_NODE_DICT))

    @staticmethod
    def _rename_in_test(test: dict, old: str, new: str) -> None:
        for p in _TEST_NODE_STR:
            if _get(test, p) == old:
                test[_key(test, p)] = new
        for p in _TEST_NODE_LIST:
            if isinstance(_get(test, p), list):
                test[_key(test, p)] = [new if g == old else g for g in _get(test, p)]
        for p in _TEST_NODE_DICT:
            if isinstance(_get(test, p), dict):
                test[_key(test, p)] = {(new if g == old else g): v
                                       for g, v in _get(test, p).items()}

    # --- encoding -------------------------------------------------------------------
    def _label(self, rec: dict) -> dict:
        row = light_io._expand({"metadata": self.test_meta, "perturbations": [copy.deepcopy(rec)]},
                               "reconciled")["perturbations"][0]
        return {k: row.get(k) for k in LABEL_FIELDS}

    def encode(self, fix: dict) -> None:
        """The test's record becomes the kept iteration's record of it (the fix names the test;
        its new encoding is in that iteration's tests snapshot). Its label must not change."""
        if self.encodings is None:
            return
        tid = fix.get("test_id")
        rows = self.tests.get("perturbations", [])
        at = next((i for i, t in enumerate(rows) if _get(t, _TID) == tid), None)
        if at is None:
            raise ReplayError(f"no test {tid}")
        new = self.encodings.get(tid)
        if new is None:
            raise ReplayError(f"the kept iteration's tests snapshot has no test {tid}")
        before, after = self._label(rows[at]), self._label(new)
        changed = [k for k in LABEL_FIELDS if before[k] != after[k]]
        if changed:
            raise ReplayError(f"test {tid}: an encoding fix may not change {', '.join(changed)}")
        rows[at] = copy.deepcopy(new)

    def apply(self, fixes: List[dict]) -> "_Replay":
        steps = {"edge_addition": self.add_edge, "sign_change": self.resign_edge,
                 "edge_removal": self.remove_edge, "node_split": self.split,
                 "perturbation_encoding": self.encode}
        for i, fix in enumerate(fixes, 1):
            step = steps.get(fix.get("action"))
            if step is None:
                raise ReplayError(f"{_fix_name(i, fix)}: cannot be replayed")
            try:
                step(fix)
            except ReplayError as exc:
                raise ReplayError(f"{_fix_name(i, fix)}: {exc}")
        return self


def replay_snapshots(net: dict, eqs: dict, tests: dict, fixes: List[dict],
                     networks: Dict[str, str], encodings: Optional[Dict[str, dict]] = None
                     ) -> Tuple[dict, dict, dict]:
    """Stored network, equations and tests with the declared fixes applied in order (copies;
    the inputs are not changed). Raises ReplayError when a fix cannot be replayed."""
    r = _Replay(net, eqs, tests, networks, encodings).apply(fixes)
    return r.net, r.eqs, r.tests


def _networks(folder: Path) -> Dict[str, str]:
    networks = _read(folder / "data" / "name_map.json").get("networks")
    if not isinstance(networks, dict):
        raise RepairError(f"{folder / 'data' / 'name_map.json'} has no networks")
    return networks


def _encoded(fixes: List[dict]) -> Set[str]:
    return {f["test_id"] for f in fixes
            if f.get("action") == "perturbation_encoding" and f.get("test_id")}


def undeclared_changes(work: Path, base: int, iteration: int, fixes: List[dict],
                       networks: Optional[Dict[str, str]] = None) -> List[str]:
    """Differences between iteration N's snapshots and the best-so-far iteration's snapshots
    with the declared fixes replayed (replay_snapshots, as apply replays them; a node split
    re-points edges, equations and tests exactly). An encoding fix may change its test's
    encoding but not its label."""
    try:
        replayed = _Replay(*_raw_snapshots(best_model.iteration_paths(work, base)),
                           networks if networks is not None else _networks(work)).apply(fixes)
        expected = _model_of(replayed.net, replayed.eqs, replayed.tests)
    except ReplayError as exc:
        return [f"the declared fixes cannot be replayed on iteration {base}: {exc}"]
    actual = _model(work, iteration)
    encoded = _encoded(fixes)
    out = []
    for node in sorted(set(actual["nodes"]) - set(expected["nodes"])):
        out.append(f"node {node} added")
    for node in sorted(set(expected["nodes"]) - set(actual["nodes"])):
        out.append(f"node {node} removed")
    for node in sorted(set(expected["nodes"]) & set(actual["nodes"])):
        e, a = expected["nodes"][node], actual["nodes"][node]
        changed = [f for f in e if e[f] != a[f]]
        if changed:
            out.append(f"node {node} changed ({', '.join(changed)})")
    for key in sorted(set(expected["edges"]) | set(actual["edges"])):
        s, t = key
        if key not in expected["edges"]:
            out.append(f"edge {s} -> {t}: in the snapshot, not in the fixes' result")
        elif key not in actual["edges"]:
            out.append(f"edge {s} -> {t}: in the fixes' result, not in the snapshot")
        else:
            e, a = expected["edges"][key], actual["edges"][key]
            if e["sign"] != a["sign"]:
                out.append(f"edge {s} -> {t}: sign differs from the fixes' result")
            if e["edge_id"] != a["edge_id"] and key not in replayed.added:
                out.append(f"edge {s} -> {t}: edge ID {a['edge_id']} differs from the fixes' "
                           f"result ({e['edge_id']})")
            if e["from"] != a["from"]:
                out.append(f"edge {s} -> {t}: source networks (from) differ from the fixes' "
                           f"result ({', '.join(f'{n}:{i}' for n, i in e['from']) or 'none'} expected)")
    for node in sorted(set(actual["inputs"]) - set(expected["inputs"])):
        out.append(f"equation of {node}: in the snapshot, not in the fixes' result")
    for node in sorted(set(expected["inputs"]) - set(actual["inputs"])):
        out.append(f"equation of {node}: in the fixes' result, not in the snapshot")
    for node in sorted(set(expected["inputs"]) & set(actual["inputs"])):
        e, a = expected["inputs"][node], actual["inputs"][node]
        changed = [f for f in e if e[f] != a[f]]
        if changed:
            out.append(f"equation of {node} changed ({', '.join(changed)})")
    for tid in sorted(set(actual["tests"]) - set(expected["tests"])):
        out.append(f"test {tid} added")
    for tid in sorted(set(expected["tests"]) - set(actual["tests"])):
        out.append(f"test {tid} removed")
    for tid in sorted(set(expected["tests"]) & set(actual["tests"])):
        a, b = expected["tests"][tid], actual["tests"][tid]
        keys = LABEL_FIELDS if tid in encoded else sorted(set(a) | set(b))
        changed = [k for k in keys if a.get(k) != b.get(k)]
        if changed:
            out.append(f"test {tid} field {', '.join(changed)} changed")
    return out


# ---------------------------------------------------------------------------
# allowed fixes (decide now, apply later: one definition)
# ---------------------------------------------------------------------------

ALLOWED_ACTIONS = ("edge_addition", "edge_removal", "sign_change", "node_split",
                   "perturbation_encoding")
REMOVAL_REASONS = ("unconfirmed_evidence", "redundant_shortcut")
PHENOTYPE = "PHENOTYPE"           # node type as light_io expands it


def _schema_errors(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())[:300]


def _fix_name(i: int, fix: dict) -> str:
    action = fix.get("action") or "no action"
    if fix.get("source") or fix.get("target"):
        what = f" {fix.get('source', '')} -> {fix.get('target', '')}"
    elif fix.get("split_node"):
        what = f" {fix['split_node']}"
    elif fix.get("test_id"):
        what = f" {fix['test_id']}"
    else:
        what = ""
    return f"fix {i} ({action}{what})"


class _FixContext:
    """What the allowed-fix rules read: the network the fixes start from (``base``), the
    iteration's own network (routes), evidence, name-sync decisions and, computed here and
    never read from a file the agent could write, the redundant shortcuts of the merged
    network.

    With ``trusted`` (the merged folder; apply passes it, Ruling AE) the name-sync decisions
    and the judgement of every edge the merged evidence has are read from there, not from the
    agent-writable work copy. Only the evidence rows the repair added (an edge ID the merged
    evidence lacks) come from the work folder. Redundant-shortcut eligibility is then computed
    on the merged folder too (Ruling AF)."""

    def __init__(self, work: Path, base: int, iteration: Optional[int],
                 trusted: Optional[Path] = None):
        self.work, self.trusted = work, trusted
        net = _load(best_model.iteration_paths(work, base).network)
        self.node_type = {n["id"]: n.get("type") for n in net["nodes"]}
        self.node_in = {n["id"]: list(n.get("in", [])) for n in net["nodes"]}
        self.edges = {(e["source"], e["target"]): e for e in net["edges"]}
        own = net if iteration is None else _load(best_model.iteration_paths(work, iteration).network)
        self.route_sign = {(e["source"], e["target"]): (1 if e.get("sign", 1) >= 0 else -1)
                           for e in own["edges"]}
        evidence = _read(work / "data" / "evidence.json").get("edges", [])
        if trusted is not None:
            merged_rows = _read(Path(trusted) / "data" / "evidence.json").get("edges", [])
            known = {e.get("eid") for e in merged_rows}
            evidence = merged_rows + [e for e in evidence if e.get("eid") not in known]
        self.judgement = {e.get("eid"): e.get("judgement", "") for e in evidence}
        self.status = {e.get("eid"): evidence_status(e) for e in evidence}
        # rows the evidence reader confirmed, by the claim it read (source, target, sign)
        self.confirmed = {(e.get("s"), e.get("t"), e.get("x")) for e in evidence
                          if evidence_confirmed(e)}
        name_map = _read(Path(trusted or work) / "data" / "name_map.json")
        self.cids = {d.get("cid") for d in name_map.get("decisions", [])}
        self.rename = name_map.get("rename", {})
        # trusted: the merged network's own edges, so a pre-existing edge's judgement is found
        # by its (source, target) there, never by an edge ID a work snapshot carries
        self.merged_eid: Optional[Dict[Tuple[str, str], str]] = None
        if trusted is not None:
            mnet = _load(Path(trusted) / "network" / "network.json")
            self.merged_eid = {(e["source"], e["target"]): e.get("edge_id")
                               for e in mnet["edges"]}
            self.merged_nodes = {n["id"] for n in mnet["nodes"]}
        self._eligible = None

    def split(self, fix: dict) -> None:
        """After an allowed split, later fixes see the networks' nodes in place of the joined
        one, and its edges re-pointed as the replay re-points them (each keeps its record, so
        its evidence judgement is still found by its edge ID)."""
        node, into = fix["split_node"], fix["split_into"]
        ty = self.node_type.pop(node)
        self.node_in.pop(node)
        for abbr, new in into.items():
            self.node_type[new], self.node_in[new] = ty, [abbr]
        edges = {}
        for (s, t), e in self.edges.items():
            if node not in (s, t):
                edges[(s, t)] = e
                continue
            for abbr in _edge_nets(e):
                if abbr in into:
                    new = into[abbr]
                    edges[(new if s == node else s, new if t == node else t)] = e
        self.edges = edges

    def _merged_node(self, node: str) -> str:
        """The merged network's node a (possibly post-split) node stands for: itself, or the
        node its network's original ID was renamed to (name_map.json)."""
        if node in self.merged_nodes:
            return node
        for abbr in self.node_in.get(node, []):
            renamed = self.rename.get(abbr, {}).get(node)
            if renamed:
                return renamed
        return node

    def _eid_of(self, s: str, t: str, edge: dict) -> Optional[str]:
        """The evidence row ID of edge s -> t. Trusted (apply): an edge the merged network has
        (split IDs mapped back) is the merged edge; only an edge the repair added is looked up
        by its own ID."""
        if self.merged_eid is not None:
            key = (self._merged_node(s), self._merged_node(t))
            if key in self.merged_eid:
                return self.merged_eid[key]
        return edge.get("edge_id")

    def judgement_of(self, s: str, t: str, edge: dict) -> str:
        """The evidence judgement of edge s -> t (rows looked up as ``_eid_of``)."""
        return self.judgement.get(self._eid_of(s, t, edge), "")

    def kegg_grounded(self, s: str, t: str, edge: dict) -> bool:
        """Is edge s -> t grounded by KEGG reactions (status ``database``)?"""
        return self.status.get(self._eid_of(s, t, edge), "") == DATABASE

    def eligible_shortcuts(self):
        """(s, t) of every shortcut the finder marks on a merge-broken test's route."""
        if self._eligible is None:
            import merge_diagnose                # imports this module; loaded only when needed
            # with trusted, from the merged folder's network, curated from and targets (AF)
            found = merge_diagnose.find_shortcuts(self.work, trusted=self.trusted)
            self._eligible = {(r["s"], r["t"]) for r in found
                              if r["marked"] and r["on_target_route"]}
        return self._eligible

    def is_trait(self, node: str) -> bool:
        return self.node_type.get(node) == PHENOTYPE

    def original_id(self, abbr: str, node: str) -> Optional[str]:
        """The ID ``node`` had in source network ``abbr`` (name_map.json rename); None when
        that is not one ID."""
        names = self.rename.get(abbr, {})
        found = {old for old, new in names.items() if new == node}
        if not found and node not in names:
            found = {node}                 # not renamed: the merged ID is the original
        return found.pop() if len(found) == 1 else None


def _evidence_issues(ctx: _FixContext, fix: dict) -> List[str]:
    """An added or re-signed edge needs a DOI and the evidence reader's confirmation of that
    claim in data/evidence.json (refinement rules 1, 2, 8)."""
    issues = []
    if not fix.get("doi"):
        issues.append("needs a doi")
    if fix.get("sign") not in (1, -1):
        issues.append("needs sign 1 or -1")
    elif (fix.get("source"), fix.get("target"), fix.get("sign")) not in ctx.confirmed:
        issues.append("the evidence reader has not confirmed this edge (no supported or partial "
                      "record, nor a KEGG-grounded one, for it in data/evidence.json)")
    return issues


def _addition_issues(ctx: _FixContext, fix: dict) -> List[str]:
    s, t = fix.get("source"), fix.get("target")
    issues = [f"{x} is not a node of the network (an addition never creates a node)"
              for x in (s, t) if x not in ctx.node_type]
    if (s, t) in ctx.edges:
        issues.append(f"the network already has an edge {s} -> {t}")
    if ctx.is_trait(s) and ctx.is_trait(t):
        issues.append("an edge between two trait nodes is not allowed in merge repair")
    return issues + _evidence_issues(ctx, fix)


def _route_issues(ctx: _FixContext, fix: dict, sign: int) -> List[str]:
    s, t, route = fix.get("source"), fix.get("target"), fix.get("route") or []
    if len(route) < 3 or route[0] != s or route[-1] != t or len(set(route)) != len(route):
        return ["needs route: the longer simple path from source to target"]
    steps = list(zip(route, route[1:]))
    absent = [f"{a} -> {b}" for a, b in steps if (a, b) not in ctx.route_sign]
    if absent:
        return [f"route is not a path of the iteration's network (no edge {', '.join(absent)})"]
    prod = 1
    for step in steps:
        prod *= ctx.route_sign[step]
    return [] if prod == sign else ["route has the opposite overall sign to the edge"]


def _removal_issues(ctx: _FixContext, fix: dict) -> List[str]:
    s, t = fix.get("source"), fix.get("target")
    edge = ctx.edges.get((s, t))
    if edge is None:
        return [f"no edge {s} -> {t} in the network"]
    reason = fix.get("removal_reason")
    if reason not in REMOVAL_REASONS:
        return [f"needs removal_reason {' or '.join(REMOVAL_REASONS)}"]
    if reason == "unconfirmed_evidence":
        j = ctx.judgement_of(s, t, edge)
        if j in JUDGEMENTS_GROUNDED:
            return [f"its evidence is confirmed (judgement {j}), so unconfirmed_evidence does "
                    f"not apply"]
        return (["it is grounded by KEGG reactions (status database), so unconfirmed_evidence "
                 "does not apply"] if ctx.kegg_grounded(s, t, edge) else [])
    if ctx.is_trait(t):
        return ["an edge into a trait node is never removed as a redundant shortcut"]
    issues = []
    if (s, t) not in ctx.eligible_shortcuts():
        issues.append("not a redundant shortcut the finder marks on a merge-broken test's route")
    sign = 1 if edge.get("sign", 1) >= 0 else -1
    return issues + _route_issues(ctx, fix, sign)


def _split_issues(ctx: _FixContext, fix: dict) -> List[str]:
    node, into = fix.get("split_node"), fix.get("split_into") or {}
    if node not in ctx.node_type:
        return [f"split_node {node!r} is not a node of the network"]
    if ctx.is_trait(node):
        return [f"{node} is a trait node; a trait node is never split"]
    nets = ctx.node_in[node]
    if len(nets) < 2:
        return [f"{node} came from one network only, so there is no join to split"]
    issues = []
    if set(into) != set(nets):
        issues.append(f"split_into must name exactly the networks {node} came from "
                      f"({', '.join(sorted(nets))})")
    for abbr in sorted(set(into) & set(nets)):
        original = ctx.original_id(abbr, node)
        if original is None:
            issues.append(f"name_map.json gives no single original ID of {node} in {abbr}")
        elif into[abbr] != original:
            issues.append(f"split_into[{abbr}] must be {abbr}'s original ID {original}")
    values = list(into.values())
    if len(set(values)) != len(values):
        issues.append("the networks' nodes must have different IDs to be split")
    taken = sorted(v for v in set(values) if v != node and v in ctx.node_type)
    if taken:
        issues.append(f"split_into reuses existing node {', '.join(taken)}")
    return issues


def check_fixes(work, fixes: List[dict], base: int = 0,
                iteration: Optional[int] = None, trusted: Optional[Path] = None) -> List[str]:
    """Problems with the fixes (one line per disallowed fix, naming it); empty = all allowed.
    ``base`` is the iteration the fixes start from (the best so far), ``iteration`` the one
    holding them (its network carries a shortcut's route; default ``base``). The rules: the
    allowed actions only (no test relabels or exclusions); an added edge joins two existing
    nodes, is new, is not trait -> trait, and like a re-signed edge has a DOI and confirmed
    evidence; a removal is of unconfirmed evidence or a redundant shortcut the finder marks on
    a target's route, with its route a same-sign path of the iteration's network (never an
    edge into a trait); a node split maps each source network to its original ID of the
    node, never splits a trait node, and later fixes see the post-split IDs (an edge added
    before a split may not name the node it splits); an encoding fix names its test and cites
    the name-sync decision (cid) behind it. ``trusted``: the merged folder whose name map and
    edge judgements override the work copy's (apply; see _FixContext)."""
    ctx = _FixContext(Path(work), base, iteration, trusted)
    problems = []
    # nodes a later fix splits: an edge added before the split may not name one, since the
    # split re-points edges by their source networks and an added edge has none
    split_later = [{f.get("split_node") for f in fixes[i + 1:]
                    if isinstance(f, dict) and f.get("action") == "node_split"}
                   for i in range(len(fixes))]
    for i, fix in enumerate(fixes, 1):
        if not isinstance(fix, dict):
            problems.append(f"fix {i}: not a fix record")
            continue
        try:
            FixApplied.model_validate(fix)
            issues = []
        except ValidationError as exc:
            issues = [f"does not match the fix schema: {_schema_errors(exc)}"]
        action = fix.get("action")
        if action not in ALLOWED_ACTIONS:
            issues.append(f"{action} is not allowed in merge repair "
                          f"(allowed: {', '.join(ALLOWED_ACTIONS)})")
        elif action == "edge_addition":
            issues += _addition_issues(ctx, fix)
            later = sorted(split_later[i - 1] & {fix.get("source"), fix.get("target")})
            if later:
                issues.append(f"{', '.join(later)} is split by a later fix; add the edge after "
                              f"the split, naming the post-split ID")
        elif action == "sign_change":
            if (fix.get("source"), fix.get("target")) not in ctx.edges:
                issues.append(f"no edge {fix.get('source')} -> {fix.get('target')} in the network")
            issues += _evidence_issues(ctx, fix)
        elif action == "edge_removal":
            issues += _removal_issues(ctx, fix)
        elif action == "node_split":
            split_issues = _split_issues(ctx, fix)
            issues += split_issues
            if not split_issues:
                ctx.split(fix)
        elif action == "perturbation_encoding":
            cid = fix.get("name_sync_cid")
            if not fix.get("test_id"):
                issues.append("needs test_id: the test whose encoding changes")
            if not cid:
                issues.append("needs name_sync_cid: the name-sync decision that caused it")
            elif cid not in ctx.cids:
                issues.append(f"name_sync_cid {cid} is not a decision in data/name_map.json")
        if issues:
            problems.append(f"{_fix_name(i, fix)}: " + "; ".join(issues))
    return problems


# ---------------------------------------------------------------------------
# decide
# ---------------------------------------------------------------------------

def _record(work: Path, n: int, ref: Reference, rows: Dict[str, dict], description: str,
            fixes: List[dict]) -> dict:
    return {"iteration": n, "description": description,
            "algebraic_accuracy": None, "ode_accuracy": ref.fit(rows), "rwr_accuracy": None,
            "failures": [t for t in ref.fixed if not ref.right(rows, t)],
            "fixes_applied": len(fixes),
            "edges_added": sum(f.get("action") == "edge_addition" for f in fixes),
            "edges_removed": sum(f.get("action") == "edge_removal" for f in fixes)}


def _best_block(work: Path, n: int, fit: float) -> dict:
    net = _read(best_model.iteration_paths(work, n).network)
    return {"location": f"refinement/iteration_{n}/", "algebraic_accuracy": None,
            "ode_accuracy": fit, "rwr_accuracy": None,
            "total_nodes": len(net.get("nodes", [])), "total_edges": len(net.get("edges", []))}


def _new_report(work: Path, ref: Reference) -> dict:
    meta = _read(work / "network" / "network.json").get("metadata", {})
    traits = meta.get("phenotype_nodes") or [meta.get("phenotype_node", "")]
    return {"metadata": {"flash_p_version": flashp_version.get_version(),
                         "phenotype": ", ".join(traits), "species": meta.get("species", ""),
                         "created": datetime.datetime.now().isoformat(timespec="seconds"),
                         "merge_repair": True, "iterations_run": 0, "best_iteration": 0},
            "iteration_history": [_record(work, 0, ref, ref.rows0,
                                          "merged baseline (iteration 0 of the work folder)", [])],
            "fixes_applied": [], "best_model": _best_block(work, 0, ref.fit(ref.rows0))}


def _outcome(cmp: dict, best: int) -> Tuple[bool, str]:
    put, wrong = len(cmp["put_right"]), len(cmp["newly_wrong"])
    margin = put - wrong
    text = (f"against iteration {best}: puts right {put} merge-broken shown tests, newly wrong "
            f"{wrong} (margin {margin} {'>=' if margin >= KEEP_MARGIN else '<'} {KEEP_MARGIN})")
    falls = [f"{tr} {cmp['fits'][tr]['before']} -> {cmp['fits'][tr]['after']}"
             for tr in cmp["falls"]]
    if falls:
        text += "; changed fit falls for " + ", ".join(falls)
    else:
        text += "; no trait's changed fit falls"
    return margin >= KEEP_MARGIN and not falls, text


def decide(work, iteration: int) -> dict:
    """Keep or revert iteration N against the best iteration so far, record the decision in
    iteration_N/fixes_applied.json and refinement/refinement_report.json."""
    work = require_work_folder(work)
    folder = _check_iteration(work, iteration)
    fixes_path = folder / "fixes_applied.json"
    if not fixes_path.is_file():
        raise RepairError(f"{fixes_path} is missing")
    fixes_doc = _read(fixes_path)
    fixes = fixes_doc.get("fixes") if isinstance(fixes_doc, dict) else None
    if not isinstance(fixes, list):
        raise RepairError(f"{fixes_path} has no fixes list")
    # a record the report schema cannot hold is a format error to correct, not a decision
    parsed = []
    for i, fix in enumerate(fixes, 1):
        try:
            parsed.append(FixApplied.model_validate(fix).model_dump())
        except ValidationError as exc:
            raise RepairError(f"{_fix_name(i, fix if isinstance(fix, dict) else {})} in "
                              f"{fixes_path.name} does not match the fix schema: "
                              f"{_schema_errors(exc)}; correct it and run decide again")
    capped = _fix_cap(len(fixes))
    if capped:
        raise RepairError(f"{fixes_path} has {capped}; correct it and run decide again")
    decided = _decided(work)
    if iteration in decided:
        raise RepairError(f"iteration {iteration} was already decided")
    pending = [k for k in best_model.iteration_numbers(work)
               if 0 < k < iteration and k not in decided]
    if pending:
        raise RepairError(f"decide iteration {pending[0]} first")
    ref = Reference.load(work)
    report = _read(work / REPORT) if (work / REPORT).is_file() else _new_report(work, ref)
    best = report["metadata"]["best_iteration"]
    base_rows = rows_of(work, ref, best)
    new_report = iteration_results(work, iteration)
    scored, now = new_report.get("snapshot_sha256"), snapshot_sums(work, iteration)
    if not isinstance(scored, dict):
        raise RepairError(f"iteration_{iteration}/{RESULTS} does not say which snapshots it "
                          f"scored; run merge_repair.py validate {work} {iteration} again")
    changed = [name for name in now if scored.get(name) != now[name]]
    if changed:
        raise RepairError(f"{', '.join(changed)} changed after validate scored iteration "
                          f"{iteration}; run merge_repair.py validate {work} {iteration} again")
    new_rows = rows_by_id(new_report)

    problems = check_fixes(work, fixes, base=best, iteration=iteration)
    undeclared = undeclared_changes(work, best, iteration, fixes)
    cmp = ref.compare(base_rows, new_rows)
    kept, outcome = _outcome(cmp, best)
    refusals = []
    if problems:
        refusals.append("disallowed " + "; ".join(problems))
    if undeclared:
        refusals.append(f"undeclared snapshot changes against iteration {best} with the "
                        f"declared fixes applied: {_ids(undeclared, 5)}")
    if refusals:
        kept = False
        reason = "reverted: " + "; ".join(refusals) + "; outcome " + outcome
    else:
        reason = ("kept: " if kept else "reverted: ") + outcome

    params = new_report.get("parameters") or {}
    fixes_doc["results"] = {
        "kept": kept, "reason": reason, "compared_with_iteration": best,
        "ode_fit": ref.fit(new_rows), "ode_fit_compared": ref.fit(base_rows),
        "fit_changed_by_trait": cmp["fits"], "targets_put_right": cmp["put_right"],
        "shown_newly_wrong": cmp["newly_wrong"],
        "targets_right_at_iteration_0": ref.already_right,
        "disallowed_fixes": problems, "undeclared_changes": undeclared,
        "K": params.get("K"), "n": params.get("n")}
    new_best = iteration if kept else best
    report["iteration_history"].append(_record(
        work, iteration, ref, new_rows, ("kept" if kept else "reverted") + f" ({len(fixes)} fixes)",
        fixes))
    report["fixes_applied"] += parsed
    report["metadata"]["iterations_run"] = len(decided) + 1
    report["metadata"]["best_iteration"] = new_best
    best_fit = ref.fit(new_rows) if kept else ref.fit(base_rows)
    report["best_model"] = _best_block(work, new_best, best_fit)
    try:
        RefinementReportFile.model_validate(report)
    except ValidationError as exc:
        raise RepairError(f"refinement_report.json would not match its schema: {exc}")
    _write(fixes_path, fixes_doc)
    _write(work / REPORT, report)
    return {"kept": kept, "reason": reason}


def _next_step(work: Path, iteration: int) -> str:
    reverts = 0
    for k in sorted(_decided(work), reverse=True):
        fixes = _read(best_model.iteration_dir(work, k) / "fixes_applied.json")
        if fixes["results"]["kept"]:
            break
        reverts += 1
    best = _read(work / REPORT)["metadata"]["best_iteration"]
    if iteration >= MAX_ITERATIONS or reverts >= MAX_CONSECUTIVE_REVERTS:
        return f"next: stop (best iteration {best})"
    return (f"next: iteration {iteration + 1} from iteration {best} "
            f"(snapshot_iteration.py {work} next --from {best})")


def _decide_lines(work: Path, iteration: int, out: dict) -> List[str]:
    results = _read(best_model.iteration_dir(work, iteration) / "fixes_applied.json")["results"]
    reason = out["reason"] if len(out["reason"]) <= 600 else out["reason"][:600] + " ..."
    lines = [f"iteration {iteration} {'kept' if out['kept'] else 'reverted'}", f"  {reason}"]
    lines += _fit_lines(results["fit_changed_by_trait"])
    if results["targets_put_right"]:
        lines.append(f"  put right: {_ids(results['targets_put_right'])}")
    if results["shown_newly_wrong"]:
        lines.append(f"  newly wrong: {_ids(results['shown_newly_wrong'])}")
    if results["targets_right_at_iteration_0"]:
        lines.append(f"  targets already right at iteration 0 (not counted): "
                     f"{_ids(results['targets_right_at_iteration_0'])}")
    lines.append(f"  {_next_step(work, iteration)}")
    return lines[:15]



# ---------------------------------------------------------------------------
# apply (run by run_merge.sh after the agent, never by the agent)
# ---------------------------------------------------------------------------

REPAIR_LOG = Path("data") / "repair_log.json"
TRANSCRIPT = "repair_transcript.jsonl"      # run_merge.sh writes it into the work folder


def _kept_chain(work: Path) -> Tuple[List[Tuple[int, int, dict]], str]:
    """(iteration, the iteration it was compared with, its fixes file) for the best iteration
    and each kept iteration it builds on, oldest first; [] and why when nothing was kept.

    The best iteration is read from refinement_report.json (best_model's fallback could pick
    an undecided iteration) and must be the last iteration fixes_applied.json records as kept,
    as decide leaves it. Each link must be decide's: an iteration is compared with the last
    kept iteration before it (0 if none). Each iteration's own fixes_applied.json lists its
    fixes (the report's fixes_applied also lists reverted iterations). These records are the
    agent's to write, so apply also re-scores every link (_rescore)."""
    decided: Dict[int, dict] = {}
    for k in best_model.iteration_numbers(work):
        path = best_model.iteration_dir(work, k) / "fixes_applied.json"
        if k > 0 and path.is_file():
            doc = _read(path)
            if isinstance(doc, dict) and isinstance(doc.get("results"), dict):
                decided[k] = doc
    kept = sorted(k for k, doc in decided.items() if doc["results"].get("kept") is True)
    last_kept = kept[-1] if kept else 0
    if not (work / REPORT).is_file():
        if kept:
            raise RepairError(f"iteration(s) {kept} are recorded as kept but {work / REPORT} "
                              f"is missing")
        return [], "no iteration was decided (the work folder has no refinement_report.json)"
    best = (_read(work / REPORT).get("metadata") or {}).get("best_iteration")
    if not isinstance(best, int) or isinstance(best, bool) or best < 0:
        raise RepairError(f"{work / REPORT} has no best_iteration")
    if best != last_kept:
        raise RepairError(f"refinement_report.json names best_iteration {best}, but the last "
                          f"iteration fixes_applied.json records as kept is {last_kept}")
    if best == 0:
        return [], "no iteration was kept (best_iteration 0)"
    chain, k = [], best
    while k > 0:
        doc = decided[k]
        path = best_model.iteration_dir(work, k) / "fixes_applied.json"
        base = doc["results"].get("compared_with_iteration")
        expected = max([j for j in kept if j < k], default=0)
        if base != expected:
            raise RepairError(f"{path}: compared_with_iteration is {base!r}, but the best "
                              f"iteration before {k} is {expected}")
        if not isinstance(doc.get("fixes"), list):
            raise RepairError(f"{path} has no fixes list")
        chain.append((k, base, doc))
        k = base
    return chain[::-1], ""


def _rescore(work: Path, chain, workers: int = DEFAULT_WORKERS) -> List[str]:
    """Ruling AC: every kept iteration re-scored by validate's own sweep (the stored
    ode_validation_results.json are never read) and judged by decide's keep rule against the
    iteration it was compared with, scored the same way (iteration 0 = the checksummed
    reference). Returns one line per iteration that would not be kept."""
    ref = Reference.load(work, workers)
    rows = {0: ref.rows0}
    out = []
    for k, base, _ in chain:
        _, _, report = sweep(work, k, ref, workers)
        rows[k] = rows_by_id(report)
        kept, outcome = _outcome(ref.compare(rows[base], rows[k]), base)
        if not kept:
            out.append(f"iteration {k} is recorded as kept, but re-scored by validate's sweep "
                       f"it would not be: {outcome}")
    return out


def _agent_cost(work: Path) -> Optional[float]:
    """total_cost_usd of the repair agent's run (the stream-json transcript's result event)."""
    path = work / TRANSCRIPT
    if not path.is_file():
        return None
    cost = None
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result":
            cost = event.get("total_cost_usd")
    return cost if isinstance(cost, (int, float)) and not isinstance(cost, bool) else None


def _counts(values) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def _log(work: Path, chain, fixes: List[dict], detail: str = "",
         agent_exit: Optional[int] = None) -> dict:
    cost = _agent_cost(work)
    log = {"kept": len(fixes),
           "best_iteration": chain[-1][0] if chain else 0,
           "kept_iterations": [k for k, _, _ in chain],
           "fixes_by_action": _counts(f.get("action") for f in fixes),
           "removals_by_reason": _counts(f.get("removal_reason") for f in fixes
                                         if f.get("action") == "edge_removal"),
           "agent_cost_usd": cost,
           # the repair agent's exit status as run_merge.sh saw it; None when no agent ran
           "agent_exit": agent_exit,
           "work_folder": str(work),
           "applied": datetime.datetime.now().isoformat(timespec="seconds")}
    if not fixes:
        log["note"] = "repair kept nothing"
        log["detail"] = detail
    if cost is None:
        log["agent_cost_note"] = f"no total_cost_usd in {work / TRANSCRIPT}"
    return log


def _ode_results(folder: Path) -> dict:
    path = folder / RESULTS
    data = _read(path)
    if best_model.fit_of(data) is None:
        raise RepairError(f"{path} has no fit")
    return data


def _merged_record(n: int, results: dict, description: str, fixes: List[dict]) -> dict:
    return {"iteration": n, "description": description, "algebraic_accuracy": None,
            "ode_accuracy": best_model.fit_of(results), "rwr_accuracy": None,
            "failures": [r["test_id"] for r in results.get("detailed_results") or []
                         if not r.get("correct")],
            "fixes_applied": len(fixes),
            "edges_added": sum(f.get("action") == "edge_addition" for f in fixes),
            "edges_removed": sum(f.get("action") == "edge_removal" for f in fixes)}


def _merged_report(merged: Path, work: Path, chain, fixes: List[dict]) -> dict:
    meta = _read(merged / "network" / "network.json").get("metadata", {})
    traits = meta.get("phenotype_nodes") or [meta.get("phenotype_node", "")]
    res0, res1 = (_ode_results(best_model.iteration_dir(merged, n)) for n in (0, 1))
    net1 = _read(best_model.iteration_paths(merged, 1).network)
    kept = ", ".join(str(k) for k, _, _ in chain)
    report = {
        "metadata": {"flash_p_version": flashp_version.get_version(),
                     "phenotype": ", ".join(traits), "species": meta.get("species", ""),
                     "created": datetime.datetime.now().isoformat(timespec="seconds"),
                     "merge_repair": True, "repaired_from": str(work),
                     "work_iterations": [k for k, _, _ in chain],
                     "iterations_run": 1, "best_iteration": 1},
        "iteration_history": [
            _merged_record(0, res0, "merged baseline", []),
            _merged_record(1, res1, f"merge repair: work iteration(s) {kept} replayed "
                                    f"({len(fixes)} fixes)", fixes)],
        "fixes_applied": fixes,
        "best_model": {"location": "refinement/iteration_1/", "algebraic_accuracy": None,
                       "ode_accuracy": best_model.fit_of(res1), "rwr_accuracy": None,
                       "total_nodes": len(net1.get("nodes", [])),
                       "total_edges": len(net1.get("edges", []))}}
    try:
        RefinementReportFile.model_validate(report)
    except ValidationError as exc:
        raise RepairError(f"the merged refinement_report.json would not match its schema: {exc}")
    return report


def _paired_merged(work: Path, merged) -> Path:
    """The merged folder apply writes to: the one run_merge.sh names, which must be the work
    folder's own (work_path) and the one repair_marker.json records. The marker sits in the
    agent-writable work folder, so it only confirms the pair, never chooses the folder."""
    merged = Path(merged).resolve()
    if work_path(merged) != work:
        raise RepairError(f"apply refused, nothing written: {work} is not the work folder of "
                          f"{merged} (that is {work_path(merged)})")
    recorded = _read(work / "data" / "repair_marker.json").get("merged_dir")
    if recorded != str(merged):
        raise RepairError(f"apply refused, nothing written: {work / 'data' / 'repair_marker.json'} "
                          f"names merged folder {recorded!r}, not {merged}")
    if not (merged / "network" / "network.json").is_file():
        raise RepairError(f"the merged folder {merged} has no network/network.json")
    return merged


def _baseline_differences(work: Path, merged: Path) -> List[str]:
    """Iteration 0 snapshots of the work folder that are not the merged baseline: the network
    and equations byte for byte, the tests as prepare writes them (held-back tests removed).
    Every keep decision is measured from iteration 0, and the cached reference's checksums
    are the agent's to rewrite, so only the merged folder can vouch for it."""
    paths = best_model.iteration_paths(work, 0)
    shown, _ = _shown_tests(merged, _read_held(merged))
    expected = ((paths.network, (merged / "network" / "network.json").read_bytes()),
                (paths.equations, (merged / "network" / "algebraic_equations.json").read_bytes()),
                (paths.tests, _dump(shown).encode("utf-8")))
    return [path.name for path, data in expected
            if not path.is_file() or path.read_bytes() != data]


def apply(work, merged, workers: int = DEFAULT_WORKERS, agent_exit: Optional[int] = None) -> dict:
    """Replay the kept fixes onto the full merged folder (held-back tests included) as its
    refinement/iteration_1, after re-checking them as decide did and re-scoring each kept
    iteration. Writes the merged folder's data/repair_log.json; when nothing was kept, only
    that. A refusal raises RepairError and writes nothing (main records it: refused_log)."""
    work = require_work_folder(work)
    merged = _paired_merged(work, merged)
    if (merged / "refinement").exists():
        raise RepairError(f"{merged / 'refinement'} exists: the repair was already applied")
    differ = _baseline_differences(work, merged)
    if differ:
        raise RepairError(f"apply refused, nothing written: the work folder's iteration_0 "
                          f"({', '.join(differ)}) is not the merged baseline: iteration 0 was "
                          f"edited, or the merged folder was re-made after prepare (a stale "
                          f"work folder; prepare a new one)")
    # Ruling AG: the fixed set and targets are re-derived from the merged folder's scores
    # (prepare's rule); the work copy's, which the cached reference is checksummed against,
    # is the agent's to write
    plan, recorded = _plan(_score_rows(merged)), _read(work / "data" / "repair_targets.json")
    if recorded != plan:
        differ = [k for k in ("fixed_set", "targets") if recorded.get(k) != plan[k]]
        raise RepairError(f"apply refused, nothing written: the work folder's "
                          f"repair_targets.json ({', '.join(differ) or 'its keys'}) differs from "
                          f"the plan the merged folder's merge_scores.csv gives; usually "
                          f"merge_score.py was re-run on the merged folder after prepare (its "
                          f"re-swept K, n can change which tests are merge-broken), or the work "
                          f"copy was edited; prepare a new work folder")
    chain, why = _kept_chain(work)
    networks = _networks(merged)

    # The same checks as decide, on every kept iteration: the allowed fixes (name map and
    # edge judgements from the merged folder, Ruling AE), and that its snapshots are exactly
    # the fixes' result (a fix list edited after decide shows here) ...
    refusals = []
    for k, base, doc in chain:
        # decide refuses these, but the records are the agent's to write
        refusals += [f"iteration {k}: {why}" for why in
                     (_iteration_cap(k), _fix_cap(len(doc["fixes"]))) if why]
    for k, base, doc in ([] if refusals else chain):
        refusals += [f"iteration {k}: disallowed {p}" for p in
                     check_fixes(work, doc["fixes"], base=base, iteration=k, trusted=merged)]
        refusals += [f"iteration {k}: undeclared change {c}"
                     for c in undeclared_changes(work, base, k, doc["fixes"], networks)]
    # ... and the keep decision itself, re-scored (the stored decisions are agent-writable)
    if chain and not refusals:
        refusals = _rescore(work, chain, workers)
    if refusals:
        raise RepairError("apply refused, nothing written: " + "; ".join(refusals[:10]))

    fixes = [{**FixApplied.model_validate(f).model_dump(), "iteration": 1}
             for _, _, doc in chain for f in doc["fixes"]]
    if not chain:
        log = _log(work, chain, [], why, agent_exit)
        _write(merged / REPAIR_LOG, log)
        return log

    # replay in memory first: a fix that cannot be replayed leaves the merged folder untouched
    state = _raw_snapshots(best_model.baseline_paths(merged))
    for k, _, doc in chain:
        snapshot = {_get(t, _TID): t for t in
                    _raw_snapshots(best_model.iteration_paths(work, k))[2]["perturbations"]}
        encodings = {tid: snapshot[tid] for tid in _encoded(doc["fixes"]) if tid in snapshot}
        try:
            state = replay_snapshots(*state, doc["fixes"], networks, encodings)
        except ReplayError as exc:
            raise RepairError(f"apply refused, nothing written: iteration {k}: {exc}")

    try:
        snapshot_iteration.init_iteration0(merged)
        _run_ode_validator(merged, 0)
        it1 = snapshot_iteration.next_iteration(merged)
        paths = best_model.iteration_paths(merged, 1)
        for path, data in zip((paths.network, paths.equations, paths.tests), state):
            _write(path, data)
        _write(it1 / "fixes_applied.json", {
            "iteration": 1, "date": datetime.date.today().isoformat(), "fixes": fixes,
            "results": {"kept": True, "replayed_from": str(work),
                        "work_iterations": [{"iteration": k, "compared_with_iteration": b,
                                             "results": doc.get("results")}
                                            for k, b, doc in chain]}})
        _run_ode_validator(merged, 1)
        _write(merged / REPORT, _merged_report(merged, work, chain, fixes))
    except Exception as exc:
        # whatever failed, a half-made refinement/ would make the merged folder look repaired
        shutil.rmtree(merged / "refinement", ignore_errors=True)
        if isinstance(exc, snapshot_iteration.SnapshotError):
            raise RepairError(str(exc)) from exc
        raise
    log = _log(work, chain, fixes, agent_exit=agent_exit)
    _write(merged / REPAIR_LOG, log)
    return log


def refused_log(merged, reason: str, agent_exit: Optional[int]) -> bool:
    """Record a refused apply in the merged folder's repair log, so a refusal leaves a trace
    (merge_score reports it as the repair outcome). Not over a repair already applied
    (refinement/ exists): that folder's log describes the repair it holds. Returns whether it
    wrote."""
    merged = Path(merged)
    if (merged / "refinement").exists() or not (merged / "network" / "network.json").is_file():
        return False
    _write(merged / REPAIR_LOG, {"refused": reason, "agent_exit": agent_exit})
    return True


USAGE = __doc__.split("\n\n")[1].strip()


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else ""
    exit_flag = args[3:] if command == "apply" else []
    if not ((command == "prepare" and len(args) == 2)
            or (command == "apply" and (len(args) == 3 or (
                len(args) == 5 and args[3] == "--agent-exit" and args[4].isdigit())))
            or (command in ("validate", "decide") and len(args) == 3 and args[2].isdigit())):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if command == "prepare":
            work = prepare(Path(args[1]))
            plan = _read(work / "data" / "repair_targets.json")
            print(f"{work}: {len(plan['targets'])} merge-broken shown tests "
                  f"of {len(plan['fixed_set'])} in the fixed set")
        elif command == "apply":
            agent_exit = int(exit_flag[1]) if exit_flag else None
            try:
                log = apply(Path(args[1]), Path(args[2]), agent_exit=agent_exit)
            except Exception as exc:
                # every refusal (and any failure) leaves a trace in the merged folder
                if refused_log(Path(args[2]).resolve(), str(exc), agent_exit):
                    print(f"repair log: {Path(args[2]).resolve() / REPAIR_LOG}", file=sys.stderr)
                raise
            where = Path(args[2]).resolve()
            if log["kept"]:
                print(f"{where}: {log['kept']} fixes from work iteration(s) "
                      f"{', '.join(map(str, log['kept_iterations']))} replayed as "
                      f"refinement/iteration_1; repair log in {REPAIR_LOG}")
            else:
                print(f"{where}: repair kept nothing ({log['detail']}); repair log in {REPAIR_LOG}")
        elif command == "validate":
            n = int(args[2])
            print("\n".join(_validate_lines(n, validate(Path(args[1]), n))))
        else:
            work, n = Path(args[1]).resolve(), int(args[2])
            print("\n".join(_decide_lines(work, n, decide(work, n))))
    except NotWorkFolder as exc:
        print(f"merge repair refused: {exc}", file=sys.stderr)
        return 2
    except RepairError as exc:
        print(f"merge repair refused: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
