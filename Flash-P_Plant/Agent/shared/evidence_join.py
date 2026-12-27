"""
Join network or curated edges to their records in ``data/evidence.json``.

One implementation, used by ``check_network_structure.py`` (check 6),
``export_supplementary.py`` (Tables S1-S3), ``network_to_cytoscape.py`` (edge
evidence attribute) and ``network_to_studio.py`` (console summary).

The join key is (source, target, sign), upper-cased, because an edge id is not
guaranteed to survive from ``curated_edges.json`` to ``network.json`` (BUILDER
keeps the curated id, but older networks renumbered). Several evidence
records can share a key (the same interaction curated from two papers). The
record whose DOI equals the edge's DOI wins — its ``doi``, or for a substitution the
cited ``previous_doi`` (``--apply`` never replaces the cited DOI); failing that, the
record with the best status (co-mentioned > substituted > database > ungrounded), first in file
order on ties.

A composite or family node (``mb``: its members, PIPELINE_REFERENCE *Composite nodes*)
has no evidence of its own: curation records its members. When an edge has no direct
record and an endpoint is a composite, the join looks up every member substitution
(source member x target member; a plain endpoint stands for itself) and keeps the best
status found, first in member order on ties.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import light_io
from provenance.resolve import CO_MENTIONED, DATABASE, SUBSTITUTED, UNGROUNDED, normalise_status

_STATUS_RANK = {CO_MENTIONED: 0, SUBSTITUTED: 1, DATABASE: 2, UNGROUNDED: 3}

Key = Tuple[str, str, int]


def load_evidence(network_dir: Path) -> Optional[Dict[str, Any]]:
    """``<network_dir>/data/evidence.json`` as a dict; None if absent or unreadable."""
    ev_file = Path(network_dir) / "data" / "evidence.json"
    if not ev_file.exists():
        return None
    try:
        ev = json.loads(ev_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return ev if isinstance(ev, dict) else None


def edge_key(source: Any, target: Any, sign: Any) -> Key:
    try:
        s = 1 if int(sign or 0) >= 0 else -1
    except (TypeError, ValueError):
        s = 1
    return (str(source).upper(), str(target).upper(), s)


def index_edges(ev: Optional[Dict[str, Any]]) -> Dict[Key, List[Dict[str, Any]]]:
    """Evidence edge records grouped by join key, file order preserved."""
    by_key: Dict[Key, List[Dict[str, Any]]] = {}
    for r in (ev or {}).get("edges", []) or []:
        if isinstance(r, dict):
            by_key.setdefault(edge_key(r.get("s"), r.get("t"), r.get("x")), []).append(r)
    return by_key


def _bare(doi: Any) -> str:
    return str(doi or "").strip().lower()


def pick_record(candidates: List[Dict[str, Any]], doi: str) -> Optional[Dict[str, Any]]:
    """DOI match first (the row's DOI or the cited one it substituted), else best
    status (stable: first record wins a tie)."""
    if not candidates:
        return None
    want = _bare(doi)
    if want:
        for r in candidates:
            if want in (_bare(r.get("doi")), _bare(r.get("previous_doi"))):
                return r
    return min(candidates,
               key=lambda r: _STATUS_RANK.get(normalise_status(r.get("verification", "")), 3))


def members_of(nodes: Optional[List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    """{node id: member ids} for the composite nodes (``mb`` short key, ``members`` long)."""
    out: Dict[str, List[str]] = {}
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        mb = n.get("members", n.get("mb")) or []
        ids = [str(m).strip() for m in mb if str(m).strip()] if isinstance(mb, list) else []
        if ids:
            out[str(n.get("id", ""))] = ids
    return out


def aliases_of(nodes: Optional[List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    """{node id: alias ids} for nodes that list aliases (``al`` short key, ``aliases`` long):
    curated nodes that are the same gene under another name (BUILDER_AGENT.md §9.1)."""
    out: Dict[str, List[str]] = {}
    for n in nodes or []:
        if not isinstance(n, dict):
            continue
        al = n.get("aliases", n.get("al")) or []
        ids = [str(a).strip() for a in al if str(a).strip()] if isinstance(al, list) else []
        if ids:
            out[str(n.get("id", ""))] = ids
    return out


def grounding_sets(nodes: Optional[List[Dict[str, Any]]]) -> Dict[str, List[str]]:
    """{node id: the curated names its edges are grounded through}: a composite's members, and
    for a node with aliases the node itself followed by its aliases (it is curated under its own
    name too). Pass as ``members`` to ``match_edge_detail``; a direct match is always tried first."""
    out = {k: list(v) for k, v in members_of(nodes).items()}
    for node, als in aliases_of(nodes).items():
        base = out.get(node) or [node]
        out[node] = base + [a for a in als if a not in base]
    return out


def match_edge_detail(edge: Dict[str, Any],
                      by_key: Dict[Key, List[Dict[str, Any]]],
                      members: Optional[Dict[str, List[str]]] = None,
                      ) -> Tuple[Optional[Dict[str, Any]], Optional[Tuple[str, str]]]:
    """(record, (member_source, member_target)) for one edge; the pair is None for a
    direct match or no match. Accepts long keys source/target/sign or short s/t/x."""
    s = edge.get("source", edge.get("s"))
    t = edge.get("target", edge.get("t"))
    x = edge.get("sign", edge.get("x"))
    doi = light_io.get_doi(edge)
    direct = pick_record(by_key.get(edge_key(s, t, x), []), doi)
    if direct is not None or not members:
        return direct, None
    upper = {str(k).upper(): v for k, v in members.items()}
    s_mb, t_mb = upper.get(str(s).upper()), upper.get(str(t).upper())
    if not s_mb and not t_mb:
        return None, None
    best, via, best_rank = None, None, None
    for ms in s_mb or [str(s)]:
        for mt in t_mb or [str(t)]:
            rec = pick_record(by_key.get(edge_key(ms, mt, x), []), doi)
            if rec is None:
                continue
            rank = _STATUS_RANK.get(status_of(rec), 3)
            if best_rank is None or rank < best_rank:          # strict: first wins a tie
                best, via, best_rank = rec, (ms, mt), rank
    return best, via


def match_edge(edge: Dict[str, Any],
               by_key: Dict[Key, List[Dict[str, Any]]],
               members: Optional[Dict[str, List[str]]] = None) -> Optional[Dict[str, Any]]:
    """The evidence record for one edge (long keys source/target/sign or short s/t/x);
    with ``members``, a composite endpoint is resolved through its members."""
    return match_edge_detail(edge, by_key, members)[0]


def sentence_for(rec: Optional[Dict[str, Any]], doi: str) -> str:
    """The record's supporting sentence, but only when it comes from ``doi``, the paper
    the edge/test cites. A substituted record's sentence is from a different paper (its
    ``doi``; the cited one is ``previous_doi``), so printing it beside the cited DOI
    would attribute it to the wrong paper. No DOI to compare with -> the sentence."""
    s = (rec or {}).get("evidence", "")
    if not isinstance(s, str) or not s:
        return ""
    if doi and _bare(rec.get("doi")) != _bare(doi):
        return ""
    return s


def substitute_doi(rec: Optional[Dict[str, Any]], doi: str) -> str:
    """The substitute paper's DOI when the record is substituted away from ``doi``, else ''."""
    if rec is None or normalise_status(rec.get("verification", "")) != SUBSTITUTED:
        return ""
    sub = str(rec.get("doi") or "")
    return sub if _bare(sub) != _bare(doi) else ""


def status_of(rec: Optional[Dict[str, Any]]) -> str:
    """Normalised status of a record; a record without one counts as ungrounded, no record -> ''."""
    if rec is None:
        return ""
    return normalise_status(rec.get("verification", "")) or UNGROUNDED
