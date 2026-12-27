#!/usr/bin/env python3
"""
Network merge, name synchronisation: load the single-trait networks of one species and
list the node pairs that might be the same biological entity under different names.

The script only proposes. Exact-ID matches of equal type are settled automatically
(``auto == "same"``); pairs that must not be joined (two traits, environment nodes with
different wild-type values) are settled as ``"different"``; everything else is left to the
agent (``auto is None``).

    python3 Agent/shared/merge_names.py candidates --out <MERGED_DIR> <NET> <NET> ...

writes ``<MERGED_DIR>/data/name_candidates.json`` and ``data/node_table.json``. After the
name-sync agent has written ``data/name_decisions.json``:

    python3 Agent/shared/merge_names.py map <MERGED_DIR>

checks the decisions against the hard rules and writes ``data/name_map.json``. Each agent
decision echoes its candidate's ``members``: candidate IDs are positional and regenerated on
every run, so a decision file from an earlier run is refused rather than applied to other pairs.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set
import subprocess

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import best_model
import light_io
from check_network_structure import NAMING_REGEX
from provenance.resolve import CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED, normalise_status

JUDGEMENTS_GROUNDED = ("supported", "partial")
# Best first: the merged evidence row takes the best status among its sources' rows.
STATUS_RANK = (CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED)


def evidence_status(row: dict) -> str:
    """Normalised verification status of an evidence row ('' when it has none)."""
    return normalise_status(row.get("verification", ""))


def evidence_confirmed(row: dict) -> bool:
    """Does the row's evidence confirm its edge? The evidence reader judged it supported or
    partial, or the KEGG step grounded it in the species' reactions (status ``database``,
    kegg_ground.py: the reader's judgement is kept unchanged on such a row)."""
    return row.get("judgement") in JUDGEMENTS_GROUNDED or evidence_status(row) == DATABASE
MIN_TOKEN = 3                       # shorter name tokens ("of", "1") match by chance
_TOKEN_SPLIT = re.compile(r"[ ,;/()]+")
# A merged_id must be a node ID the pipeline accepts. Gene symbols have the widest rule
# (letters, digits, '_', '.', '-', starting with a letter); every node ID in the existing runs
# matches it, and the equation formulas use IDs verbatim, so whitespace or ';' would break them.
NODE_ID_RE = NAMING_REGEX["GENE"]


@dataclass
class SourceNet:
    run: str
    dir: Path
    abbr: str                       # set once all trait names are known (trait_abbreviations)
    phenotype: str
    species: str
    nodes: Dict[str, dict]          # id -> node, long keys
    edges: List[dict]
    equations: List[dict]
    tests: dict                     # the tests file as stored (short keys)
    held: Set[str] = field(default_factory=set)
    grounded_eids: Set[str] = field(default_factory=set)
    # data/curated_edges.json and data/evidence.json as stored; {} when the run lacks the file
    curated: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)


class SourceError(ValueError):
    """A source run cannot be read, or the runs cannot be merged together."""


def _read_optional(path: Path) -> dict:
    """A file a run may lack: missing gives {}. A file that is present but unreadable is an
    error, not an empty file: a corrupt evidence.json read as empty would silently drop every
    grounded edge from the sign-conflict rule."""
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SourceError(f"{path} is not valid JSON: {exc}")
    if not isinstance(data, dict):
        raise SourceError(f"{path}: expected a JSON object, found {type(data).__name__}")
    return data


def check_runs(runs: List[Path]) -> None:
    """Checks on the run list alone; the candidates step runs them before the agent is paid."""
    if len(runs) < 2:
        raise SourceError("a merge needs at least two networks")
    names = [Path(r).name for r in runs]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise SourceError(f"the same run is passed twice: {', '.join(dupes)}")


def check_species(nets: List["SourceNet"]) -> None:
    if len({n.species for n in nets}) > 1:
        raise SourceError("the networks are of different species: " + ", ".join(
            f"{n.run} ({n.species})" for n in nets))


def load_source(run_dir: Path) -> SourceNet:
    """Read the best model of a run (refined iteration if refinement ran)."""
    run_dir = Path(run_dir)
    paths = best_model.best_model(run_dir)
    net = light_io.load(str(paths.network))
    meta = net.get("metadata", {})
    evidence = _read_optional(run_dir / "data" / "evidence.json")
    curated = _read_optional(run_dir / "data" / "curated_edges.json")
    holdout = _read_optional(run_dir / "data" / "holdout.json")
    if not isinstance(evidence.get("edges", []), list):
        raise SourceError(f"{run_dir / 'data' / 'evidence.json'}: 'edges' must be a list")
    if not isinstance(holdout.get("held_out", []), list):
        raise SourceError(f"{run_dir / 'data' / 'holdout.json'}: 'held_out' must be a list")
    if not isinstance(curated.get("edges", []), list):
        raise SourceError(f"{run_dir / 'data' / 'curated_edges.json'}: 'edges' must be a list")
    for key, kind in (("perturbations", list), ("papers", dict)):
        if not isinstance(evidence.get(key, kind()), kind):
            raise SourceError(f"{run_dir / 'data' / 'evidence.json'}: '{key}' must be a "
                              f"{'list' if kind is list else 'JSON object'}")
    return SourceNet(
        run=run_dir.name, dir=run_dir, abbr="",
        phenotype=meta.get("phenotype_node") or meta.get("phenotype", ""),
        species=meta.get("species", ""),
        nodes={n["id"]: n for n in net.get("nodes", [])},
        edges=net.get("edges", []),
        equations=light_io.load(str(paths.equations)).get("equations", []),
        tests=light_io.read_raw(str(paths.tests), "reconciled"),
        held=set(holdout.get("held_out", [])),
        grounded_eids={e["eid"] for e in evidence.get("edges", [])
                       if evidence_confirmed(e)},
        curated=curated, evidence=evidence,
    )


def trait_abbreviations(phenotypes: List[str]) -> List[str]:
    """Initials of the words (Tiller_Number -> TN); a collision gets 2, 3, ... in input order."""
    seen: Dict[str, int] = {}
    out = []
    for name in phenotypes:
        base = "".join(w[0] for w in name.split("_") if w).upper()
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{base}{seen[base]}")
    return out


# ---------------------------------------------------------------------------
# candidate matching
# ---------------------------------------------------------------------------

def _tokens(node: dict) -> Set[str]:
    return {t.lower() for t in _TOKEN_SPLIT.split(node.get("full_name") or "")
            if len(t) >= MIN_TOKEN}


def _squash(name: str) -> str:
    return re.sub(r"[^0-9a-z]", "", name.lower())


def _strip_os(name: str) -> str:
    return name[2:] if name[:2].lower() == "os" and len(name) > 4 else name


def _name_codes(a: dict, b: dict) -> List[str]:
    """Codes from the two nodes' names alone."""
    ia, ib = a["id"], b["id"]
    if ia == ib:
        return ["exact_id"]
    codes = []
    if ia.lower() == ib.lower():
        codes.append("case")
    elif _strip_os(ia).lower() == _strip_os(ib).lower():
        codes.append("os_prefix")
    elif _squash(ia) == _squash(ib):
        codes.append("punct")
    if not codes:
        ta, tb = _tokens(a), _tokens(b)
        # Token against token would match every shared word ("grain", "number"), so a
        # token-token match must look like a gene symbol: a digit and a letter ("1.0" in two
        # environment full names is a scale, not a symbol).
        symbol_hits = {t for t in ta & tb
                       if any(c.isdigit() for c in t) and any(c.isalpha() for c in t)}
        if ib.lower() in ta or ia.lower() in tb or symbol_hits:
            codes.append("synonym")
    return codes


def _pair_codes(a: dict, b: dict) -> List[str]:
    codes = _name_codes(a, b)
    if not codes:
        return []
    ta, tb = a.get("type"), b.get("type")
    # an unlabelled wild type is unknown, not a different condition: only two labels that
    # differ keep ENVIRONMENT nodes apart
    if ta == "ENVIRONMENT" and tb == "ENVIRONMENT" and a.get("wild_type") and b.get("wild_type") \
            and set(a["wild_type"]) != set(b["wild_type"]):
        codes.append("env_wt_differs")
    if ta == "PHENOTYPE" and tb == "PHENOTYPE":
        codes.append("two_traits")
    elif "PHENOTYPE" in (ta, tb):
        codes.append("trait_inside")
    return codes


def _auto(a: dict, b: dict, codes: List[str]) -> Optional[str]:
    if "env_wt_differs" in codes or "two_traits" in codes:
        return "different"
    if "exact_id" in codes and a.get("type") == b.get("type"):
        return "same"
    return None


def find_candidates(nets: List[SourceNet]) -> List[dict]:
    """Every cross-network node pair with at least one matching code, in a stable order."""
    out: List[dict] = []
    for i, na in enumerate(nets):
        for nb in nets[i + 1:]:
            for a in na.nodes.values():
                for b in nb.nodes.values():
                    codes = _pair_codes(a, b)
                    if codes:
                        out.append({"cid": f"C{len(out) + 1:03d}",
                                    "members": [{"net": na.abbr, "id": a["id"]},
                                                {"net": nb.abbr, "id": b["id"]}],
                                    "codes": codes, "auto": _auto(a, b, codes)})
    return out


# ---------------------------------------------------------------------------
# name map
# ---------------------------------------------------------------------------

class NameMapError(ValueError):
    """The agent's decisions break a rule of the merge."""


UNDECIDED = "no decision: kept apart"
JOINED = "joined via other decisions"


def _entry_label(entry: dict) -> str:
    return entry.get("cid") or f"extra {entry['extra']}"


def _member_key(members: List[dict]) -> List[tuple]:
    """Members as an order-free key, so [{A, x}, {B, y}] equals [{B, y}, {A, x}]."""
    return sorted((m["net"], m["id"]) for m in members)


def _resolve_candidates(cands: List[dict], agent: Dict[str, dict]) -> List[dict]:
    """One decision entry per candidate: the script's ruling, unless the agent may change it."""
    out = []
    for c in cands:
        a, auto = agent.get(c["cid"]), c.get("auto")
        if auto == "different" and a and a["decision"] == "same":
            raise NameMapError(f"{c['cid']}: the script ruled these nodes different "
                               f"({', '.join(c['codes'])}); the agent cannot merge them")
        if auto == "same" and not (a and a["decision"] in ("different", "group")):
            # An agent 'same' on an auto 'same' still counts, so a conflicting merged_id is caught.
            a_same = a if a and a["decision"] == "same" else None
            merged = a_same["merged_id"] if a_same else c["members"][0]["id"]
            out.append({"cid": c["cid"], "members": c["members"], "decision": "same",
                        "merged_id": merged, "by": "agent" if a_same else "script",
                        "reason": a_same["reason"] if a_same else "exact ID, same type"})
        elif auto is not None and not a:
            out.append({"cid": c["cid"], "members": c["members"], "decision": auto,
                        "by": "script", "reason": "script: " + ", ".join(c["codes"])})
        elif a:
            out.append({"cid": c["cid"], "members": c["members"], "by": "agent",
                        **{k: a[k] for k in ("decision", "reason", "merged_id") if k in a}})
        elif auto == "different":     # auto different, agent said different/group
            out.append({"cid": c["cid"], "members": c["members"], "decision": "different",
                        "by": "script", "reason": "script: " + ", ".join(c["codes"])})
        else:
            out.append({"cid": c["cid"], "members": c["members"], "decision": "different",
                        "by": "script", "reason": UNDECIDED})
    return out


DECISIONS = ("same", "different", "group")


def _is_member_list(x) -> bool:
    return isinstance(x, list) and all(isinstance(m, dict) and "net" in m and "id" in m for m in x)


def _check_shape(decided: dict) -> None:
    """Reject malformed agent output with the entry named, not a bare KeyError."""
    for i, d in enumerate(decided["decisions"], 1):
        label = d.get("cid", f"decisions[{i}]") if isinstance(d, dict) else f"decisions[{i}]"
        if not isinstance(d, dict) or not isinstance(d.get("cid"), str):
            raise NameMapError(f"{label}: a decision needs a 'cid'")
        if not _is_member_list(d.get("members")):
            raise NameMapError(f"{label}: a decision needs 'members', the candidate's list of "
                               f"{{net, id}} copied from name_candidates.json")
        if d.get("decision") not in DECISIONS:
            raise NameMapError(f"{label}: 'decision' must be one of {', '.join(DECISIONS)}")
        if d["decision"] == "same" and not d.get("merged_id"):
            raise NameMapError(f"{label}: 'same' needs a merged_id")
    for i, x in enumerate(decided["extra"], 1):
        label = f"extra {i}"
        if not isinstance(x, dict) or not _is_member_list(x.get("members")):
            raise NameMapError(f"{label}: needs 'members', a list of {{net, id}}")
        if x.get("decision") not in DECISIONS:
            raise NameMapError(f"{label}: 'decision' must be one of {', '.join(DECISIONS)}")


def _read_required(path: Path):
    """The map's inputs are never optional: a missing or corrupt file is an error, so a
    trailing comma in name_decisions.json cannot silently keep every pair apart."""
    if not path.is_file():
        raise NameMapError(f"{path} is missing")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise NameMapError(f"{path} is not valid JSON: {exc}")


def _read_map_inputs(data: Path):
    """(name_candidates, node_table, name_decisions), each checked for its top-level shape."""
    cpath, tpath, dpath = (data / "name_candidates.json", data / "node_table.json",
                           data / "name_decisions.json")
    cand_file = _read_required(cpath)
    if not isinstance(cand_file, dict) or not isinstance(cand_file.get("networks"), dict) \
            or not isinstance(cand_file.get("candidates"), list):
        raise NameMapError(f"{cpath}: needs 'networks' (an object) and 'candidates' (a list)")
    table = _read_required(tpath)
    if not isinstance(table, dict) or not all(
            isinstance(rows, list) and all(isinstance(n, dict) and "id" in n for n in rows)
            for rows in table.values()):
        raise NameMapError(f"{tpath}: needs, per network, a list of nodes with an 'id'")
    if set(table) != set(cand_file["networks"]):
        raise NameMapError(f"{tpath} is for networks {sorted(table)}, {cpath} for "
                           f"{sorted(cand_file['networks'])}")
    decided = _read_required(dpath)
    if not isinstance(decided, dict) or not isinstance(decided.get("decisions"), list) \
            or not isinstance(decided.get("extra", []), list):
        raise NameMapError(f"{dpath}: needs 'decisions' (a list) and, if given, 'extra' (a list)")
    decided.setdefault("extra", [])
    return cand_file, table, decided


def build_name_map(merged_dir: Path) -> dict:
    """Combine the script's rulings and the agent's decisions into per-network renames."""
    cand_file, table, decided = _read_map_inputs(Path(merged_dir) / "data")
    _check_shape(decided)
    cands = cand_file["candidates"]
    node = {(abbr, n["id"]): n for abbr, rows in table.items() for n in rows}

    by_cid = {c["cid"]: c for c in cands}
    agent: Dict[str, dict] = {}
    for d in decided["decisions"]:
        if d["cid"] not in by_cid:
            raise NameMapError(f"unknown cid {d['cid']!r} in name_decisions.json")
        if d["cid"] in agent:
            raise NameMapError(f"{d['cid']} is decided twice in name_decisions.json")
        # Candidate IDs are positional: a decision from an earlier run may name other nodes.
        if _member_key(d["members"]) != _member_key(by_cid[d["cid"]]["members"]):
            raise NameMapError(
                f"{d['cid']}: the decision is for {_member_key(d['members'])} but the candidate "
                f"is {_member_key(by_cid[d['cid']]['members'])} (decisions from another run?)")
        agent[d["cid"]] = d
    entries = _resolve_candidates(cands, agent)
    for i, x in enumerate(decided["extra"], 1):
        entries.append({"extra": i, "members": x["members"], "decision": x["decision"],
                        "by": "agent", "reason": x.get("reason", ""),
                        **({"merged_id": x["merged_id"]} if "merged_id" in x else {})})

    for e in entries:
        for m in e["members"]:
            if (m["net"], m["id"]) not in node:
                raise NameMapError(f"{_entry_label(e)}: unknown node {m['id']!r} in {m['net']}")
        if e["decision"] not in DECISIONS:
            raise NameMapError(f"{_entry_label(e)}: unknown decision {e['decision']!r}")
        if e["decision"] == "same":
            mid = e.get("merged_id")
            if not mid:
                raise NameMapError(f"{_entry_label(e)}: 'same' needs a merged_id")
            if not isinstance(mid, str) or not NODE_ID_RE.fullmatch(mid):
                raise NameMapError(f"{_entry_label(e)}: merged_id {mid!r} is not a legal node ID "
                                   f"(a letter, then letters, digits, '_', '.' or '-')")

    # Combine every 'same' transitively: one ID shared by three networks gives three
    # pairwise candidates but one merged node.
    parent: Dict[tuple, tuple] = {}

    def find(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def keys(e):
        return [(m["net"], m["id"]) for m in e["members"]]

    for e in entries:
        if e["decision"] == "same":
            ks = keys(e)
            for k in ks[1:]:
                parent[find(k)] = find(ks[0])
    # Ruling J: a candidate nobody decided whose nodes other decisions joined is part of that
    # node (A:GHD7-C:Ghd7 when A-B and B-C are same), not a kept-apart pair to refuse.
    for e in entries:
        if e["decision"] == "different" and e["reason"] == UNDECIDED and e["by"] == "script":
            ks = keys(e)
            if all(k in parent for k in ks) and len({find(k) for k in ks}) == 1:
                e.update(decision="same", reason=JOINED)

    sets: Dict[tuple, dict] = {}
    for e in entries:
        if e["decision"] == "same":
            s = sets.setdefault(find(keys(e)[0]), {"entries": [], "nodes": set()})
            s["entries"].append(e)
            s["nodes"].update(keys(e))

    # One merged_id per set. An agent's choice replaces the script's exact-match default (the
    # shared ID of an auto 'same'); only two agent choices that disagree are an error.
    for s in sets.values():
        chosen = [e for e in s["entries"] if e["by"] == "agent"] or \
                 [e for e in s["entries"] if e.get("merged_id")]
        first = chosen[0]
        for e in chosen[1:]:
            if e["merged_id"] != first["merged_id"]:
                raise NameMapError(f"{_entry_label(first)} and {_entry_label(e)} join the same "
                                   f"nodes under different merged_ids "
                                   f"({first['merged_id']!r} vs {e['merged_id']!r})")
        s["merged_id"] = first["merged_id"]
        for e in s["entries"]:
            e["merged_id"] = s["merged_id"]

    # A kept-apart decision cannot hold inside a set that other decisions joined.
    for e in entries:
        if e["decision"] == "same":
            continue
        roots = [find(k) for k in keys(e) if k in parent]
        for r in set(roots):
            if roots.count(r) > 1:
                raise NameMapError(
                    f"{_entry_label(e)}: decided {e['decision']} but its nodes are joined by "
                    f"{', '.join(_entry_label(x) for x in sets[r]['entries'])}")

    for s in sets.values():
        label = " / ".join(_entry_label(e) for e in s["entries"])
        nets = [n for n, _ in s["nodes"]]
        if len(set(nets)) < len(nets):
            raise NameMapError(f"{label}: two nodes of one network would merge")
        traits = [k for k in s["nodes"] if node[k].get("type") == "PHENOTYPE"]
        if len(traits) > 1:
            raise NameMapError(f"{label}: two PHENOTYPE nodes cannot merge")
        # Ruling L: a trait keeps its ID (tests, metadata and the user know it by that name).
        if traits and s["merged_id"] != traits[0][1]:
            raise NameMapError(f"{label}: merged_id {s['merged_id']!r} would rename the PHENOTYPE "
                               f"node {traits[0][1]} of {traits[0][0]}; PHENOTYPE nodes are never "
                               f"renamed, so merge into {traits[0][1]!r}")
        wts = {tuple(sorted(node[k]["wild_type"])) for k in s["nodes"]
               if node[k].get("type") == "ENVIRONMENT" and node[k].get("wild_type")}
        if len(wts) > 1:
            raise NameMapError(f"{label}: ENVIRONMENT nodes with different wild_type cannot merge")

    rename: Dict[str, Dict[str, str]] = {abbr: {} for abbr in cand_file["networks"]}
    for s in sets.values():
        for net, old in s["nodes"]:
            rename[net][old] = s["merged_id"]
    # Kept-apart nodes that share an ID get the network abbreviation so the merged network can
    # hold both; a PHENOTYPE node is never renamed (ruling L), so only its partner is suffixed.
    for e in entries:
        if e["decision"] == "same":
            continue
        ids = [m["id"] for m in e["members"]]
        for m in e["members"]:
            k = (m["net"], m["id"])
            if ids.count(m["id"]) > 1 and k not in parent \
                    and node[k].get("type") != "PHENOTYPE":
                rename[m["net"]][m["id"]] = f"{m['id']}_{m['net']}"

    # Every final ID names one merged node: catches a merged_id that is another node's ID, two
    # sets merging into one ID, a suffixed X_A meeting an existing X_A, and two traits that
    # share an ID and cannot be renamed apart.
    owners: Dict[str, Dict[tuple, List[tuple]]] = {}
    for k in node:
        final = rename.get(k[0], {}).get(k[1], k[1])
        owners.setdefault(final, {}).setdefault(find(k) if k in parent else k, []).append(k)
    for final, groups in owners.items():
        if len(groups) > 1:
            parts = []
            for root, ks in groups.items():
                text = " + ".join(f"{n}:{i}" for n, i in sorted(ks))
                if root in sets:
                    text += f" ({' / '.join(_entry_label(e) for e in sets[root]['entries'])})"
                parts.append(text)
            raise NameMapError(f"final ID {final!r} would name {len(groups)} different nodes: "
                               + "; ".join(parts))

    return {"networks": cand_file["networks"], "rename": rename, "decisions": entries}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _node_table(net: SourceNet) -> List[dict]:
    path = net.dir / "network" / "node_annotations.json"
    ann = _read_optional(path).get("annotations", [])
    if not isinstance(ann, list) or not all(isinstance(a, dict) for a in ann):
        raise SourceError(f"{path}: 'annotations' must be a list of objects")
    desc = {a.get("n"): a.get("desc", "") for a in ann}
    return [{"id": n["id"], "type": n.get("type"), "full_name": n.get("full_name", ""),
             "description": desc.get(n["id"], ""), "wild_type": n.get("wild_type"),
             "members": n.get("members")} for n in net.nodes.values()]


# Node types a name sync may find under another name in another network: genes and what is
# built from them. Hormones, metabolites, processes and environments keep the exact-name route.
INDEX_TYPES = ("GENE", "PROTEIN_COMPLEX", "REGULATORY_RNA")


def describe_candidates(candidates: List[dict], table: Dict[str, List[dict]]) -> List[dict]:
    """Each candidate with ``about``: its members' type, full name and description, so the
    name-sync agent judges every pair with them in front of it (2026-11-26: an agent that
    never opened node_table.json kept established synonyms apart). ``members`` is untouched:
    the map checks decisions against it."""
    rows = {(abbr, r["id"]): r for abbr, rs in table.items() for r in rs}
    out = []
    for c in candidates:
        about = []
        for m in c["members"]:
            r = rows.get((m["net"], m["id"]), {})
            about.append({"net": m["net"], "id": m["id"], "type": r.get("type"),
                          "full_name": r.get("full_name", ""),
                          "description": r.get("description", "")})
        out.append({**c, "about": about})
    return out


def gene_index(table: Dict[str, List[dict]]) -> List[dict]:
    """Every gene-like node of every network, one short row each, for the agent's search for
    pairs no name rule lists (an allele, mutant or QTL name against the gene symbol)."""
    return [{"net": abbr, "id": r["id"], "type": r.get("type"), "full_name": r.get("full_name", "")}
            for abbr, rs in table.items() for r in rs if r.get("type") in INDEX_TYPES]


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("candidates", help="list candidate node matches across networks")
    c.add_argument("--out", required=True, help="the merged network folder")
    c.add_argument("nets", nargs="+", help="run folders of the single-trait networks")
    m = sub.add_parser("map", help="turn the agent's name decisions into the name map")
    m.add_argument("merged_dir", help="the merged network folder")
    args = ap.parse_args(argv)

    if args.cmd == "map":
        try:
            name_map = build_name_map(Path(args.merged_dir))
        except NameMapError as exc:
            print(f"name map refused: {exc}", file=sys.stderr)
            return 1
        (Path(args.merged_dir) / "data" / "name_map.json").write_text(
            json.dumps(name_map, indent=1), encoding="utf-8")
        return 0

    # The merge step repeats these checks; running them here refuses a bad run list before
    # the name-sync agent spends budget on it.
    try:
        check_runs([Path(p) for p in args.nets])
        nets = [load_source(Path(p)) for p in args.nets]
        check_species(nets)
        for net, abbr in zip(nets, trait_abbreviations([n.phenotype for n in nets])):
            net.abbr = abbr
        candidates = find_candidates(nets)
        table = {n.abbr: _node_table(n) for n in nets}
    except SourceError as exc:
        print(f"candidates refused: {exc}", file=sys.stderr)
        return 1
    data = Path(args.out) / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "name_candidates.json").write_text(json.dumps(
        {"networks": {n.abbr: n.run for n in nets},
         "candidates": describe_candidates(candidates, table),
         "gene_index": gene_index(table)},
        indent=1), encoding="utf-8")
    (data / "node_table.json").write_text(json.dumps(table, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
