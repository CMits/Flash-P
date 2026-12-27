"""
Step 1 finish — a compact view of the two Step 1 files for *Before you finish*.

    python Agent/shared/step1_audit.py <NET>                       # the checks
    python Agent/shared/step1_audit.py <NET> --tests [--page N]    # tests, one line each, with quotes
    python Agent/shared/step1_audit.py <NET> --edges [--page N]    # edges, one line each, with quotes
    python Agent/shared/step1_audit.py <NET> --edges --ids E012 E045

The checks print, one line per finding: the counts and whether both metadata blocks hold
``phenotype_node`` and ``phenotype_up``; each ``source -> target`` pair carried by more than one
edge (*Merge duplicates*); each edge A -> C for which the other edges give a path from A to C of
two or three steps with the same overall sign (a candidate for *Self-check shortcuts*: the full
cascade may capture the same mechanism; whether it does is your call); each test with no ``sp``,
``d`` or ``qt``, or an ``ed`` that is not up / dn / nc; each test that repeats another (same gene,
type, direction and DOI); each node no edge uses.

``--tests`` and ``--edges`` list the records one line each with their quote
(``T011 | OsMKKK10 | lof | dn | Oryza sativa | 10.… :: <qt>``; an edge as ``E004 D14 -| D53 | 10.… :: <qt>``),
in pages short enough to stay inline (``--page-chars``, default 24000), and ``--ids`` limits them
to the records named. Changes nothing; make the changes with ``step1_edit.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from merge_step1_parts import _test_key                # noqa: E402

DIRECTIONS = {"up", "dn", "nc", "increased", "decreased", "no_change", "unchanged"}


def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _sign(x) -> str:
    return "+" if int(x) > 0 else "-"


def shortcut_path(edges: List[dict], edge: dict, max_steps: int = 3) -> Optional[List[dict]]:
    """The shortest other path (2..max_steps edges) from the edge's source to its target with the
    edge's sign, or None."""
    out: Dict[str, List[dict]] = defaultdict(list)
    for e in edges:
        if e is not edge:
            out[e["s"]].append(e)
    frontier: List[Tuple[str, List[dict]]] = [(edge["s"], [])]
    for _ in range(max_steps):
        nxt = []
        for node, path in frontier:
            for e in out[node]:
                if any(p["s"] == e["t"] for p in path) or e["t"] == edge["s"]:
                    continue                                 # no loops
                p = path + [e]
                if e["t"] == edge["t"]:
                    sign = 1
                    for q in p:
                        sign *= 1 if int(q["x"]) > 0 else -1
                    if len(p) >= 2 and sign == (1 if int(edge["x"]) > 0 else -1):
                        return p
                    continue
                nxt.append((e["t"], p))
        frontier = nxt
    return None


def checks(cur: dict, ds: dict) -> List[str]:
    edges, tests, nodes = cur.get("edges", []), ds.get("perturbations", []), cur.get("nodes", {})
    lines = [f"{len(nodes)} nodes, {len(edges)} edges, {len(tests)} tests"]
    for name, meta in (("curated_edges.json", cur.get("metadata") or {}),
                       ("perturbation_dataset.json", ds.get("metadata") or {})):
        missing = [k for k in ("phenotype_node", "phenotype_up") if not meta.get(k)]
        if missing:
            lines.append(f"metadata of {name}: no {', '.join(missing)}")

    pairs: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for e in edges:
        pairs[(e["s"], e["t"])].append(e)
    dups = [f"{s} -> {t}: " + ", ".join(f"{e['eid']} ({_sign(e['x'])})" for e in es)
            for (s, t), es in pairs.items() if len(es) > 1]
    lines += ["", f"duplicate pairs: {len(dups)}"] + dups

    shorts = []
    for e in edges:
        p = shortcut_path(edges, e)
        if p:
            route = " -> ".join([e["s"]] + [q["t"] for q in p])
            shorts.append(f"{e['eid']} {e['s']} -> {e['t']} ({_sign(e['x'])}): {route} "
                          f"[{', '.join(q['eid'] for q in p)}]")
    lines += ["", f"shortcut candidates: {len(shorts)}"] + shorts

    problems, seen = [], {}
    for t in tests:
        tid = t.get("id")
        for k in ("sp", "d", "qt"):
            if not t.get(k):
                problems.append(f"{tid}: no {k}")
        if str(t.get("ed", "")).lower() not in DIRECTIONS:
            problems.append(f"{tid}: ed '{t.get('ed')}'")
        key = _test_key(t)
        if key in seen:
            problems.append(f"{tid}: repeats {seen[key]}")
        seen.setdefault(key, tid)
    lines += ["", f"test problems: {len(problems)}"] + problems

    used = {e["s"] for e in edges} | {e["t"] for e in edges}
    unused = sorted(n for n in nodes if n not in used)
    lines += ["", f"nodes no edge uses: {len(unused)}"] + ([", ".join(unused)] if unused else [])
    return lines


def record_lines(cur: dict, ds: dict, kind: str, ids: List[str]) -> List[str]:
    if kind == "tests":
        recs = [t for t in ds.get("perturbations", []) if not ids or t.get("id") in ids]
        return [" | ".join(str(t.get(k, "")) for k in ("id", "g", "pt", "ed", "sp", "d"))
                + (" | inv" if t.get("inv") else "") + f" :: {t.get('qt', '')}" for t in recs]
    recs = [e for e in cur.get("edges", []) if not ids or e.get("eid") in ids]
    return [f"{e['eid']} {e['s']} {'->' if int(e['x']) > 0 else '-|'} {e['t']} | {e.get('d', '')}"
            + (" | gap" if e.get("gap") else "") + f" :: {e.get('qt', '')}" for e in recs]


def pages(lines: List[str], limit: int) -> List[List[str]]:
    out, cur, size = [], [], 0
    for line in lines:
        if cur and size + len(line) + 1 > limit:
            out.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += len(line) + 1
    return out + ([cur] if cur else [])


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--tests", action="store_true", help="list the tests with their quotes")
    group.add_argument("--edges", action="store_true", help="list the edges with their quotes")
    group.add_argument("--json", action="store_true", help="machine-readable counts and shortcut IDs")
    ap.add_argument("--ids", nargs="+", default=[], help="only these records")
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--page-chars", type=int, default=24000)
    args = ap.parse_args(argv)
    data = os.path.join(args.net, "data")
    cur = _load(os.path.join(data, "curated_edges.json"))
    ds = _load(os.path.join(data, "perturbation_dataset.json"))
    if args.json:
        edges = cur.get("edges", [])
        print(json.dumps({"edges": len(edges), "tests": len(ds.get("perturbations", [])),
                          "nodes": len(cur.get("nodes", {})),
                          "shortcutIds": [e["eid"] for e in edges if shortcut_path(edges, e)]}))
        return 0
    if not (args.tests or args.edges):
        print("\n".join(checks(cur, ds)))
        return 0
    kind = "tests" if args.tests else "edges"
    pg = pages(record_lines(cur, ds, kind, args.ids), max(1, args.page_chars))
    if not pg:
        print(f"no {kind}")
        return 0
    n = min(max(1, args.page), len(pg))
    print("\n".join(pg[n - 1]))
    if len(pg) > 1:
        more = f"; next: --{kind} --page {n + 1}" if n < len(pg) else ""
        print(f"page {n}/{len(pg)}{more}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
