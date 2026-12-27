"""Apply a focused review of selected linking edges using their archived evidence.

    python Agent/shared/apply_linking_review.py <NET>

Read data/linking_retest_input.json and data/linking_retest_parts/review_*.json.
Validate the selection, exact saved quotations, endpoints and all decisions before
passing scoped edits to the native Step 1 editor. The original proposals and
review parts remain available for scientific review.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # The existing CLI convention needs local imports and the active Python environment.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import step1_edit
from merge_step1_parts import _dump, _load
from provenance.litapi import bare_doi


def normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def build_edits(data: Path, review: dict, decisions: list[dict], cur: dict) -> tuple[dict, dict]:
    cases = {case["edge"]["eid"]: case for case in review["cases"]}
    current = {edge["eid"]: edge for edge in cur["edges"]}
    if not cases or len(cases) != len(review["cases"]):
        raise ValueError("review selection is empty or contains repeated edge IDs")
    if any(current.get(eid) != case["edge"] for eid, case in cases.items()):
        raise ValueError("a reviewed edge changed before adjudication")
    if {decision.get("eid") for decision in decisions} != set(cases) or len(decisions) != len(cases):
        raise ValueError("every selected edge requires exactly one decision")
    edits = {"remove_edges": [], "set_edges": {}, "merge_edges": {}}
    outcomes = {"retain": 0, "revise": 0, "unresolved": 0, "mapping": 0}
    rows = []
    phenotype = cur.get("metadata", {}).get("phenotype_node")
    final_edges = {eid: edge for eid, edge in current.items() if eid not in cases}

    for decision in decisions:
        eid, outcome = decision["eid"], decision.get("outcome")
        if outcome not in outcomes or not str(decision.get("reason", "")).strip():
            raise ValueError(f"{eid}: invalid outcome or missing scientific reason")
        original = cases[eid]["edge"]
        updated = None
        if outcome == "retain" and decision.get("edge"):
            raise ValueError(f"{eid}: a retained proposal must not supply replacement fields")
        if outcome in {"retain", "revise"}:
            edge = original if outcome == "retain" else decision.get("edge")
            if not isinstance(edge, dict):
                raise ValueError(f"{eid}: a revision requires all edge fields")
            if outcome == "revise" and set(edge) != {"s", "t", "x", "d", "qt"}:
                raise ValueError(f"{eid}: a revision must supply s,t,x,d,qt")
            if edge.get("s") != original["s"] or edge.get("t") not in cur["nodes"] or edge.get("t") in {phenotype, edge.get("s")} or edge.get("x") not in (-1, 1):
                raise ValueError(f"{eid}: unsupported source, target or sign")
            if bare_doi(edge.get("d", "")).lower() != bare_doi(original["d"]).lower():
                raise ValueError(f"{eid}: the controlled retest must use the original paper")
            bundle = review["sources"].get(bare_doi(edge["d"]).lower(), {})
            passages = list(bundle.get("passages", []))
            for filename in bundle.get("resultsFiles", []):
                source = (data / filename).resolve()
                if not source.is_relative_to((data / "results_text").resolve()):
                    raise ValueError(f"{eid}: invalid source path")
                passages.append(source.read_text(encoding="utf-8"))
            quote = normalize(edge.get("qt", ""))
            if not quote or not any(quote in normalize(passage) for passage in passages):
                raise ValueError(f"{eid}: selected quotation is not verbatim in the saved source")
            updated = {"eid": eid, **{key: edge[key] for key in ("s", "t", "x", "d", "qt")}}
            final_edges[eid] = updated
            if outcome == "revise":
                edits["set_edges"][eid] = {key: updated[key] for key in ("s", "t", "x", "d", "qt")}
        else:
            if decision.get("edge"):
                raise ValueError(f"{eid}: a withdrawn proposal must not supply a replacement edge")
            edits["remove_edges"].append(eid)
        outcomes[outcome] += 1
        rows.append({**decision, "original": original, "result": updated})

    # Preserve unrelated existing records if a corrected relationship already exists.
    by_key = {}
    for eid, edge in final_edges.items():
        key = (edge["s"], edge["t"], edge["x"])
        existing = by_key.get(key)
        if existing and eid in cases:
            edits["merge_edges"][eid] = existing
            edits["set_edges"].pop(eid, None)
            next(row for row in rows if row["eid"] == eid)["mergedInto"] = existing
        elif not existing:
            by_key[key] = eid
    return edits, {"total": len(cases), "reviewed": len(rows), **outcomes, "merged": len(edits["merge_edges"]), "records": rows}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("net")
    args = parser.parse_args(argv)
    data = Path(args.net) / "data"
    try:
        review = _load(data / "linking_retest_input.json")
        decisions = []
        for file in sorted((data / "linking_retest_parts").glob("review_*.json")):
            decisions.extend(_load(file)["decisions"])
        cur = _load(data / "curated_edges.json")
        edits, report = build_edits(data, review, decisions, cur)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Linking review rejected: {exc}")
        return 1
    _dump(str(data / "linking_retest_edits.json"), edits)
    status = step1_edit.main([args.net, str(data / "linking_retest_edits.json")])
    if status:
        return status
    final = _load(data / "curated_edges.json")
    report.update({"beforeEdges": len(cur["edges"]), "afterEdges": len(final["edges"])})
    _dump(str(data / "linking_retest_review.json"), report)
    print(json.dumps({k: v for k, v in report.items() if k != "records"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
