"""Audit the Literature Lead draft's coverage targets before worker dispatch."""
from __future__ import annotations

import argparse
import pathlib
import sys

import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

from pydantic import ValidationError

from schemas import Step1ReportFile, CuratedEdgesFile, PerturbationDatasetFile


def validate_coverage(net: pathlib.Path) -> tuple[list[str], dict[str, int]]:
    data = net / "data"
    report = Step1ReportFile.model_validate_json((data / "step1_report.json").read_text())
    edges = CuratedEdgesFile.model_validate_json((data / "curated_edges.json").read_text()).edges
    tests = PerturbationDatasetFile.model_validate_json((data / "perturbation_dataset.json").read_text()).perturbations
    records = {edge.edge_id: edge for edge in edges}
    records.update({test.test_id: test for test in tests})
    errors: list[str] = []
    counts = {"supported": 0, "unresolved": 0, "planned": 0}
    if (report.draft.edges, report.draft.tests) != (len(edges), len(tests)):
        errors.append("Report draft counts do not match the saved files.")
    if not report.draft.coverage:
        errors.append("No coverage checklist was recorded.")
    seen: set[tuple] = set()
    for topic in report.draft.coverage:
        if not topic.targets:
            errors.append(f"{topic.topic}: list the individual mechanisms or experiments.")
            continue
        states = {target.status for target in topic.targets}
        expected = ("covered" if states == {"supported"} else "unresolved" if states == {"unresolved"}
                    else "partial" if "planned" not in states else "active")
        if topic.status != expected or "planned" in states:
            errors.append(f"{topic.topic}: finish every target and mark the topic {expected}.")
        for target in topic.targets:
            counts[target.status] += 1
            relationship, experiment = target.relationship, target.experiment
            if relationship:
                label = f"{relationship.source} → {relationship.target}"
                key = ("edge", relationship.source.casefold(), relationship.target.casefold())
            elif experiment:
                label = f"{experiment.gene} ({experiment.perturbation_type})"
                key = ("test", experiment.gene.casefold(), experiment.perturbation_type.casefold())
            else:
                errors.append(f"{topic.topic}: replace grouped or legacy target {target.mechanism!r} with one structured relationship or experiment.")
                continue
            if key in seen:
                errors.append(f"Duplicate target: {label}")
            seen.add(key)
            if target.status == "unresolved" and not (target.note or "").strip():
                errors.append(f"{label}: state what evidence is missing.")
            for record_id in target.records:
                record = records.get(record_id)
                if record is None or not record.doi or not record.quote or getattr(record, "gap", False):
                    errors.append(f"{label}: {record_id} does not identify a sourced draft record.")
                    continue
                if relationship:
                    matches = (record_id.startswith("E") and record.source == relationship.source
                               and record.target == relationship.target
                               and (relationship.sign is None or record.sign == relationship.sign))
                else:
                    matches = (record_id.startswith("T") and record.gene == experiment.gene
                               and record.perturbation_type == experiment.perturbation_type
                               and (experiment.direction is None or record.expected_direction == experiment.direction))
                if not matches:
                    errors.append(f"{label}: {record_id} does not match the planned relationship or experiment.")
    return errors, counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("net", type=pathlib.Path)
    args = parser.parse_args()
    try:
        errors, counts = validate_coverage(args.net)
    except (OSError, ValueError, ValidationError) as error:
        print(f"Coverage audit failed: {error}", file=sys.stderr)
        return 1
    for error in errors:
        print(error, file=sys.stderr)
    print(f"Targets: {counts['supported']} supported, {counts['unresolved']} unresolved, {counts['planned']} planned.")
    print("Coverage audit " + ("FAIL" if errors else "PASS"))
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
