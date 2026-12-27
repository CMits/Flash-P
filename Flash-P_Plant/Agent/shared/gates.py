"""Environment gates: a gene's effect (gene level) or one edge (edge level) that acts only under a
named state of one ENVIRONMENT node.

A gate is stored in ``network.json`` → ``gates`` (short keys, LEXICON.md):

    {"gid": "G001", "n": "ZmPRR37", "e": "Photoperiod", "on": "Long_Day", "ev": "pair",
     "d": "10.xxxx/...", "tests": ["T025", "T091"]}           gene level, from two same-paper tests
    {"gid": "G002", "s": "FLO11", "t": "Starch", "e": "High_Temperature", "on": "heat",
     "ev": "sentence", "d": "...", "qt": "..."}                 edge level, from a sentence naming the route

A gate stores the condition's name and its evidence, never numbers: the levels at which it is open
and closed are read from how Step 3 encoded the evidence tests (``resolve_levels``), so a gate
cannot disagree with the tests' encoding. Openness is graded in log space between the two levels
and capped at each (``openness``). How the model uses it: ``ode_validator.GatedSimulator``.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple, Union

ENVIRONMENT_TYPES = {"E", "ENVIRONMENT"}
FLOOR = 0.01            # the activator floor: a level of 0 is read as this in log space


@dataclass(frozen=True)
class Gate:
    gid: str
    env: str
    on: str
    node: Optional[str] = None          # gene level: every outgoing edge of this node
    source: Optional[str] = None        # edge level: the edge source -> target only
    target: Optional[str] = None
    ev: str = "pair"                    # evidence: "pair" (two same-paper tests) or "sentence"
    doi: str = ""
    tests: Tuple[str, ...] = ()
    quote: str = ""


@dataclass(frozen=True)
class ResolvedGate(Gate):
    open_value: float = 1.0             # the gating node's value where the gate is fully open
    closed_value: float = 1.0           # ... and fully closed


def _first(rec: dict, *keys: str, default=None):
    for k in keys:
        if k in rec and rec[k] not in (None, ""):
            return rec[k]
    return default


def gate_from_record(rec: dict) -> Gate:
    return Gate(gid=str(_first(rec, "gid", "gate_id", default="")),
                env=str(_first(rec, "e", "env", default="")),
                on=str(_first(rec, "on", default="")),
                node=_first(rec, "n", "node"),
                source=_first(rec, "s", "source"),
                target=_first(rec, "t", "target"),
                ev=str(_first(rec, "ev", "evidence", default="pair")),
                doi=str(_first(rec, "d", "doi", default="")),
                tests=tuple(_first(rec, "tests", default=()) or ()),
                quote=str(_first(rec, "qt", "quote", default="")))


def load_gates(network_json_path: Union[str, Path]) -> List[Gate]:
    """The gates of a network.json (or a refinement network snapshot); [] when it has none."""
    import light_io                       # BOM- and TOON-safe, as every non-load reader should be
    p = Path(network_json_path)
    if not p.is_file():
        return []
    data = light_io.read_raw(str(p))
    return [gate_from_record(r) for r in (data.get("gates") or [])]


def env_value(node: str, mods: Dict[str, float], supply: Dict[str, float], floor: float = FLOOR) -> float:
    """An ENVIRONMENT node's value in a run: its modifier times (1 + supply), each floored as the
    log-linear solver floors them. A node the run does not name is at wild type (1.0)."""
    return max(mods.get(node, 1.0), floor) * max(1.0 + supply.get(node, 0.0), floor)


def openness(value: float, open_value: float, closed_value: float) -> float:
    """g in [0, 1]: 0 at (or beyond) the closed level, 1 at (or beyond) the open level, linear in
    log space between them."""
    lo, lc, lv = math.log(open_value), math.log(closed_value), math.log(value)
    if lo == lc:
        raise ValueError("a gate's open and closed levels must differ")
    return min(1.0, max(0.0, (lv - lc) / (lo - lc)))


def _node_types(network: dict) -> Dict[str, str]:
    return {n["id"]: str(n.get("ty") or n.get("type") or "").upper() for n in network.get("nodes") or []}


def _edges(network: dict) -> Set[Tuple[str, str]]:
    return {(e.get("s", e.get("source")), e.get("t", e.get("target"))) for e in network.get("edges") or []}


def _test_env_value(test: dict, env: str) -> float:
    return env_value(env, test.get("m") or {}, test.get("exo") or {})


def resolve_levels(gates: List[Gate], tests: List[dict], network: dict
                   ) -> Tuple[List[ResolvedGate], List[dict]]:
    """Each gate with the gating node's open and closed values, read from the encoded evidence
    tests: the test whose phenotype changed gives the open value, the no-change test the closed
    value. Gates that cannot be resolved come back as ``{"gid", "reason"}``."""
    types = _node_types(network)
    by_id = {str(t.get("id")): t for t in tests}
    resolved, skipped = [], []

    def skip(g, why):
        skipped.append({"gid": g.gid, "reason": why})

    for g in gates:
        if g.env not in types:
            skip(g, f"gating node {g.env} is not in the network")
            continue
        if types[g.env] not in ENVIRONMENT_TYPES:
            skip(g, f"gating node {g.env} is not an ENVIRONMENT node")
            continue
        if any(t == g.env for _s, t in _edges(network)):
            # its value would come from the solve, not from the test (spec §2: no gates on regulated nodes)
            skip(g, f"gating node {g.env} is regulated in the network")
            continue
        if g.node is not None:
            if g.node not in types:
                skip(g, f"gated node {g.node} is not in the network")
                continue
        elif (g.source, g.target) not in _edges(network):
            skip(g, f"gated edge {g.source} -> {g.target} is not in the network")
            continue
        if g.ev != "pair":
            skip(g, "sentence gates resolve in Plan 2")
            continue
        pair = [by_id.get(t) for t in g.tests]
        if len(pair) != 2 or None in pair:
            skip(g, "an evidence test is missing")
            continue
        nc = [str(t.get("ed")).lower() == "nc" for t in pair]
        if sum(nc) != 1:
            skip(g, "the evidence tests are not one change and one no change")
            continue
        changed, unchanged = (pair[1], pair[0]) if nc[0] else (pair[0], pair[1])
        open_v, closed_v = _test_env_value(changed, g.env), _test_env_value(unchanged, g.env)
        if open_v == closed_v:
            skip(g, f"both evidence tests have {g.env} at {open_v}")
            continue
        resolved.append(ResolvedGate(**{**g.__dict__, "open_value": open_v, "closed_value": closed_v}))
    return resolved, skipped


def _id_key(tid: str):
    m = re.search(r"\d+", tid)
    return (int(m.group()) if m else 0, tid)


def find_gate_pairs(tests: List[dict], env_nodes: Set[str], held: Set[str],
                    wt_names: Dict[str, str]) -> List[dict]:
    """Candidate gene-level gates from same-paper pairs of shown tests: one gene perturbation under
    the wild-type condition (``cb`` WT, no ENVIRONMENT node changed, no supply) and the same
    perturbation within one non-wild-type condition of one ENVIRONMENT node (``cb`` condition),
    the phenotype changed in exactly one of them. Held-back and duplicate tests never count."""
    def usable(t):
        tid = str(t.get("id"))
        fl = t.get("fl") or []
        return tid not in held and not any(str(f).startswith("duplicate_of") for f in fl)

    def gene_sig(t):
        sig = tuple(sorted((k, v) for k, v in (t.get("m") or {}).items() if k not in env_nodes and v != 1.0))
        return sig if len(sig) == 1 else None

    def env_changed(t):
        m, exo = t.get("m") or {}, t.get("exo") or {}
        return sorted({k for k, v in m.items() if k in env_nodes and v != 1.0} | {k for k in exo if k in env_nodes})

    wt_side, cond_side = {}, {}
    for t in sorted(tests, key=lambda x: _id_key(str(x.get("id")))):
        sig = gene_sig(t)
        if not usable(t) or sig is None or str(t.get("ed")).lower() not in ("up", "dn", "nc"):
            continue
        exo = t.get("exo") or {}
        envs = env_changed(t)
        if str(t.get("cb")) == "WT" and not envs and not exo:
            wt_side.setdefault(sig, []).append(t)
        elif str(t.get("cb")) == "condition" and len(envs) == 1 and set(exo) <= set(envs):
            cond_side.setdefault((sig, envs[0]), []).append(t)

    out, seen = [], set()
    for (sig, env), conds in sorted(cond_side.items(), key=lambda kv: _id_key(str(kv[1][0].get("id")))):
        gene = sig[0][0]
        if (gene, env) in seen:
            continue
        for c in conds:
            pick = None
            for w in wt_side.get(sig, []):
                same_doi = str(w.get("d", "")).lower() == str(c.get("d", "")).lower() != ""
                if same_doi and (str(w.get("ed")).lower() == "nc") != (str(c.get("ed")).lower() == "nc"):
                    pick = w
                    break
            if pick is None:
                continue
            if str(c.get("ed")).lower() != "nc":
                parts = [p for p in re.split(r"\s*\+\s*", str(c.get("g") or "")) if p]
                on = " + ".join(parts[1:]) or env
            else:
                on = wt_names.get(env, "Wild_Type")
            seen.add((gene, env))
            out.append({"n": gene, "e": env, "on": on, "ev": "pair", "d": c.get("d", ""),
                        "tests": [str(pick.get("id")), str(c.get("id"))]})
            break
    out.sort(key=lambda g: _id_key(g["tests"][0]))
    for i, g in enumerate(out, 1):
        g["gid"] = f"G{i:03d}"
    return [{"gid": g["gid"], **{k: v for k, v in g.items() if k != "gid"}} for g in out]
