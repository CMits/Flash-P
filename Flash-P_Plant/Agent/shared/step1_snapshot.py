#!/usr/bin/env python3
"""
Snapshot Step 1's output before the literature judge appends to it (Step 1.5, first step).

USAGE (from the project root):
    python Agent/shared/step1_snapshot.py <NET>

Copies <NET>/data/curated_edges.json and <NET>/data/perturbation_dataset.json, byte for
byte, into <NET>/data/_step1_snapshot/, so the user can diff what the judge added. One
script call instead of `cd`/`mkdir`/`cp`, which a hands-off run's permission list denies
as a compound command.

Re-running is safe: identical snapshots are left alone. A snapshot that differs from the
current files is never overwritten, since by then the judge may already have appended and
the snapshot is the only record of Step 1's own output.

Exit codes: 0 written or already identical; 1 a Step 1 file is missing, or the existing
snapshot differs; 2 <NET> missing or bad usage.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

SNAPSHOT_DIR = "_step1_snapshot"
STEP1_FILES = ("curated_edges.json", "perturbation_dataset.json")


class SnapshotError(Exception):
    """The snapshot cannot be taken (a source is missing, or a different one exists)."""


def snapshot(net: Path) -> Path:
    """Copy both Step 1 files into ``<net>/data/_step1_snapshot/``; return that folder.

    A file already there and identical is left alone (so a re-run, or a snapshot an
    earlier attempt left half-written, is fine); one that differs stops everything.
    """
    data = Path(net) / "data"
    sources = [data / name for name in STEP1_FILES]
    missing = [p.name for p in sources if not p.is_file()]
    if missing:
        raise SnapshotError(f"Step 1 file missing: {', '.join(missing)} in {data}")
    folder = (data / SNAPSHOT_DIR).resolve()
    differ = [s.name for s in sources
              if (folder / s.name).exists() and (folder / s.name).read_bytes() != s.read_bytes()]
    if differ:
        raise SnapshotError(
            f"{folder} already holds a snapshot that differs from the current "
            f"{', '.join(differ)}; not overwriting it (it is the only record of "
            f"Step 1's output)")
    folder.mkdir(parents=True, exist_ok=True)
    for src in sources:                   # an identical copy is left as it is
        if not (folder / src.name).exists():
            shutil.copyfile(src, folder / src.name)
    return folder


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Snapshot Step 1's two output files.")
    ap.add_argument("network_dir", help="the run folder <NET>")
    args = ap.parse_args(argv)
    net = Path(args.network_dir)
    if not net.is_dir():
        print(f"ERROR: network folder not found: {net}", file=sys.stderr)
        return 2
    already = all((net / "data" / SNAPSHOT_DIR / n).is_file() for n in STEP1_FILES)
    try:
        folder = snapshot(net)
    except SnapshotError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(f"{folder} ({'already present, identical' if already else 'written'})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
