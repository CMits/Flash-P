"""Test-only writer for the legacy TOON layout ("#meta {json}" line + TOON table).

trim3 never writes TOON (decision D6); this exists so tests can prove the *reader*
still handles files produced by the original pipeline.
"""
import json
from pathlib import Path

import light_io
import toon_codec

_ARRAY = {"curated_edges": "edges", "perturbation_dataset": "perturbations"}


def write_toon(path, data: dict, kind: str) -> None:
    arr = _ARRAY[kind]
    slim = light_io._drop_empty_optionals(light_io.to_slim_dict(data, kind), kind)
    records = slim[arr]
    cols = []
    for rec in records:                       # union of keys, first-seen order
        for k in rec:
            if k not in cols:
                cols.append(k)
    table = toon_codec.encode_records(arr, cols, records)
    meta = {k: v for k, v in slim.items() if k != arr}
    Path(path).write_text("#meta " + json.dumps(meta, ensure_ascii=False) + "\n" + table + "\n",
                          encoding="utf-8")
