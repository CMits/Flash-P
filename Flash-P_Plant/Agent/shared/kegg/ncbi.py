"""NCBI gene names per KEGG organism, from NCBI ``All_Plants.gene_info.gz``.

The second gene-name route: KEGG gene lists of NCBI-id organisms (poplar, sorghum, ...)
carry few or no gene symbols, while NCBI Gene does (Symbol and Synonyms). The big file
(~200 MB) is downloaded once into the KEGG cache directory; one pass writes a small extract
per KEGG organism taxid (``ncbi_gene_info_<taxid>.tsv``: GeneID, Symbol, Synonyms,
description), and only extracts are read afterwards. The download date is written to
``ncbi_gene_info_date.txt``.
"""

from __future__ import annotations

import datetime
import gzip
import shutil
import zlib
import urllib.request
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Tuple

from .client import TAXID, TIMEOUT, KeggUnavailable, _part, _ssl_context

GENE_INFO_URL = ("https://ftp.ncbi.nlm.nih.gov/gene/DATA/GENE_INFO/Plants/"
                 "All_Plants.gene_info.gz")
GENE_INFO_FILE = "All_Plants.gene_info.gz"
DATE_FILE = "ncbi_gene_info_date.txt"

# (GeneID, Symbol, Synonyms, description)
GeneRow = Tuple[str, str, Tuple[str, ...], str]


def _http_download(url: str, dest: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "flashp-kegg/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as resp, \
            open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 20)


def _extract_file(cache_dir: Path, taxid: int) -> Path:
    return cache_dir / f"ncbi_gene_info_{taxid}.tsv"


def _ensure_gene_info(cache_dir: Path, download: Callable[[str, Path], None]) -> Path:
    big = cache_dir / GENE_INFO_FILE
    if big.is_file():
        return big
    cache_dir.mkdir(parents=True, exist_ok=True)
    part = _part(big)
    try:
        download(GENE_INFO_URL, part)
    except Exception as exc:   # any transport failure means the source is unavailable
        part.unlink(missing_ok=True)
        raise KeggUnavailable(f"NCBI gene_info download failed: {exc}") from exc
    part.replace(big)
    (cache_dir / DATE_FILE).write_text(
        f"{GENE_INFO_URL} downloaded {datetime.date.today().isoformat()}\n", encoding="utf-8")
    return big


def _write_extracts(big: Path, cache_dir: Path, taxids: Iterable[int]) -> None:
    """One pass over the big file; one extract per taxid (written atomically).

    An unreadable or corrupt big file is deleted, with every half-written extract, so the
    next run downloads it again.
    """
    wanted = {str(t): _extract_file(cache_dir, t) for t in taxids}
    part_paths = {t: _part(path) for t, path in wanted.items()}
    parts = {t: open(path, "w", encoding="utf-8") for t, path in part_paths.items()}
    try:
        with gzip.open(big, "rt", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                tax, _, rest = line.partition("\t")
                out = parts.get(tax)
                if out is None:
                    continue
                f = line.rstrip("\n").split("\t")
                # tax_id GeneID Symbol LocusTag Synonyms dbXrefs chromosome map_location description
                out.write("\t".join((f[1], f[2], f[4], f[8])) + "\n")
    except (OSError, EOFError, IndexError, zlib.error) as exc:
        for out in parts.values():
            out.close()
        for path in part_paths.values():
            path.unlink(missing_ok=True)
        big.unlink(missing_ok=True)
        raise KeggUnavailable(f"NCBI gene_info unreadable (deleted for re-download): {exc}") \
            from exc
    for out in parts.values():
        out.close()
    for tax, path in wanted.items():
        part_paths[tax].replace(path)


def gene_rows(taxid: int, cache_dir: str,
              download: Optional[Callable[[str, Path], None]] = None) -> List[GeneRow]:
    """NCBI genes of one taxid as (GeneID, Symbol, Synonyms, description)."""
    cache = Path(cache_dir)
    extract = _extract_file(cache, taxid)
    if not extract.is_file():
        big = _ensure_gene_info(cache, download or _http_download)
        missing = {t for t in set(TAXID.values()) | {taxid}
                   if not _extract_file(cache, t).is_file()}
        _write_extracts(big, cache, missing)
    rows: List[GeneRow] = []
    for line in extract.read_text(encoding="utf-8").splitlines():
        gene_id, symbol, synonyms, description = (line.split("\t") + ["", "", "", ""])[:4]
        syns = tuple(s for s in synonyms.split("|") if s and s != "-")
        rows.append((gene_id, symbol if symbol != "-" else "", syns,
                     description if description != "-" else ""))
    return rows
