"""
Step 0 — create the run folder, `<NET>`.

    python Agent/shared/run_folder.py <phenotype_node> "<species>" --mode max|trim|cheap

Every run writes into its own folder, so runs of one trait sit side by side and the Studio
shows each one, labelled by the part after `__`:

    networks/<phenotype_node>_<Sp>__<mode>_<YYYYMMDD-HHMM>/     e.g. networks/Grain_Size_Osa__trim_20261008-1532/

`<Sp>` is the species code: genus initial and the first two letters of the species epithet
(Oryza sativa → Osa, Sorghum bicolor → Sbi, Arabidopsis thaliana → Ath). The time is the local
start time; a second run in the same minute gets `-2`, `-3`, …. Creates `<NET>/data/`, records
the run mode, phenotype and species in `<NET>/pipeline_manifest.json`, and prints
`Run folder: <path>` as its last line (plain words, not `NET=<path>`: agents copied that form
into `N=networks/…;` shell assignments, which a hands-off run denies). `--dry-run` prints the path without creating anything.

    python Agent/shared/run_folder.py --from <source NET> --mode max|trim

A rebuild from Step 2: a new run folder for the source run's trait and species whose `data/` is a
copy of the source's Step 1–1.6 data, held-back fifth (`holdout.json`) included, so the BUILDER
starts from the same literature and the same shown tests. Left out: the Step 3 output
(`reconciled_perturbation_dataset.json`), and every edge appended to `curated_edges.json` after
Step 1.6 (by REFINEMENT, rule 8) with its `evidence.json` row, since REFINEMENT chose them after
seeing validation results (`refinement_added_eids`). Writes
`<NET>/rebuilt_from.json` (source, edges left out).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import NamedTuple, Optional

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MODES = ("max", "trim", "cheap")
SLUG_RE = re.compile(r"[A-Z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)*")
NEW_NAME_RE = re.compile(r"(?P<trait>.+?)_(?P<sp>[A-Z][a-z]{2})__(?P<run>.+)")
# Words that are not the genus or the species epithet: hybrid marks, ranks, authorities.
_SKIP = {"x", "×"}


class RunName(NamedTuple):
    trait: str          # the phenotype slug, e.g. Grain_Size
    species_code: str   # e.g. Osa; "" for a folder named before run folders carried one
    run_id: str         # e.g. trim_20261008-1532; "" for a folder with no `__`


def species_code(species: str) -> str:
    """Genus initial + first two letters of the epithet: 'Oryza sativa' → 'Osa'."""
    words = [w for w in re.split(r"\s+", (species or "").strip()) if w and w.lower() not in _SKIP]
    words = [re.sub(r"[^A-Za-z]", "", w) for w in words]
    words = [w for w in words if w]
    if not words:
        raise ValueError(f"no species name to make a code from: {species!r}")
    if len(words) == 1:
        return words[0][:3].capitalize()
    return words[0][0].upper() + words[1][:2].lower()


def folder_name(slug: str, species: str, mode: str, when: datetime) -> str:
    if not SLUG_RE.fullmatch(slug or ""):
        raise ValueError(f"phenotype_node must be Title_Case_With_Underscores, got {slug!r}")
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    return f"{slug}_{species_code(species)}__{mode}_{when:%Y%m%d-%H%M}"


def parse(name: str) -> RunName:
    """Split a run folder's name; folders named the old ways (`Trait`, `Trait__label`) parse too."""
    m = NEW_NAME_RE.fullmatch(name)
    if m:
        return RunName(m["trait"], m["sp"], m["run"])
    if "__" in name:
        trait, run = name.split("__", 1)
        return RunName(trait, "", run)
    return RunName(name, "", "")


def _free(root: Path, name: str) -> Path:
    path, k = root / name, 2
    while path.exists():
        path, k = root / f"{name}-{k}", k + 1
    return path


def create(root, slug: str, species: str, mode: str, when: Optional[datetime] = None) -> Path:
    """Make `<root>/<name>/data/` (never reusing a folder) and record mode, phenotype and species."""
    import record_provenance
    root = Path(root)
    net = _free(root, folder_name(slug, species, mode, when or datetime.now()))
    (net / "data").mkdir(parents=True)
    record_provenance.record_mode(net, mode, species=species.strip())
    return net


STEP3_AND_LATER = {"reconciled_perturbation_dataset.json"}


def refinement_added_eids(source: Path) -> list:
    """eids of the edges appended to the source's curated_edges.json after Step 1.6, i.e. by
    REFINEMENT (rule 8). Step 1 is snapshotted before the judge (`data/_step1_snapshot/`), the
    judge only appends and counts what it added (`literature_judge_report.json` →
    `added_summary.edges`), and Step 1.6 adds no edges: so the Step 1.6 list is the snapshot's
    edges plus that many, and every edge after them came later."""
    import json
    snapshot = json.loads((source / "data" / "_step1_snapshot" / "curated_edges.json").read_text(encoding="utf-8"))["edges"]
    judge = json.loads((source / "data" / "literature_judge_report.json").read_text(encoding="utf-8"))
    edges = json.loads((source / "data" / "curated_edges.json").read_text(encoding="utf-8"))["edges"]
    if [e.get("eid") for e in edges[:len(snapshot)]] != [e.get("eid") for e in snapshot]:
        raise ValueError(f"{source}: curated_edges.json does not start with the Step 1 snapshot's edges")
    keep = len(snapshot) + int((judge.get("added_summary") or {}).get("edges", 0))
    return [e.get("eid") for e in edges[keep:]]


def rebuild(root, source, mode: str, when: Optional[datetime] = None) -> Path:
    """A new run folder whose data/ is the source run's Step 1–1.6 data (see the module docstring)."""
    import json
    import shutil
    source = Path(source)
    for need in ("evidence.json", "literature_judge_report.json", "_step1_snapshot/curated_edges.json"):
        if not (source / "data" / need).exists():
            raise ValueError(f"{source} has no data/{need}: Steps 1-1.6 have not finished there")
    manifest = json.loads((source / "pipeline_manifest.json").read_text(encoding="utf-8"))
    species = manifest.get("metadata", {}).get("species", "")
    net = create(root, parse(source.name).trait, species, mode, when)
    for item in (source / "data").iterdir():
        if item.name in STEP3_AND_LATER:
            continue
        target = net / "data" / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)
    dropped = refinement_added_eids(source)
    if dropped:
        for name, key in (("curated_edges.json", "edges"), ("evidence.json", "edges")):
            path = net / "data" / name
            doc = json.loads(path.read_text(encoding="utf-8"))
            doc[key] = [e for e in doc[key] if e.get("eid") not in dropped]
            path.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
    (net / "rebuilt_from.json").write_text(json.dumps(
        {"source": source.as_posix(), "start_step": 2, "refinement_edges_left_out": dropped}, indent=2),
        encoding="utf-8")
    return net


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("phenotype_node", nargs="?", help="the PHENOTYPE node, Title_Case_With_Underscores")
    ap.add_argument("species", nargs="?", help='the species, e.g. "Oryza sativa"')
    ap.add_argument("--mode", required=True, choices=MODES)
    ap.add_argument("--from", dest="source", help="rebuild from Step 2: copy this run's Step 1–1.6 data")
    ap.add_argument("--root", default="networks", help="the folder that holds the runs (default: networks)")
    ap.add_argument("--dry-run", action="store_true", help="print the path, create nothing")
    args = ap.parse_args(argv)
    if args.source:
        if args.phenotype_node or args.species or args.dry_run:
            ap.error("--from takes no phenotype_node, species or --dry-run")
        try:
            net = rebuild(args.root, args.source, args.mode)
        except (ValueError, OSError) as exc:
            ap.error(str(exc))
        print(f"Run folder: {net.as_posix()}")
        return 0
    if not (args.phenotype_node and args.species):
        ap.error("phenotype_node and species are required (or --from)")
    try:
        name = folder_name(args.phenotype_node, args.species, args.mode, datetime.now())
    except ValueError as exc:
        ap.error(str(exc))
    root = Path(args.root)
    if args.dry_run:
        net = _free(root, name)
    else:
        net = create(root, args.phenotype_node, args.species, args.mode)
    print(f"Run folder: {net.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
