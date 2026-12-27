"""
The tests the BUILDER (Step 2) builds with, minus a held-back fifth. The JUDGE (Step 2.5) sees no tests.

    python Agent/shared/builder_tests.py <NET>

On its first run it draws the held-back fifth of ``data/perturbation_dataset.json`` and writes
``data/holdout.json``: within each observed direction (up, dn, nc), the 20% of test IDs with the
lowest SHA-256 hash, so the draw is reproducible and never changes afterwards. Then it prints the
other tests, one per line:

    T012 | d14 (d14-1) | knockout | up | Oryza sativa | [D14: linked]

with, for each gene in the test (never a treatment), how ``curated_edges.json`` links it:
``linked`` (a grounded edge to a node other than the PHENOTYPE node, and a path of usable
curated edges from the gene to the PHENOTYPE node, ``linking_check.usable_graph``),
``no usable path onward from X`` (the first holds, but every usable path from the gene stops at
X), ``ungrounded link only`` (such an edge exists but Step 1.6 flagged it ``v: "q"``),
``phenotype edge only``, ``no curated edge`` or ``no curated node``. Held-back tests are never
printed. Ungrounded non-held-back observations do not guide the focal model fit.

Once ``network/algebraic_equations.json`` exists, each shown test that can be encoded mechanically
also gets the direction the current network predicts under the ODE — the reported method
(``best_model.REPORTED_METHOD``), at the best K and n of the validator's sweep, chosen on the
shown tests whose phenotype changed — and whether it fits the observed direction. The summary line
gives the fit on tests whose phenotype changed (the reported fit) and on tests with no change apart:

    T012 | d14 (d14-1) | knockout | up | Oryza sativa | [D14: linked] | ODE nc MISFIT

Mechanical encoding (``encode``) covers the plain forms: a knockout, knockdown, overexpression or
gain of function of network genes against wild type; ``gene ko + Condition`` against wild type
under the condition; a supplied node; ``mutant + X`` against the mutant; ``gene ko in b
background`` against b (modifiers 0.0, 0.5, 2.0; a loss of some members of a composite node
0.997, as in ``PIPELINE_REFERENCE.md`` → *Paralog and redundancy modifiers*). Any other wording is
left to Step 3 and marked ``not predicted``. On the earlier runs it matched Step 3's encoding for
625 of 630 tests (the rest are gain-of-function alleles named as mutants). This is a guide for the build, not the score: Step 3 encodes every test
and the validators score them. Held-back tests are never simulated.

Once ``network/network.json`` exists, a shown test whose phenotype changed and that can be encoded
mechanically may also carry a structural mark (``path_check.py``): ``no path in the observed
direction`` with the shortest opposite path and its edge IDs (no K and n can fit it), or
``composite X not redundant`` (a knockout of some members of a composite changed the phenotype,
so the composite breaks ``BUILDER_AGENT.md`` §9.2):

    T036 | CKX9 | overexpression | up | Sorghum bicolor | [CKX9: linked] | ODE dn MISFIT | no path in the observed direction (up): shortest opposite CKX9 -| Cytokinin -| TB1 -| Tiller_Number (E034, E055, E003)

A ``no path`` mark ends with ``; available: …`` when ``curated_edges.json`` has a usable path in
the observed direction that the network does not use (``path_check.shortest_observed_path``).

The baseline fit on the held-back tests is the honest check of the build (export reports it as
``fit_heldout_baseline``): the builder never saw them. Refinement sees every test, so after
refinement the split is no longer independent.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Dict, Iterable, List, Optional, Set, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
import path_check                                      # noqa: E402
from linking_check import (_GENE_TOKEN, _keys, dead_ends, gene_parts, reaching,  # noqa: E402
                           usable_graph)

HOLDOUT = "holdout.json"
FRACTION = 0.2
EQUATIONS = os.path.join("network", "algebraic_equations.json")
LOSS = {"knockout": 0.0, "loss_of_function": 0.0, "double_knockout": 0.0, "triple_knockout": 0.0,
        "knockdown": 0.5}
GAIN = {"overexpression": 2.0, "gain_of_function": 2.0}
PARALOG_LOSS = path_check.PARALOG_LOSS                 # PIPELINE_REFERENCE → Paralog and redundancy modifiers


def _direction(v) -> str:
    d = light_io.normalise_direction(v)
    return {"increased": "up", "decreased": "dn", "unchanged": "nc"}.get(d, str(v))


def draw_holdout(items: Iterable[Tuple[str, str]], fraction: float = FRACTION) -> List[str]:
    """``items`` are (test ID, observed direction). Returns the held-back IDs, sorted."""
    strata: Dict[str, List[str]] = {}
    for tid, ed in items:
        strata.setdefault(_direction(ed), []).append(tid)
    held = []
    for ids in strata.values():
        ids = sorted(ids, key=lambda t: hashlib.sha256(t.encode()).hexdigest())
        held += ids[:int(len(ids) * fraction + 0.5)]
    return sorted(held)


def split_fit(rows: Iterable[dict], held: Set[str]) -> Tuple[Optional[float], Optional[float]]:
    """(fit on seen tests, fit on held-back tests) from validator ``detailed_results`` rows, on
    the tests whose phenotype changed — the reported fit (``metrics.changed_fit``)."""
    seen, back = [], []
    for r in rows:
        if light_io.normalise_direction(r.get("expected_direction")) == "unchanged":
            continue
        (back if r.get("test_id") in held else seen).append(bool(r.get("correct")))
    fit = lambda xs: round(100 * sum(xs) / len(xs), 1) if xs else None   # noqa: E731
    return fit(seen), fit(back)


def held_out(net: str) -> Set[str]:
    path = os.path.join(net, "data", HOLDOUT)
    if not os.path.isfile(path):
        return set()
    return set(json.load(open(path, encoding="utf-8")).get("held_out", []))


def _doi(rec: dict) -> str:
    return light_io.get_doi(rec).strip().lower()


def phenotype_inputs(network: dict) -> Dict[str, Set[str]]:
    """Node -> the DOIs of its edges straight into the PHENOTYPE node (light_io network)."""
    ph = {n.get("id") for n in network.get("nodes", []) if str(n.get("type", "")).upper() == "PHENOTYPE"}
    ph |= {(network.get("metadata") or {}).get("phenotype_node")} - {None}
    out: Dict[str, Set[str]] = {}
    for e in network.get("edges", []):
        if e.get("target") in ph and e.get("source") not in ph:
            out.setdefault(e.get("source"), set()).add(_doi(e))
    return out


def leaked_held_out(net: str, held: Set[str]) -> Set[str]:
    """Held-back tests the BUILDER in effect saw: one of the test's network genes has an edge
    straight into the PHENOTYPE node, in the baseline network, citing the test's own paper."""
    if not held:
        return set()
    nw_path = os.path.join(net, "network", "network.json")
    rec_path = os.path.join(net, "data", "reconciled_perturbation_dataset.json")
    if not (os.path.isfile(nw_path) and os.path.isfile(rec_path)):
        return set()
    direct = phenotype_inputs(light_io.load(nw_path))
    cited = {}
    raw = os.path.join(net, "data", "perturbation_dataset.json")
    if os.path.isfile(raw):
        cited = {t.get("test_id"): _doi(t) for t in light_io.load(raw).get("perturbations", [])}
    leaked = set()
    for t in light_io.load(rec_path).get("perturbations", []):
        tid = t.get("test_id")
        if tid not in held:
            continue
        doi = cited.get(tid) or _doi(t)
        genes = t.get("network_gene") or [t.get("gene")]
        genes = genes if isinstance(genes, list) else [genes]
        if doi and any(doi in direct.get(g, ()) for g in genes):
            leaked.add(tid)
    return leaked


def _link_status(cur: dict) -> Dict[str, str]:
    """Curated node -> how it links to a node other than the PHENOTYPE node."""
    phenotype = (cur.get("metadata") or {}).get("phenotype_node", "")
    nodes = cur.get("nodes") or {}
    names = list(nodes) if isinstance(nodes, dict) else [n.get("id", n.get("name")) for n in nodes]
    status = {n: "no curated edge" for n in names}
    rank = {"no curated edge": 0, "phenotype edge only": 1, "ungrounded link only": 2, "linked": 3}
    for e in cur.get("edges", []):
        s, t = e.get("s", e.get("source")), e.get("t", e.get("target"))
        if e.get("gap"):
            continue
        if phenotype in (s, t):
            new = "phenotype edge only"
        elif e.get("v", e.get("verification")) == "q":
            new = "ungrounded link only"
        else:
            new = "linked"
        for n in (s, t):
            if n != phenotype and rank[new] > rank.get(status.get(n, "no curated edge"), 0):
                status[n] = new
    # a grounded edge is not enough: the gene's perturbation has to reach the phenotype
    graph = usable_graph(cur)
    reach = reaching(graph, phenotype)
    for n, st in status.items():
        if st == "linked" and n not in reach:
            status[n] = f"no usable path onward from {', '.join(dead_ends(graph, [n]))}"
    return status


GENE_TYPES = {"G", "GENE", "PC", "PROTEIN_COMPLEX", "R", "REGULATORY_RNA"}


def node_keys(network: dict) -> Tuple[Dict[str, str], Dict[str, Set[str]], Set[str]]:
    """(alias key -> network node, composite node -> its members' names, gene-like nodes).
    A node's own name wins over an alias (``D27`` is the node D27, not TaD27); then a node's
    listed aliases (``al``: the same gene under another name, BUILDER_AGENT.md §9.1), which map
    to the node with the plain modifiers; then a composite's members (the paralog modifier)."""
    key_to_node: Dict[str, str] = {}
    composites: Dict[str, Set[str]] = {}
    nodes = network.get("nodes") or []
    for n in nodes:
        for k in _keys(n["id"]):
            key_to_node.setdefault(k, n["id"])
    for n in nodes:
        for a in n.get("al", n.get("aliases")) or []:
            for k in _keys(a):
                key_to_node.setdefault(k, n["id"])
    for n in nodes:
        for m in n.get("mb") or []:
            composites.setdefault(n["id"], set()).add(m.lower())
            for k in _keys(m):
                key_to_node.setdefault(k, n["id"])
    for n in nodes:
        key_to_node[n["id"].lower()] = n["id"]
    genes = {n["id"] for n in nodes if n.get("ty") in GENE_TYPES}
    return key_to_node, composites, genes


def _cond_key(text: str) -> str:
    return re.sub(r"[\s_]+", "_", text.strip().lower())


def wild_type_conditions(network: dict) -> Dict[str, str]:
    """Condition name (as tests write it in ``g``, normalised) -> the ENVIRONMENT node whose
    wild-type level (1.0) it stands for, from the nodes' ``wt`` lists."""
    out: Dict[str, str] = {}
    for n in network.get("nodes") or []:
        for c in n.get("wt", n.get("wild_type")) or []:
            out[_cond_key(c)] = n["id"]
    return out


TYPE_WORDS = {"ko": "knockout", "knockout": "knockout", "mutant": "knockout", "lof": "loss_of_function",
              "kd": "knockdown", "rnai": "knockdown", "knockdown": "knockdown", "oe": "overexpression",
              "overexpression": "overexpression", "gof": "gain_of_function"}
NOT_MECHANICAL = "Step 3 encodes this one"


def _part(text: str, key_to_node: Dict[str, str]) -> Tuple[Optional[Dict[str, List[str]]], str, str]:
    """One ``+`` part of ``g``: ({node: names}, type word or "", why not). Every word must be a
    gene or node name (with its parenthesised aliases) or one perturbation-type word."""
    named: Dict[str, List[str]] = {}
    kind = ""
    for token, inner in re.findall(r"([^\s()]+)(?:\s*\(([^()]*)\))?", text):
        if token.lower() in TYPE_WORDS and not kind and named:
            kind = TYPE_WORDS[token.lower()]
            continue
        if not (_GENE_TOKEN.match(token) or "_" in token or token[:1].isupper()):
            return None, "", NOT_MECHANICAL
        aliases = [tok for tok in re.split(r"[\s,/;]+", inner or "") if tok]
        if any(not _GENE_TOKEN.match(tok) or tok.lower() in TYPE_WORDS for tok in aliases):
            return None, "", NOT_MECHANICAL               # "(weak allele)", "(FC1 overexpression)"
        node = key_to_node.get(token.lower())
        if node is None:
            keys = set().union(_keys(token), *[_keys(tok) for tok in aliases])
            node = next((key_to_node[k] for k in sorted(keys) if k in key_to_node), None)
        if node is None:
            return None, "", f"{token} not in network"
        named.setdefault(node, []).append(token.lower())
    return (named or None), kind, ("" if named else NOT_MECHANICAL)


def _modifiers(named: Dict[str, List[str]], kind: str, composites: Dict[str, Set[str]]) -> Dict[str, float]:
    mods = {}
    for node, names in named.items():
        if kind in GAIN:
            mods[node] = GAIN[kind]
        elif node in composites and node.lower() not in names and len(set(names)) < len(composites[node]):
            mods[node] = PARALOG_LOSS
        else:
            mods[node] = LOSS[kind]
    return mods


def encode(test: dict, key_to_node: Dict[str, str], composites: Dict[str, Set[str]],
           genes: Optional[Set[str]] = None, wt: Optional[Dict[str, str]] = None
           ) -> Tuple[Optional[dict], str]:
    """``encode_parts`` plus the wild-type conditions (``wt``, from ``wild_type_conditions``):
    a part of ``g`` naming one is its ENVIRONMENT node at 1.0 in ``m``, and the comparison is
    the one the test has without it: at 1.0 the node is already at its wild-type level. (A
    ``cb: condition`` would also take the test's treatment into the baseline.)"""
    wt = wt or {}
    g = test.get("g") or ""
    parts = [x for x in re.split(r"\s*\+\s*", g) if x]
    at_wt = {wt[_cond_key(x)]: 1.0 for x in parts[1:] if _cond_key(x) in wt}
    if not at_wt:
        return encode_parts(test, key_to_node, composites, genes)
    rest = [x for i, x in enumerate(parts) if i == 0 or _cond_key(x) not in wt]
    pt = str(test.get("pt", "")).lower()
    enc, why = encode_parts({**test, "g": " + ".join(rest)}, key_to_node, composites, genes,
                            condition_only=pt in ("combined", "cmb"))
    if enc is None:
        return None, why
    return {**enc, "m": {**at_wt, **enc["m"]}}, ""


def encode_parts(test: dict, key_to_node: Dict[str, str], composites: Dict[str, Set[str]],
                 genes: Optional[Set[str]] = None, condition_only: bool = False
                 ) -> Tuple[Optional[dict], str]:
    """({"m", "exo", "cb", "bm"}, "") for a test that can be encoded mechanically, else (None, why).

    knockout, knockdown, overexpression, … ``A B``           the genes, against wild type
    combined   ``A ko + Cond``                               the genes under Cond (exo 1.0), against
                                                              wild type under Cond (``cb: condition``)
    treatment  ``X``                                          exo 1.0 on X, against wild type
    rescue     ``a + X``                                      the mutant gene a plus X (not a gene),
                                                              against the mutant
    epistasis  ``A ko in b background``                       both, against b alone
    Anything else, and any word that is not a node name or a type word, is left to Step 3."""
    pt = str(test.get("pt", "")).lower()
    pt = {"ko": "knockout", "kd": "knockdown", "oe": "overexpression", "lof": "loss_of_function",
          "gof": "gain_of_function", "cmb": "combined", "trt": "treatment", "rsc": "rescue",
          "ep": "epistasis"}.get(pt, pt)
    g = (test.get("g") or "").strip()
    if re.search(r"\bvs\b", g):
        return None, NOT_MECHANICAL
    if pt == "epistasis":
        m = re.fullmatch(r"(.+?)\s+in\s+(.+?)\s+background", g)
        if not m:
            return None, NOT_MECHANICAL
        (top, kind, why), (back, bkind, bwhy) = _part(m.group(1), key_to_node), _part(m.group(2), key_to_node)
        if top is None or back is None:
            return None, why or bwhy
        bm = _modifiers(back, bkind or "knockout", composites)
        return {"m": {**bm, **_modifiers(top, kind or "knockout", composites)}, "exo": {}, "cb": "epistasis",
                "bm": bm}, ""
    parts = [x for x in re.split(r"\s*\+\s*", g) if x]
    if not parts:
        return None, NOT_MECHANICAL
    decoded = [_part(x, key_to_node) for x in parts]
    for named, _, why in decoded:
        if named is None:
            return None, why
    if pt == "treatment":
        if len(parts) != 1 or decoded[0][1]:
            return None, NOT_MECHANICAL
        return {"m": {}, "exo": {n: 1.0 for n in decoded[0][0]}, "cb": "WT", "bm": {}}, ""
    head, kind, _ = decoded[0]
    supplied = {}
    for named, k, _ in decoded[1:]:
        if k:                                          # a second perturbed gene: Step 3 decides
            return None, NOT_MECHANICAL
        supplied.update({n: 1.0 for n in named})
    if pt in LOSS or pt in GAIN:
        if supplied or (kind and kind != pt):
            return None, NOT_MECHANICAL
        return {"m": _modifiers(head, pt, composites), "exo": {}, "cb": "WT", "bm": {}}, ""
    if pt == "combined" and kind and supplied:
        return {"m": _modifiers(head, kind, composites), "exo": supplied, "cb": "condition", "bm": {}}, ""
    if pt == "combined" and kind and condition_only and len(parts) == 1:
        return {"m": _modifiers(head, kind, composites), "exo": {}, "cb": "WT", "bm": {}}, ""
    if genes is not None and (pt == "rescue" or kind) and (set(head) - genes):
        return None, NOT_MECHANICAL                    # a perturbed node that is not a gene
    if pt == "rescue" and genes is not None and set(supplied) & genes:
        return None, NOT_MECHANICAL                    # a second gene, not a supplied node
    if pt == "rescue" and supplied and kind in ("", "knockout", "loss_of_function", "knockdown"):
        return {"m": _modifiers(head, kind or "knockout", composites), "exo": supplied, "cb": "mutant",
                "bm": {}}, ""
    return None, NOT_MECHANICAL


def tested_nodes(net: str, nodes: List[dict]) -> Set[str]:
    """The network nodes a shown test perturbs: a gene part of its ``g``, or a node it names (a
    treatment or condition node). Held-back and ungrounded tests are left out. ``nodes`` in either the short
    (``ty``, ``mb``) or the expanded (``type``, ``members``) form. Used for the source-node share,
    which counts only untested sources (``PIPELINE_REFERENCE.md`` → *Source-node share*)."""
    key_to_node, _, _ = node_keys({"nodes": [{"id": n["id"], "ty": n.get("ty", n.get("type")),
                                              "mb": n.get("mb", n.get("members")),
                                              "al": n.get("al", n.get("aliases"))} for n in nodes]})
    path = os.path.join(net, "data", "perturbation_dataset.json")
    try:
        tests = json.load(open(path, encoding="utf-8")).get("perturbations", [])
    except (OSError, ValueError):
        return set()
    held = held_out(net) if os.path.isfile(os.path.join(net, "data", HOLDOUT)) else set()
    out: Set[str] = set()
    for t in tests:
        if t.get("id") in held or t.get("v", t.get("verification")) == "q":
            continue
        for _, keys in gene_parts(t):
            out |= {key_to_node[k] for k in keys if k in key_to_node}
        for tok in re.split(r"[\s+()]+", t.get("g") or ""):
            if tok.lower() in key_to_node:
                out.add(key_to_node[tok.lower()])
    return out


def structural_marks(net: str, tests: List[dict]) -> Dict[str, List[str]]:
    """{test ID: its ``path_check`` marks} for the tests whose phenotype changed and that can be
    encoded mechanically, from ``network/network.json`` alone. Empty without the network."""
    net_path = os.path.join(net, "network", "network.json")
    if not os.path.isfile(net_path):
        return {}
    net_json = json.load(open(net_path, encoding="utf-8"))
    nodes = net_json.get("nodes") or []
    key_to_node, composites, genes = node_keys(net_json)
    wt = wild_type_conditions(net_json)
    environment = set(wt.values()) | {n["id"] for n in nodes if n.get("ty", n.get("type")) in ("E", "ENVIRONMENT")}
    phenotype = next((n["id"] for n in nodes if n.get("ty", n.get("type")) in ("P", "PHENOTYPE")), None)
    g = path_check.signed_graph(net_json.get("edges", []))
    cur_path = os.path.join(net, "data", "curated_edges.json")
    curated = path_check.curated_graph(json.load(open(cur_path, encoding="utf-8"))) \
        if os.path.isfile(cur_path) else None
    members = {n["id"]: list(n.get("mb", n.get("members")) or []) for n in nodes
               if n.get("mb", n.get("members"))}
    out: Dict[str, List[str]] = {}
    for t in tests:
        observed = {"up": 1, "dn": -1}.get(_direction(t.get("ed")))
        if not observed or phenotype is None:
            continue
        enc, _ = encode(t, key_to_node, composites, genes, wt)
        if enc is None:
            continue
        # the baseline each comparison uses, as in predictions() and the validators
        base = {"WT": ({}, {}), "mutant": (enc["m"], {}), "epistasis": (enc["bm"], {}),
                "condition": ({k: v for k, v in enc["m"].items() if k in environment}, enc["exo"])}[enc["cb"]]
        ms = path_check.marks(g, set(composites), phenotype, observed, base, (enc["m"], enc["exo"]),
                              curated, members)
        if ms:
            out[t.get("id")] = ms
    return out


def predictions(net: str, tests: List[dict]
                ) -> Tuple[Dict[str, Tuple[Optional[Dict[str, str]], str]], Optional[Tuple[float, int]]]:
    """({test ID: ({"ODE": dir}, "") or (None, why not predicted)}, the ODE's (K, n)).
    Empty when the network has no equations yet."""
    eq_path = os.path.join(net, EQUATIONS)
    net_path = os.path.join(net, "network", "network.json")
    if not (os.path.isfile(eq_path) and os.path.isfile(net_path)):
        return {}, None
    import ode_validator as ov                         # noqa: E402 (heavy: only once equations exist)
    import loop_gain                                   # noqa: E402
    from validation_common import Perturbation, load_equations   # noqa: E402
    network = load_equations(eq_path)
    net_json = json.load(open(net_path, encoding="utf-8"))
    key_to_node, composites, genes = node_keys(net_json)
    wt = wild_type_conditions(net_json)
    environment = set(wt.values()) | {n["id"] for n in net_json.get("nodes") or []
                                      if n.get("ty", n.get("type")) in ("E", "ENVIRONMENT")}
    perts, out = [], {}
    for t in tests:
        enc, why = encode(t, key_to_node, composites, genes, wt)
        if enc is None:
            out[t.get("id")] = (None, why)
            continue
        perts.append(Perturbation(
            test_id=t.get("id"), gene=t.get("g", ""), network_gene=next(iter(enc["m"] or enc["exo"])),
            perturbation_type=str(t.get("pt", "")), gene_modifiers=enc["m"], exogenous_supply=enc["exo"],
            expected_direction=light_io.normalise_direction(t.get("ed")),
            phenotype_node=network.phenotype_node, comparison_baseline=enc["cb"], in_network=True,
            # a condition baseline keeps the ENVIRONMENT-node modifiers, as the validators do
            baseline_modifiers=(dict(enc["bm"]) if enc["cb"] != "condition"
                                else {k: v for k, v in enc["m"].items() if k in environment}),
            baseline_exogenous=dict(enc["exo"]) if enc["cb"] == "condition" else {}))
    # The ODE validator reports the best of its K x n sweep (ode_validator.run_sensitivity_analysis),
    # chosen on the shown tests whose phenotype changed (validation_common.selection_fit); the same
    # sweep here, so the column is the ODE as it will be scored.
    # A grid point where a positive feedback loop has gain >= 1 is never chosen (loop_gain.py),
    # as in the validator; if every point is like that, the best of them is used.
    best = best_unsolvable = None
    for K in ov.SWEEP_K:
        for n in ov.SWEEP_N:
            cfg = ov.ODEConfig(K=K, n=n)
            ode = ov.Validator(ov.make_simulator(network, cfg), cfg)   # the reported propagation
            dirs = [_direction(ode.run_perturbation(p).predicted_direction) for p in perts]
            fit = sum(d == _direction(p.expected_direction) for d, p in zip(dirs, perts)
                      if _direction(p.expected_direction) != "nc")
            if loop_gain.check(network.equations, K, n)["invalid"]:
                if best_unsolvable is None or fit > best_unsolvable[0]:
                    best_unsolvable = (fit, K, n, dirs)
                continue
            if best is None or fit > best[0]:
                best = (fit, K, n, dirs)
    best = best or best_unsolvable
    for i, p in enumerate(perts):
        out[p.test_id] = ({"ODE": best[3][i]}, "")
    return out, ((best[1], best[2]) if best else None)


def prepare_inputs(net: str):
    """Freeze the training split and produce the edge-only evidence for construction."""
    data = os.path.join(net, "data")
    tests = json.load(open(os.path.join(data, "perturbation_dataset.json"), encoding="utf-8"))["perturbations"]
    cur = json.load(open(os.path.join(data, "curated_edges.json"), encoding="utf-8"))

    hpath = os.path.join(data, HOLDOUT)
    if os.path.isfile(hpath):
        held = held_out(net)
    else:
        held = set(draw_holdout((t.get("id"), t.get("ed")) for t in tests))
        with open(hpath, "w", encoding="utf-8") as fh:
            json.dump({"fraction": FRACTION, "method": "lowest SHA-256 of the test ID within each observed direction",
                       "tests_at_draw": len(tests), "held_out": sorted(held)}, fh, indent=1)

    evidence_path = os.path.join(data, "evidence.json")
    if os.path.isfile(evidence_path):
        with open(evidence_path, encoding="utf-8") as fh:
            evidence = json.load(fh)
        # Edge-only source decisions are safe for the Builder. Never expose test rows,
        # the held-out IDs, or aggregate direction counts for the hidden set.
        edge_evidence = []
        for row in evidence.get("edges", []):
            edge_evidence.append({key: row[key] for key in (
                "eid", "s", "t", "x", "doi", "judgement", "verification",
                "judgement_reason", "verification_reason", "quote", "quote_source_text",
                "quote_locator", "source_locator", "evidence", "flags", "source_review", "kegg",
                "reader", "species", "species_source", "direction_ok", "quote_direction_ok", "context"
            ) if key in row})
        with open(os.path.join(data, "builder_edge_evidence.json"), "w", encoding="utf-8") as fh:
            json.dump({"edges": edge_evidence}, fh, ensure_ascii=False, indent=1)
    return tests, cur, held


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    args = ap.parse_args(argv)
    tests, cur, held = prepare_inputs(args.net)
    status = _link_status(cur)
    key_to_node: Dict[str, str] = {}
    for n in status:
        for k in _keys(n):
            key_to_node.setdefault(k, n)
    # The holdout remains fixed for the complete dataset. Ungrounded observations are
    # retained for scientific review but cannot guide the focal-phenotype network fit.
    visible = [t for t in tests if t.get("id") not in held]
    seen = [t for t in visible if t.get("v", t.get("verification")) != "q"]
    pred, ode_kn = predictions(args.net, seen)         # held-back tests are never simulated
    struct = structural_marks(args.net, seen)
    fits = {"changed": [0, 0], "unchanged": [0, 0]}       # [fit, predicted]
    n_pred = 0
    for t in seen:
        marks = []
        for gene, keys in gene_parts(t):
            node = next((key_to_node[k] for k in keys if k in key_to_node), None)
            marks.append(f"[{gene}: {status[node] if node else 'no curated node'}]")
        line = f"{t.get('id')} | {t.get('g')} | {t.get('pt')} | {t.get('ed')} | {t.get('sp', '')} | {' '.join(marks)}"
        if pred:
            dirs, why = pred[t.get("id")]
            if dirs is None:
                line += f" | not predicted: {why}"
            else:
                n_pred += 1
                cells = []
                for method, d in dirs.items():
                    ok = d == _direction(t.get("ed"))
                    cls = fits["unchanged" if _direction(t.get("ed")) == "nc" else "changed"]
                    cls[0] += ok
                    cls[1] += 1
                    cells.append(f"{method} {d} {'fits' if ok else 'MISFIT'}")
                line += " | " + " | ".join(cells)
        if t.get("id") in struct:
            line += " | " + " | ".join(struct[t.get("id")])
        print(line)
    print(f"\ntests shown {len(seen)} of {len(tests)} ({len(held)} held back)")
    if len(visible) != len(seen):
        print(f"{len(visible) - len(seen)} non-held-back observations are ungrounded and excluded from build fitting.")
    if struct:
        no_path = sum(any(m.startswith("no path") for m in ms) for ms in struct.values())
        comp = sum(any(m.startswith("composite") for m in ms) for ms in struct.values())
        print(f"structural marks: {no_path} tests with no path in the observed direction, {comp} knockouts "
              "of some members of a composite that changed the phenotype (BUILDER_AGENT.md §3.1 Structural marks)")
    if pred:
        ode = f"ODE (K={ode_kn[0]:g}, n={ode_kn[1]}, the best of the validator's sweep on these tests)" \
            if ode_kn else "ODE"
        pct = lambda f, n: f"{f} of {n} ({100 * f / n:.0f}%)" if n else "0 of 0"   # noqa: E731
        print(f"predicted {n_pred} of {len(seen)} shown tests from the current equations: {ode} fits "
              f"{pct(*fits['changed'])} tests whose phenotype changed (the reported fit), and "
              f"{pct(*fits['unchanged'])} with no change (reported beside it). Not predicted: tests a "
              "mechanical encoding cannot read (Step 3 encodes them) and tests of genes not in the "
              "network. A guide, not the score: Step 3 encodes every test.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
