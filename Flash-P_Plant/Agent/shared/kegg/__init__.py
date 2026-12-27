"""
FLASH-P KEGG grounding — species-specific metabolic reactions from KEGG.

  ``client``  cached KEGG REST client (one file per path, shared across runs);
              ``organism_for`` / ``taxid_for`` for any species with a KEGG genome (fixed
              tables as overrides, else looked up in KEGG).
  ``genome``  ``choose_genome``: the species' own genome, else a same-genus, else a
              same-family plant genome (KEGG br08610, NCBI lineage), never further.
  ``graph``   the trait species' reaction graph, parsed from its metabolic KGML maps;
              only reactions with at least one species gene are kept (``ko:`` ortholog
              entries never count).
  ``names``   node name -> species gene ids / KEGG compound ids (exact symbols and
              synonyms only; hormone classes via the active-form table ``hormones.json``),
              and the cofactor set ``COFACTORS``.
  ``ncbi``    NCBI gene names per organism taxid (All_Plants.gene_info, downloaded once,
              one small extract per taxid), the second gene-name route.
  ``match``   ``match_edge``: does a gene/metabolite -> metabolite/hormone edge follow the
              species' reactions within 3 steps (cofactors never bridge; reversible
              crossings flagged)?

No model calls; KEGG unreachable raises ``KeggUnavailable``.
"""

from __future__ import annotations

from .client import ORGANISM, TAXID, KeggClient, KeggUnavailable, organism_for, taxid_for
from .genome import GenomeChoice, choose_genome
from .graph import Reaction, SpeciesGraph, build_species_graph, metabolic_maps, parse_kgml

__all__ = [
    "ORGANISM", "TAXID", "KeggClient", "KeggUnavailable", "organism_for", "taxid_for",
    "GenomeChoice", "choose_genome",
    "Reaction", "SpeciesGraph", "build_species_graph", "metabolic_maps", "parse_kgml",
]
