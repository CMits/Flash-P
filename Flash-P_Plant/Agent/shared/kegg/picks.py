"""The Haiku resolver's picks, cached across networks and runs.

One record per resolved node, keyed by (genome code, node, full name, node type, resolver
version): two networks naming the same node the same way in the same genome share one pick, and
a rerun reuses it. ``RESOLVER_VERSION`` is the first 8 hex characters of the sha1 of the
resolver agent's instructions (``Agent/KEGG_RESOLVER_AGENT.md``; "unversioned" when the file is missing): a changed prompt asks every node again.
The cache is ``resolver_picks.jsonl`` in the KEGG cache directory (``KeggClient.cache_dir``),
append-only, one JSON record per line:

    {key, genome, node, full_name, node_type, candidates: [Candidate as dict],
     pick: <candidate id> | "none", reason, confidence: "clear" | "probable" | "none",
     broader, resolver_version}

A later record for a key replaces an earlier one. A line that does not parse (a write cut
short) is skipped. Records are checked against their candidate list before they are appended
(``kegg_ground``); this module stores what it is given.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Dict, List, Optional, Union

PICKS_FILE = "resolver_picks.jsonl"
_SEP = "\x1f"   # unit separator: never in a node name or full name
# Hash the canonical scientific protocol, not the provider role adapter.
AGENT_FILE = Path(__file__).resolve().parents[2] / "KEGG_RESOLVER_AGENT.md"
UNVERSIONED = "unversioned"


def agent_version(path: Union[str, Path]) -> str:
    """First 8 hex characters of the sha1 of the agent file's body (the text after its
    ``---`` frontmatter), or ``"unversioned"`` when the file cannot be read."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return UNVERSIONED
    if text.startswith("---\n"):
        end = text.find("\n---\n", 3)
        if end != -1:
            text = text[end + len("\n---\n"):]
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


RESOLVER_VERSION = agent_version(AGENT_FILE)


def pick_key(genome: str, node: str, full_name: str, node_type: str,
             version: Optional[str] = None) -> str:
    """sha1 (hex) of the four fields and the resolver version (``RESOLVER_VERSION`` when not
    given) joined by ``\\x1f``. kegg_prepare and kegg_ground both key picks with it."""
    version = RESOLVER_VERSION if version is None else version
    text = _SEP.join((genome or "", node or "", full_name or "", node_type or "", version))
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def same_candidates(record: dict, candidates: List[dict]) -> bool:
    """Was the cached ``record`` made from the same candidate ids as ``candidates`` (the
    current list)? A changed list (a KEGG release, a changed rule) means the pick, ``none``
    included, must be asked again."""
    def ids(cands) -> set:
        return {c.get("id") for c in cands or [] if isinstance(c, dict)}
    return isinstance(record, dict) and ids(record.get("candidates")) == ids(candidates)


def _path(cache_dir: str) -> str:
    return os.path.join(cache_dir, PICKS_FILE)


def load_picks(cache_dir: str) -> Dict[str, dict]:
    """{key: record}; the last record of a key wins. Empty when there is no cache file."""
    picks: Dict[str, dict] = {}
    try:
        with open(_path(cache_dir), encoding="utf-8") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("key"):
                    picks[record["key"]] = record
    except FileNotFoundError:
        pass
    return picks


def _ends_torn(fd: int) -> bool:
    """Is the file non-empty without a final newline?"""
    size = os.fstat(fd).st_size
    return size > 0 and os.pread(fd, 1, size - 1) != b"\n"


def append_picks(cache_dir: str, records: List[dict]) -> None:
    """Append ``records`` in one ``write`` to a file opened with ``O_APPEND``: runs sharing the
    cache never interleave their lines. When the file does not end in a newline (a write cut
    short), the text starts with one, so the torn line stays alone and is skipped on load.
    Nothing to append: the file is not touched."""
    if not records:
        return
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records)
    os.makedirs(cache_dir, exist_ok=True)
    fd = os.open(_path(cache_dir), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        if _ends_torn(fd):   # a cut-short last line must not swallow the first new record
            text = "\n" + text
        data = text.encode("utf-8")
        written = os.write(fd, data)
        while written < len(data):   # a short write (rare): finish it
            written += os.write(fd, data[written:])
    finally:
        os.close(fd)
