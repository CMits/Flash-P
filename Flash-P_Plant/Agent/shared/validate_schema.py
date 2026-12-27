#!/usr/bin/env python3
"""
FLASH-P v1.0 Schema Validator

Validates JSON files against Pydantic schemas.
Used standalone and by Claude Code hooks.

Usage:
    python validate_schema.py <file_path>           # Validate one file
    python validate_schema.py --network <dir_path>  # Validate all JSONs in a network
    python validate_schema.py --all <base_dir>      # Validate all networks

Exit codes:
    0 = all valid
    1 = validation errors found
"""

import re
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

# Add parent directory to path for schema imports
SCRIPT_DIR = Path(__file__).parent
sys.path.insert(0, str(SCRIPT_DIR))

import light_io
from schemas import (
    AccuracyMetricsFile,
    AlgebraicEquationsFile,
    CuratedEdgesFile,
    EvidenceFile,
    FailureAnalysisFile,
    IterationFixesFile,
    MethodComparisonFile,
    NetworkFile,
    NodeAnnotationsFile,
    ODEEquationsFile,
    ODESensitivityFile,
    PerturbationDatasetFile,
    Step1ReportFile,
    ReconciledPerturbationFile,
    RefinementReportFile,
    RWRSensitivityFile,
    ValidationResultsFile,
)

# Map file name patterns to Pydantic models
FILE_SCHEMA_MAP = {
    "curated_edges.json": CuratedEdgesFile,
    "evidence.json": EvidenceFile,
    "perturbation_dataset.json": PerturbationDatasetFile,
    "step1_report.json": Step1ReportFile,
    "reconciled_perturbation_dataset.json": ReconciledPerturbationFile,
    "network.json": NetworkFile,
    "algebraic_equations.json": AlgebraicEquationsFile,
    "ode_equations.json": ODEEquationsFile,
    "node_annotations.json": NodeAnnotationsFile,
    "script_validation_results.json": ValidationResultsFile,
    "ode_validation_results.json": ValidationResultsFile,
    "rwr_validation_results.json": ValidationResultsFile,
    "ode_sensitivity_results.json": ODESensitivityFile,
    "rwr_sensitivity_results.json": RWRSensitivityFile,
    "accuracy_metrics.json": AccuracyMetricsFile,
    "failure_analysis.json": FailureAnalysisFile,
    "method_comparison.json": MethodComparisonFile,
    "refinement_report.json": RefinementReportFile,
}


# Directories never validated: _step1_snapshot/ is Step 1's pre-verification copy of the
# raw files, kept for diffing. It may legitimately fail today's schema (e.g. a malformed
# DOI that Step 1.6 later repaired), and it is not an input to any later step.
SKIP_DIRS = {"_step1_snapshot"}

# refinement/iteration_N/ (also iteration_0_baseline/) file-name fragments -> model.
# Checked in order; the first fragment found in the file name wins.
ITERATION_SCHEMAS = [
    ("fixes_applied", IterationFixesFile),
    ("reconciled_perturbation_dataset", ReconciledPerturbationFile),
    ("ode_sensitivity", ODESensitivityFile),
    ("rwr_sensitivity", RWRSensitivityFile),
    ("network_snapshot", NetworkFile),
    ("equations_snapshot", AlgebraicEquationsFile),
    ("algebraic_equations", AlgebraicEquationsFile),
    ("validation_results", ValidationResultsFile),
    ("script_", ValidationResultsFile),
]
_ITERATION_DIR_RE = re.compile(r"iteration_\d+")


def _in_iteration_dir(file_path: Path) -> bool:
    return any(_ITERATION_DIR_RE.match(part) for part in file_path.parent.parts)


def detect_schema(file_path: Path):
    """Detect the Pydantic model for a given file path."""
    name = file_path.name
    if name in FILE_SCHEMA_MAP:
        return FILE_SCHEMA_MAP[name]

    if _in_iteration_dir(file_path):
        for fragment, model in ITERATION_SCHEMAS:
            if fragment in name:
                return model

    return None


def validate_file(file_path: Path, quiet: bool = False) -> list:
    """
    Validate a single JSON file against its schema.

    Returns list of error strings. Empty list = valid.
    """
    errors = []

    if not file_path.exists():
        return [f"File not found: {file_path}"]

    schema_cls = detect_schema(file_path)
    if schema_cls is None:
        if not quiet:
            print(f"  SKIP: {file_path.name} (no schema defined)")
        return []

    # JSON or Light TOON ("#meta {json}" + a TOON table): light_io.read_raw handles both
    # (BOM, CRLF, leading blank line) and returns the short-alias dicts the SlimModel
    # schemas accept (populate_by_name=True, extra="ignore").
    try:
        data = light_io.read_raw(str(file_path))
    except Exception as e:
        return [f"Unreadable (not valid JSON or TOON): {e}"]

    try:
        schema_cls.model_validate(data)
    except Exception as e:
        error_str = str(e)
        # Truncate long error messages
        if len(error_str) > 500:
            error_str = error_str[:500] + "..."
        errors.append(error_str)

    return errors


def validate_network(network_dir: Path, quiet: bool = False) -> dict:
    """Validate all JSON files in a network directory."""
    results = {}

    # Check standard locations
    json_dirs = [
        network_dir / "data",
        network_dir / "network",
        network_dir / "validation",
        network_dir / "refinement",
    ]

    for d in json_dirs:
        if not d.exists():
            continue
        for json_file in sorted(d.rglob("*.json")):
            rel = json_file.relative_to(network_dir)
            if SKIP_DIRS.intersection(rel.parts):
                continue
            errs = validate_file(json_file, quiet=quiet)
            if errs:
                results[str(rel)] = errs

    return results


def find_network_dirs(base: Path) -> list:
    """Network roots under ``base``: every ``<root>/network/network.json``.

    The root is ``p.parent.parent`` (``p.parent`` is the ``network/`` folder itself, which
    has no data/ or validation/ below it, so every network used to "pass" unchecked).
    Snapshot copies inside a network (refinement/iteration_0_baseline/network/…) are not
    separate networks and are skipped.
    """
    roots = set()
    for p in base.rglob("network/network.json"):
        inner = p.relative_to(base).parts[:-2]
        if "refinement" in inner or SKIP_DIRS.intersection(inner):
            continue
        roots.add(p.parent.parent)
    return sorted(roots)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="FLASH-P Schema Validator")
    parser.add_argument("path", nargs="?", help="File or directory to validate")
    parser.add_argument("--network", help="Validate all JSONs in a network directory")
    parser.add_argument("--all", help="Validate all networks under a base directory")
    parser.add_argument("--quiet", action="store_true", help="Only show errors")
    args = parser.parse_args()

    total_errors = 0

    if args.all:
        base = Path(args.all)
        network_dirs = find_network_dirs(base)
        if not network_dirs:
            print(f"No networks (*/network/network.json) under {base}")
            sys.exit(1)
        for net_dir in network_dirs:
            net_name = net_dir.name
            print(f"\n{'='*60}")
            print(f"Network: {net_name}")
            print(f"{'='*60}")
            results = validate_network(net_dir, quiet=args.quiet)
            if results:
                for rel_path, errs in results.items():
                    print(f"\n  FAIL: {rel_path}")
                    for e in errs:
                        print(f"    {e}")
                    total_errors += len(errs)
            else:
                print("  ALL PASS")

    elif args.network:
        net_dir = Path(args.network)
        print(f"Validating network: {net_dir.name}")
        results = validate_network(net_dir, quiet=args.quiet)
        if results:
            for rel_path, errs in results.items():
                print(f"\n  FAIL: {rel_path}")
                for e in errs:
                    print(f"    {e}")
                total_errors += len(errs)
        else:
            print("  ALL PASS")

    elif args.path:
        file_path = Path(args.path)
        if file_path.is_file():
            errs = validate_file(file_path, quiet=args.quiet)
            if errs:
                print(f"FAIL: {file_path}")
                for e in errs:
                    print(f"  {e}")
                total_errors = len(errs)
            else:
                print(f"PASS: {file_path}")
        else:
            print(f"Not a file: {file_path}")
            total_errors = 1
    else:
        parser.print_help()
        sys.exit(0)

    sys.exit(1 if total_errors > 0 else 0)


if __name__ == "__main__":
    import cli_exit
    cli_exit.run(main)
