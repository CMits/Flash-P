"""Cached KEGG REST client; trait species -> KEGG organism code and NCBI taxid.

``organism_for`` and ``taxid_for`` work for any species with a KEGG genome: the fixed tables
``ORGANISM`` / ``TAXID`` are checked first (overrides, and a no-request fast path), then KEGG
itself (``find/genome/<Genus>+<species>``, ``get/gn:<org>``). A species without a KEGG
genome gets no grounding; nothing is borrowed from another species. A "no genome" answer is
cached like every other response, so a genome KEGG adds later is seen only after the cache
is cleared.

Every response is stored on disk, one file per REST path, in a cache shared across runs
(``$FLASHP_KEGG_CACHE`` or ``~/.cache/flashp/kegg``), so reruns cost nothing and are
reproducible. The KEGG release (database dates from ``info/kegg``) is written to
``release.txt`` in the cache before the first network fetch, so cached data can be dated.

Uncached requests are spaced >= 0.35 s apart: KEGG asks for at most 3 requests/s.
"""

from __future__ import annotations

import os
import re
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Optional

BASE_URL = "https://rest.kegg.jp"
MIN_INTERVAL = 0.35   # seconds between uncached requests (KEGG: <= 3 requests/s)
TIMEOUT = 60

# Overrides for species with several KEGG genomes (Oryza sativa: osa, not dosa), and a
# no-request fast path. Any other species is looked up in KEGG (``organism_for``).
ORGANISM = {
    "Arabidopsis thaliana": "ath",
    "Oryza sativa": "osa",
    "Zea mays": "zma",
    "Sorghum bicolor": "sbi",
    "Triticum aestivum": "taes",
    "Solanum lycopersicum": "sly",
    "Solanum tuberosum": "sot",
    "Glycine max": "gmx",
    "Brassica napus": "bna",
    "Nicotiana tabacum": "nta",
    "Populus trichocarpa": "pop",
    "Capsicum annuum": "cann",
    "Malus domestica": "mdm",
    "Medicago truncatula": "mtr",
}

# NCBI taxid of each KEGG organism: the NCBI gene_info rows its genes are named from
# (Oryza sativa: the Japonica Group taxid, on which KEGG osa is built). Overrides and a
# no-request fast path; any other organism's taxid is read from its KEGG genome entry.
TAXID = {
    "ath": 3702, "osa": 39947, "zma": 4577, "sbi": 4558, "taes": 4565, "sly": 4081,
    "sot": 4113, "gmx": 3847, "bna": 3708, "nta": 4097, "pop": 3694, "cann": 4072,
    "mdm": 3750, "mtr": 3880,
}

# Databases whose dates identify the data the graph is built from.
_RELEASE_DBS = ("pathway", "genes", "compound", "reaction")


def _part(path: Path) -> Path:
    """Temporary name for ``path`` while it is written, unique to this process: runs sharing
    the cache never write the same file, and a reader only ever sees a finished one."""
    return path.with_name(f"{path.name}.{os.getpid()}.part")


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _part(path)
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


class KeggUnavailable(RuntimeError):
    """KEGG could not be reached (or returned nothing) for a path that is not cached."""


_HYBRID_MARKERS = ("x", "\u00d7")   # "Citrus x sinensis", "Citrus \u00d7 sinensis"


def _genome_code(lines: str, name: str) -> Optional[str]:
    """Org code of the first ``find/genome`` line whose species name is exactly ``name``
    (lower case), followed by the end, a space or "(". None when no line matches."""
    for line in lines.splitlines():
        _, _, entry = line.partition("\t")
        codes, sep, listed = entry.partition("; ")
        if not sep:
            continue
        listed = listed.strip().lower().replace("\u00d7", "x")
        if listed == name or (listed.startswith(name) and listed[len(name)] in " ("):
            return codes.split(",")[0].strip() or None
    return None


def organism_for(species: str, client: Optional["KeggClient"] = None) -> Optional[str]:
    """KEGG organism code for a species name, matched on genus + species (case-insensitive).

    The name is genus + species ("Eucalyptus grandis"), or, when the second word is a hybrid
    marker (x, X, \u00d7), genus + x + epithet ("Citrus x sinensis"); further words (subspecies,
    cultivar) are ignored. A genus alone, or a marker with no epithet ("Mentha x"), matches
    nothing and makes no request. The ``ORGANISM`` table decides first (no request).
    Otherwise, with a ``client``, KEGG's ``find/genome/<words joined by +>`` is read (one
    cached request): the first genome whose name is exactly the species name, followed by
    the end, a space or "(", gives the code. A hybrid with no match is looked up once more
    with the marker dropped ("Citrus sinensis": the same species under KEGG's name), with the
    same exact-name rule, so another hybrid of the genus ("Citrus x clementina") is never
    taken. None when no genome matches. Without a client: the table only. Raises
    ``KeggUnavailable`` when a lookup cannot reach KEGG.
    """
    words = (species or "").split()
    if len(words) < 2:
        return None
    genus, second = words[0].capitalize(), words[1].lower()
    if second in _HYBRID_MARKERS:
        if len(words) < 3:
            return None
        candidates = [(genus, "x", words[2].lower()), (genus, words[2].lower())]
    else:
        candidates = [(genus, second)]
    for parts in candidates:
        name = " ".join(parts).lower()
        for listed, code in ORGANISM.items():
            if listed.lower() == name:
                return code
        if client is None:
            continue
        query = "+".join(urllib.parse.quote(w, safe="") for w in parts)
        code = _genome_code(client.get(f"find/genome/{query}", allow_empty=True), name)
        if code:
            return code
    return None


def taxid_for(org: str, client: Optional["KeggClient"] = None) -> Optional[int]:
    """NCBI taxid of a KEGG organism: the ``TAXID`` table first (no request); else, with a
    ``client``, the ``TAXONOMY    TAX:<n>`` line of its genome entry ``get/gn:<org>``.
    None when unknown (no client and not in the table, or no TAXONOMY line). Raises
    ``KeggUnavailable`` for an org code KEGG does not know (the request fails), as for KEGG
    unreachable; the org always comes from ``organism_for``, so this does not arise there."""
    if org in TAXID:
        return TAXID[org]
    if client is None or not org:
        return None
    for line in client.get(f"get/gn:{org}").splitlines():
        match = re.match(r"TAXONOMY\s+TAX:(\d+)", line)
        if match:
            return int(match.group(1))
    return None


def _ssl_context() -> ssl.SSLContext:
    # Same choice as provenance.litapi: certifi's bundle when present (WSL CA stores
    # are sometimes incomplete), else the system default.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _http_fetch(path: str) -> str:
    request = urllib.request.Request(f"{BASE_URL}/{path}",
                                     headers={"User-Agent": "flashp-kegg/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as resp:
        return resp.read().decode("utf-8")


def _release_from_info(info: str) -> str:
    """One-line release label from ``info/kegg``.

    Older KEGG output carries a "Release N" line; current output lists per-database dates.
    """
    for line in info.splitlines():
        match = re.search(r"Release\s+\S+.*", line)
        if match:
            return match.group(0).strip()
    dates = []
    for line in info.splitlines():
        fields = line.split()
        if len(fields) >= 3 and fields[0] in _RELEASE_DBS:
            dates.append(f"{fields[0]} {fields[-1]}")
    if not dates:
        raise KeggUnavailable("info/kegg gave no release or database dates")
    return "; ".join(dates)


class KeggClient:
    """``get(path)`` returns the KEGG REST response for ``path``, from disk when cached."""

    def __init__(self, cache_dir: Optional[str] = None,
                 fetch: Optional[Callable[[str], str]] = None,
                 min_interval: float = MIN_INTERVAL):
        if cache_dir is None:
            cache_dir = os.environ.get("FLASHP_KEGG_CACHE") or str(
                Path.home() / ".cache" / "flashp" / "kegg")
        self.cache_dir = cache_dir
        self._fetch = fetch or _http_fetch
        self._min_interval = min_interval
        self._last_request = 0.0

    def _cache_file(self, path: str) -> Path:
        # "get/ath00941/kgml" -> "get_ath00941_kgml"
        return Path(self.cache_dir) / re.sub(r"[^A-Za-z0-9.+-]", "_", path)

    def _release_file(self) -> Path:
        return Path(self.cache_dir) / "release.txt"

    def _network(self, path: str, allow_empty: bool = False) -> str:
        wait = self._min_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        try:
            text = self._fetch(path)
        except Exception as exc:   # any transport failure means KEGG is unavailable
            raise KeggUnavailable(f"KEGG request failed for {path}: {exc}") from exc
        finally:
            self._last_request = time.monotonic()
        if not allow_empty and (not text or not text.strip()):
            raise KeggUnavailable(f"KEGG returned nothing for {path}")
        return text

    def get(self, path: str, allow_empty: bool = False) -> str:
        """``allow_empty``: an empty answer is a result (a ``find`` with no hit), cached like
        any other; otherwise it means KEGG is unavailable."""
        cached = self._cache_file(path)
        if cached.is_file():
            return cached.read_text(encoding="utf-8")
        if not self._release_file().is_file():
            self.release()   # date the cache before its first data file
        text = self._network(path, allow_empty) or ""
        _write_atomic(cached, text)   # never leave a half-written cache file
        return text

    def release(self) -> str:
        """KEGG release of the cached data (stored in ``release.txt`` on first fetch)."""
        stored = self._release_file()
        if stored.is_file():
            return stored.read_text(encoding="utf-8").strip()
        label = _release_from_info(self._network("info/kegg"))
        _write_atomic(stored, label + "\n")
        return label
