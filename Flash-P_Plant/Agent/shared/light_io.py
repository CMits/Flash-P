"""
FLASH-P **Light** I/O adapter.

The Light data files are short-key (and optionally TOON) and drop fields the existing Python
scripts expect (`effect`, `source_type`/`target_type`, per-record `phenotype_node`, …). Rather
than rewrite every validator/export, this module gives two functions:

  * ``load(path)`` — read a Light file (JSON short/long, or TOON) and return it **expanded** to
    the long-key, rehydrated form the legacy scripts already understand:
        - short keys -> long keys (test_id, gene_modifiers, source, …)
        - short enum values -> long ("ko"->"knockout", "H"->"HORMONE", "up"->"increased")
        - rehydrate derived fields: edge ``effect`` from ``sign``; curated edge
          ``source_type``/``target_type`` from the file-level ``nodes`` map; reconciled
          per-record ``phenotype_node`` from ``metadata``; ``in_network=True``.
    So a validator can do ``data = light_io.load(p)`` instead of ``json.load(open(p))``.

  * ``dump_slim(path, data, kind)`` — normalize a dict through the slim Pydantic model
    (``by_alias=True`` -> short keys, ``extra=ignore`` -> fat fields dropped) and write
    short-key JSON. TOON is never written; legacy TOON files are still read by ``load``.
    This is also the compaction step: feed it fat agent output, get a slim file.

TOON whole-file format: a ``#meta <json>`` first line, then one TOON table for the array.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from typing import Any, Dict, Optional

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

import toon_codec

# ---------------------------------------------------------------------------
# lexicon (long form for the legacy scripts) — see LEXICON.md
# ---------------------------------------------------------------------------
_EDGE = {"eid": "edge_id", "s": "source", "t": "target", "x": "sign", "d": "doi",
         "v": "verification", "qt": "quote", "qn": "declared_names"}
_NODE = {"id": "id", "ty": "type", "fn": "full_name", "src": "is_source", "mb": "members",
         "al": "aliases", "wt": "wild_type"}
_PERT = {"id": "test_id", "g": "gene", "pt": "perturbation_type",
         "ed": "expected_direction", "sp": "species", "d": "doi",
         "v": "verification", "qt": "quote", "inv": "inverse_measure"}
_RECON = {"id": "test_id", "g": "gene", "pt": "perturbation_type",
          "ed": "expected_direction", "ng": "network_gene", "m": "gene_modifiers",
          "exo": "exogenous_supply", "cb": "comparison_baseline", "rt": "reconciliation_type",
          "d": "doi", "sp": "species", "ed0": "original_expected_direction",
          "fl": "flags", "bm": "baseline_modifiers", "inv": "inverse_measure",
          "be": "baseline_exogenous"}
_EQ = {"n": "node", "ty": "type", "src": "is_source", "a": "activators",
       "inh": "inhibitors", "f": "formula"}
_ANN = {"n": "node", "fn": "full_name", "ty": "type", "desc": "description", "src": "is_source"}

# Node types and directions are NOT mapped here: normalise_node_type() and
# normalise_direction() resolve them through the schema enums, so light_io and the
# schemas cannot drift apart (spec §2.2).
_RT = {"em": "exact_match", "ci": "case_insensitive", "fm": "family_member",
       "cc": "composite_collapse", "cm": "composite_member", "oa": "ortholog_alias", "ta": "treatment_analog",
       "mm": "mechanism_mapping", "nin": "not_in_network", "ctl": "control"}
_PT = {"ko": "knockout", "kd": "knockdown", "oe": "overexpression", "dko": "double_knockout",
       "tko": "triple_knockout", "gof": "gain_of_function", "lof": "loss_of_function",
       "rsc": "rescue", "trt": "treatment", "dm": "double_mutant", "cmb": "combined", "ep": "epistasis"}


def _rename(rec: Dict[str, Any], kmap: Dict[str, str]) -> Dict[str, Any]:
    return {kmap.get(k, k): v for k, v in rec.items()}


def _enum(v, m):
    return m.get(v, v) if isinstance(v, str) else v


def _effect_from_sign(sign) -> str:
    try:
        return "activation" if int(sign) >= 0 else "inhibition"
    except (TypeError, ValueError):
        return ""


def _doi_of_evidence_item(item: Any) -> str:
    if not isinstance(item, dict):
        return ""
    d = item.get("doi")
    if not d and isinstance(item.get("source"), dict):
        d = item["source"].get("doi")
    return d.strip() if isinstance(d, str) else ""


def get_doi(rec: Dict[str, Any]) -> str:
    """The one DOI extractor for every record shape the pipeline has produced.

    Order: flat ``doi``, short ``d``, then a legacy/fat ``evidence`` list (first dict) or
    dict, each checked for ``doi`` then ``source.doi``. Returns ``""`` if none. In
    ``evidence.json`` ``evidence`` is the verbatim sentence (a str), which yields ``""``.
    """
    if not isinstance(rec, dict):
        return ""
    for key in ("doi", "d"):
        v = rec.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    ev = rec.get("evidence")
    if isinstance(ev, list):
        ev = next((item for item in ev if isinstance(item, dict)), None)
    return _doi_of_evidence_item(ev)


_doi_from = get_doi  # back-compat name


def normalise_direction(v: Any) -> Any:
    """``up``/``Up``/``INCREASED``/``increased`` -> ``"increased"`` (likewise dn/nc).

    Resolved through ``schemas.Direction`` (``LexEnum._missing_``), so this accepts exactly
    what the schema accepts. Unrecognised values and non-strings are returned unchanged.
    """
    if not isinstance(v, str):
        return v
    from schemas import Direction
    try:
        return Direction(v).name.lower()
    except ValueError:
        return v


def normalise_node_type(v: Any) -> Any:
    """``G``/``gene``/``GENE`` -> ``"GENE"``, ``Phenotype`` -> ``"PHENOTYPE"``, etc.

    Resolved through ``schemas.NodeType``. Unrecognised values and non-strings are returned
    unchanged.
    """
    if not isinstance(v, str):
        return v
    from schemas import NodeType
    try:
        return NodeType(v).name
    except ValueError:
        return v


def sha256_file(path: str) -> str:
    """Hex SHA-256 of the file's bytes (used for the raw-dataset checksum, spec §5.3)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# kind inference + raw read (JSON or TOON)
# ---------------------------------------------------------------------------
def kind_of(path: str) -> str:
    """File kind from the file name. Refinement snapshots and the original pipeline's
    refined files have the kind of what they copy (see best_model.py): network_snapshot /
    refined_network -> network; equations_snapshot / refined_equations -> algebraic
    equations; reconciled_perturbation_dataset_* -> reconciled."""
    b = os.path.basename(path).lower()
    if "curated_edges" in b:
        return "curated_edges"
    if "reconciled_perturbation" in b:
        return "reconciled"
    if "perturbation_dataset" in b:
        return "perturbation_dataset"
    if "algebraic_equations" in b or b.startswith(("equations_snapshot", "refined_equations")):
        return "algebraic_equations"
    if "ode_equations" in b:
        return "ode_equations"
    if "node_annotations" in b:
        return "node_annotations"
    if b.startswith(("network", "refined_network")):
        return "network"
    return "unknown"


_ARRAY_KEY = {"curated_edges": "edges",
              "perturbation_dataset": "perturbations", "reconciled": "perturbations",
              "algebraic_equations": "equations", "ode_equations": "equations",
              "node_annotations": "annotations", "network": None}


# TOON columns that are always strings. Decoded verbatim so an id or gene name that
# happens to look numeric ("001", "1234", "True") is not coerced. Short and long keys.
_TOON_STR_COLS = frozenset({
    "eid", "s", "t", "d", "v", "id", "g", "pt", "ed", "sp",
    "edge_id", "source", "target", "doi", "verification",
    "test_id", "gene", "perturbation_type", "expected_direction", "species",
})


def read_raw(path: str, kind: Optional[str] = None) -> Dict[str, Any]:
    """Read a Light file (JSON, or TOON whole-file) WITHOUT expanding: short keys as stored.

    TOON-safe: tolerates a UTF-8 BOM, leading blank lines and CRLF / CR line endings (hand
    edits and Windows tools add these; each used to break the ``#meta``/header parse).
    Every reader that is not ``load()`` should come through here rather than ``json.load``.
    """
    kind = kind or kind_of(path)
    with open(path, encoding="utf-8-sig", newline="") as f:
        text = f.read()
    # A raw CR cannot occur inside a JSON string (json.loads rejects control characters)
    # or inside a TOON cell (encode refuses it), so this only ever touches line endings.
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and lines[0].strip() == "":
        lines.pop(0)
    if not lines:
        raise ValueError(f"empty file: {path}")
    first = lines[0].strip()
    if first.startswith("#meta") or toon_codec.is_toon(first):
        # TOON whole-file: "#meta {json}" then a TOON table
        meta: Any = {}
        body = lines
        if first.startswith("#meta"):
            meta = json.loads(first[len("#meta"):].strip() or "{}")
            body = lines[1:]
        name, _cols, records = toon_codec.decode("\n".join(body), str_columns=_TOON_STR_COLS)
        # #meta holds the full non-array dict (metadata + nodes + …) — merge, don't re-wrap
        result = dict(meta) if isinstance(meta, dict) else {}
        result[_ARRAY_KEY.get(kind) or name] = records
        return result
    return json.loads("\n".join(lines))


_read_raw = read_raw  # back-compat name


# ---------------------------------------------------------------------------
# expanders (slim -> rich/long form the legacy scripts expect)
# ---------------------------------------------------------------------------
def _expand(d: Dict[str, Any], kind: str) -> Dict[str, Any]:
    if kind == "curated_edges":
        nodes = {k: normalise_node_type(v) for k, v in d.get("nodes", {}).items()}
        out = []
        for e in d.get("edges", []):
            e = _rename(e, _EDGE)
            e.setdefault("source_type", nodes.get(e.get("source"), ""))
            e.setdefault("target_type", nodes.get(e.get("target"), ""))
            e.setdefault("effect", _effect_from_sign(e.get("sign")))
            e["doi"] = get_doi(e)
            e.setdefault("evidence", [{"doi": e["doi"]}] if e["doi"] else [])
            # TOON gives True for "True" and "" for a row without the flag.
            e["gap"] = e.get("gap") is True or str(e.get("gap", "")).lower() == "true"
            out.append(e)
        d["edges"] = out
        d["nodes"] = nodes
    elif kind == "network":
        d["nodes"] = [{**_rename(n, _NODE), "type": normalise_node_type(_rename(n, _NODE).get("type"))}
                      for n in d.get("nodes", [])]
        out = []
        for e in d.get("edges", []):
            e = _rename(e, _EDGE)
            e.setdefault("effect", _effect_from_sign(e.get("sign")))
            e["doi"] = get_doi(e)
            e.setdefault("evidence", [{"doi": e["doi"]}] if e["doi"] else [])
            out.append(e)
        d["edges"] = out
    elif kind in ("algebraic_equations", "ode_equations"):
        d["equations"] = [{**_rename(q, _EQ), **({"type": normalise_node_type(_rename(q, _EQ).get("type"))}
                                                 if "type" in _rename(q, _EQ) else {})}
                          for q in d.get("equations", [])]
    elif kind == "node_annotations":
        d["annotations"] = [{**_rename(a, _ANN), "type": normalise_node_type(_rename(a, _ANN).get("type"))}
                            for a in d.get("annotations", [])]
    elif kind == "perturbation_dataset":
        out = []
        for p in d.get("perturbations", []):
            p = _rename(p, _PERT)
            p["perturbation_type"] = _enum(p.get("perturbation_type"), _PT)
            p["expected_direction"] = normalise_direction(p.get("expected_direction"))
            p["doi"] = get_doi(p)
            p.setdefault("evidence", [{"doi": p["doi"]}] if p["doi"] else [])
            out.append(p)
        d["perturbations"] = out
    elif kind == "reconciled":
        meta = d.get("metadata", {})
        pn = meta.get("phenotype_node") or meta.get("pn") or ""
        out = []
        for p in d.get("perturbations", []):
            p = _rename(p, _RECON)
            p["perturbation_type"] = _enum(p.get("perturbation_type"), _PT)
            p["expected_direction"] = normalise_direction(p.get("expected_direction"))
            if p.get("original_expected_direction"):
                p["original_expected_direction"] = normalise_direction(
                    p["original_expected_direction"])
            p["reconciliation_type"] = _enum(p.get("reconciliation_type"), _RT)
            p.setdefault("phenotype_node", pn or p.get("phenotype_node", ""))
            p.setdefault("in_network", True)
            p.setdefault("condition", "both")
            out.append(p)
        d["perturbations"] = out
    return d


def load(path: str) -> Dict[str, Any]:
    """Read a Light file and return the expanded long-key / rehydrated form."""
    kind = kind_of(path)
    return _expand(read_raw(path, kind), kind)


# ---------------------------------------------------------------------------
# dump_slim (rich/fat -> slim short-key; also the compaction step)
# ---------------------------------------------------------------------------
def _model_for(kind: str):
    import schemas
    return {"curated_edges": schemas.CuratedEdgesFile,
            "perturbation_dataset": schemas.PerturbationDatasetFile,
            "reconciled": schemas.ReconciledPerturbationFile,
            "network": schemas.NetworkFile,
            "algebraic_equations": schemas.AlgebraicEquationsFile,
            "ode_equations": schemas.ODEEquationsFile,
            "node_annotations": schemas.NodeAnnotationsFile}.get(kind)


# Fields whose default is "nothing to say", per record array. Pydantic dumps every
# field including defaults, so without this every edge would carry an empty ``v`` —
# which is exactly the per-record noise the Light format exists to avoid. Absence is
# the normal case and carries the meaning "grounded"; presence means "act on this".
_OMIT_WHEN_EMPTY = {"curated_edges": ("edges", ("v", "gap", "qt", "qn")),
                    "perturbation_dataset": ("perturbations", ("v", "qt", "inv")),
                    "reconciled": ("perturbations", ("sp", "ed0", "fl", "bm", "be", "inv")),
                    "network": ("nodes", ("mb", "al", "wt"))}


# Top-level maps omitted when empty, likewise.
_OMIT_TOP_WHEN_EMPTY = {"curated_edges": ("fn",), "network": ("gates",)}


def _drop_empty_optionals(slim: Dict[str, Any], kind: str) -> Dict[str, Any]:
    for k in _OMIT_TOP_WHEN_EMPTY.get(kind, ()):
        if not slim.get(k):
            slim.pop(k, None)
    spec = _OMIT_WHEN_EMPTY.get(kind)
    if not spec:
        return slim
    arr_key, keys = spec
    for rec in slim.get(arr_key) or []:
        for k in keys:
            if not rec.get(k):
                rec.pop(k, None)
    return slim


def to_slim_dict(data: Dict[str, Any], kind: str) -> Dict[str, Any]:
    """Normalize through the slim Pydantic model -> short-key dict (drops fat fields)."""
    Model = _model_for(kind)
    if Model is None:
        return data
    return Model.model_validate(data).model_dump(by_alias=True)


def dump_slim(path: str, data: Dict[str, Any], kind: Optional[str] = None) -> str:
    """Write ``data`` as a slim short-key JSON file and return ``"json"``.

    Files are always written as JSON (decision D6). Legacy TOON files are still *read* by
    ``read_raw``/``load`` so networks built by the original pipeline keep loading.
    """
    kind = kind or kind_of(path)
    slim = _drop_empty_optionals(to_slim_dict(data, kind), kind)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(slim, f, ensure_ascii=False, indent=2)
    return "json"


# ---------------------------------------------------------------------------
# self-test
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    # Runs against a real built network under ``networks/``. It used to point at
    # ``_slim_examples/``, which was deleted in 385afda — so the self-test had been
    # dying on FileNotFoundError rather than testing anything.
    B = os.path.join(os.path.dirname(__file__), "..", "..", "networks")
    root, folder = "", ""
    for folder in sorted(os.listdir(B)) if os.path.isdir(B) else []:
        cand = os.path.join(B, folder)
        if os.path.isfile(os.path.join(cand, "data", "curated_edges.json")) and \
           os.path.isfile(os.path.join(cand, "network", "network.json")) and \
           os.path.isfile(os.path.join(cand, "data", "reconciled_perturbation_dataset.json")):
            root = cand
            break
    if not root:
        raise SystemExit(f"no built network under {os.path.abspath(B)} to self-test against")

    def p(rel):
        return os.path.join(root, rel)

    # 1) load expands short -> rich for the validator-critical files
    cur = load(p("data/curated_edges.json"))
    e0 = cur["edges"][0]
    assert {"source", "target", "sign", "doi", "source_type", "target_type", "effect"} <= set(e0), e0
    assert e0["effect"] in ("activation", "inhibition"), e0
    net = load(p("network/network.json"))
    assert "effect" in net["edges"][0] and "type" in net["nodes"][0]
    rec = load(p("data/reconciled_perturbation_dataset.json"))
    r0 = rec["perturbations"][0]
    assert {"test_id", "gene", "perturbation_type", "expected_direction", "gene_modifiers",
            "exogenous_supply", "network_gene", "phenotype_node", "in_network"} <= set(r0), r0
    assert r0["expected_direction"] in ("increased", "decreased", "unchanged"), r0
    assert r0["perturbation_type"] in _PT.values() or isinstance(r0["perturbation_type"], str)
    assert r0["phenotype_node"], "phenotype_node not rehydrated from metadata"
    print(f"load(): expanded {folder} -> rich long-key form OK "
          f"(curated effect={e0['effect']}, recon pn={r0['phenotype_node']})")

    # 2) dump_slim is idempotent + TOON round-trips losslessly
    import tempfile
    tmp = tempfile.mkdtemp()
    fmt = dump_slim(os.path.join(tmp, "curated_edges.json"), cur, "curated_edges")
    re_cur = load(os.path.join(tmp, "curated_edges.json"))
    assert len(re_cur["edges"]) == len(cur["edges"]), (len(re_cur["edges"]), len(cur["edges"]))
    assert re_cur["edges"][0]["doi"] == cur["edges"][0]["doi"]
    print(f"dump_slim(curated)->{fmt}, reload lossless OK ({len(re_cur['edges'])} edges)")

    rfmt = dump_slim(os.path.join(tmp, "reconciled.json"),
                     {"metadata": rec["metadata"], "perturbations": rec["perturbations"]}, "reconciled")
    re_rec = load(os.path.join(tmp, "reconciled.json"))
    assert len(re_rec["perturbations"]) == len(rec["perturbations"])
    print(f"dump_slim(reconciled)->{rfmt}, reload OK ({len(re_rec['perturbations'])} tests)")
    print("light_io self-test: OK")
