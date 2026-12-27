"""Which KEGG genome grounds a network: the species' own, else a close relative's.

``choose_genome`` tries, in order, and stops at the first that gives a genome:

  1. own     ``organism_for`` (the species' own KEGG genome). A species with its own genome
             always gets it, whatever relatives KEGG has.
  2. genus   a plant genome in KEGG's taxonomy tree (``get/br:br08610``, under
             Viridiplantae) whose species name starts with the same genus (the first word
             of the name; for a hybrid, "Mentha x piperita", still the first word).
  3. family  a plant genome whose nearest ``-aceae`` ancestor in br08610 is the species'
             family: the nearest ``-aceae`` name in its NCBI taxonomy lineage.
  4. none    nothing is borrowed from further away (order, class, ...): reactions are
             species-specific enough that a more distant genome would ground edges the
             species may not have.

Several relatives at the same level: the one with most genes that have a KO
(``link/ko/<org>`` line count) wins; still tied, the alphabetically first code.

The NCBI lineage comes from E-utilities (``esearch`` on ``<binomial>[Scientific Name]``,
then ``efetch``, db=taxonomy); no identifying parameters (email, tool) are sent. It is
cached in the KEGG cache directory as ``ncbi_lineage_<binomial>.txt`` (one name per line;
an empty file only when esearch reports ``<Count>0</Count>``), so it is fetched once. An
error or incomplete NCBI answer is never cached. KEGG or NCBI unreachable raises ``KeggUnavailable``.
"""

from __future__ import annotations

import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .client import (_HYBRID_MARKERS, TIMEOUT, KeggClient, KeggUnavailable, _ssl_context,
                     _write_atomic, organism_for)

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
NCBI_INTERVAL = 0.35   # seconds between the two NCBI requests (<= 3 requests/s, no key)
PLANT_ROOT = "Viridiplantae"

_LEAF = re.compile(r"^([a-z0-9]{3,5})  (\S.*)$")   # "egr  Eucalyptus grandis (rose gum)"
_TRAILING_PAREN = re.compile(r"\s*\([^()]*\)\s*$")


@dataclass(frozen=True)
class GenomeChoice:
    code: Optional[str]
    level: str          # "own" | "genus" | "family" | "none"
    relative: str = ""  # KEGG species name of the borrowed genome


@dataclass(frozen=True)
class PlantGenome:
    code: str
    name: str      # KEGG species name, trailing "(common name)" groups removed
    genus: str     # first word of ``name``
    family: str    # nearest ancestor ending in "aceae" ("" when none)


def _family(names: List[str]) -> str:
    for name in reversed(names):
        if name.endswith("aceae"):
            return name
    return ""


def plant_genomes(client: KeggClient) -> List[PlantGenome]:
    """Every genome under Viridiplantae in ``get/br:br08610`` (one cached request)."""
    ancestors: Dict[int, str] = {}   # depth -> name of the open node at that depth
    genomes: List[PlantGenome] = []
    for line in client.get("get/br:br08610").splitlines():
        if not line or not line[0].isalpha() or not line[0].isupper():
            continue   # "+X", "!", "#" lines
        depth = ord(line[0]) - ord("A")
        text = line[1:].strip()
        for d in [d for d in ancestors if d >= depth]:
            del ancestors[d]
        leaf = _LEAF.match(text)
        if not leaf:
            ancestors[depth] = text
            continue
        lineage = [ancestors[d] for d in sorted(ancestors)]
        if PLANT_ROOT not in lineage:
            continue
        name = leaf.group(2).strip()
        while _TRAILING_PAREN.search(name):
            name = _TRAILING_PAREN.sub("", name)
        genomes.append(PlantGenome(leaf.group(1), name, name.split()[0], _family(lineage)))
    return genomes


def _ko_gene_count(org: str, client: KeggClient) -> int:
    return sum(1 for line in client.get(f"link/ko/{org}", allow_empty=True).splitlines()
               if line.strip())


def _best(relatives: List[PlantGenome], client: KeggClient) -> PlantGenome:
    if len(relatives) == 1:
        return relatives[0]
    return min(relatives, key=lambda g: (-_ko_gene_count(g.code, client), g.code))


def _binomial(species: str) -> Tuple[str, ...]:
    """Genus + epithet, or genus + x + epithet for a hybrid; further words dropped."""
    words = (species or "").split()
    if len(words) >= 3 and words[1].lower() in _HYBRID_MARKERS:
        return (words[0].capitalize(), "x", words[2].lower())
    return tuple([words[0].capitalize()] + [w.lower() for w in words[1:2]]) if words else ()


def _ncbi_fetch(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": "flashp-kegg/1.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT, context=_ssl_context()) as resp:
        return resp.read().decode("utf-8")


def _parse_lineage(species: str, found: str, ids: List[str], record: str) -> List[str]:
    """Lineage from the esearch and efetch bodies. [] only on an explicit "no hit"
    (esearch ``<Count>0</Count>``, no id, no ``<ERROR>``). Any other body without a
    lineage (an ``<ERROR>`` answer, a truncated body, an efetch without ``<Lineage>``) is
    a failed request: ``KeggUnavailable``, so it is never cached as "no hit"."""
    if "<ERROR>" in found:
        raise KeggUnavailable(f"NCBI esearch error for {species}")
    if not ids:
        count = re.search(r"<Count>(\d+)</Count>", found)
        if count and count.group(1) == "0":
            return []
        raise KeggUnavailable(f"NCBI esearch gave neither a count nor an id for {species}")
    match = re.search(r"<Lineage>(.*?)</Lineage>", record, re.S)
    if not match or "<ERROR>" in record:
        raise KeggUnavailable(f"NCBI efetch gave no lineage for {species} (id {ids[0]})")
    return [n.strip() for n in match.group(1).split(";") if n.strip()]


def ncbi_lineage(species: str, cache_dir: str,
                 fetch: Optional[Callable[[str], str]] = None) -> List[str]:
    """NCBI taxonomy lineage of ``species`` (root first), [] when NCBI reports no hit for
    its scientific name. Cached as ``<cache_dir>/ncbi_lineage_<binomial>.txt``, every
    character outside ``[A-Za-z0-9._-]`` turned into ``_``. Raises ``KeggUnavailable`` when
    NCBI cannot be reached or answers with an error or an incomplete body (nothing is cached
    then)."""
    parts = _binomial(species)
    if not parts:
        return []
    # Only [A-Za-z0-9._-] in the file name: a species string never names a path elsewhere.
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", "_".join(parts))
    cached = Path(cache_dir) / f"ncbi_lineage_{safe}.txt"
    if cached.is_file():
        return [n for n in cached.read_text(encoding="utf-8").splitlines() if n.strip()]
    fetch = fetch or _ncbi_fetch
    # Scientific Name only: a synonym or misspelling of another taxon is never matched.
    term = urllib.parse.quote_plus(" ".join(parts) + "[Scientific Name]")
    try:
        found = fetch(f"{EUTILS}/esearch.fcgi?db=taxonomy&term={term}")
        record = ""
        ids = re.findall(r"<Id>(\d+)</Id>", found)
        if ids:
            if fetch is _ncbi_fetch:
                time.sleep(NCBI_INTERVAL)
            record = fetch(f"{EUTILS}/efetch.fcgi?db=taxonomy&id={ids[0]}")
    except Exception as exc:   # any transport failure means NCBI is unavailable
        raise KeggUnavailable(f"NCBI taxonomy request failed for {species}: {exc}") from exc
    lineage = _parse_lineage(species, found, ids, record)
    _write_atomic(cached, "".join(n + "\n" for n in lineage))
    return lineage


def choose_genome(species: str, client: KeggClient,
                  lineage: Optional[Callable[[str], List[str]]] = None) -> GenomeChoice:
    """Own genome, else same genus, else same family (see the module docstring)."""
    own = organism_for(species, client)
    if own:
        return GenomeChoice(own, "own", "")
    parts = _binomial(species)
    if not parts:
        return GenomeChoice(None, "none", "")
    genomes = plant_genomes(client)
    genus = [g for g in genomes if g.genus == parts[0]]
    if genus:
        best = _best(genus, client)
        return GenomeChoice(best.code, "genus", best.name)
    if lineage is None:
        lineage = lambda s: ncbi_lineage(s, client.cache_dir)   # noqa: E731
    family = _family(list(lineage(species)))
    relatives = [g for g in genomes if family and g.family == family]
    if relatives:
        best = _best(relatives, client)
        return GenomeChoice(best.code, "family", best.name)
    return GenomeChoice(None, "none", "")
