"""
Schemas for Step 5 (REFINEMENT) output files.

- refinement_report.json
- iteration_N/fixes_applied.json
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from .common import DoiStr, FlashPMetadata


class FixApplied(BaseModel):
    """One targeted fix applied during refinement."""
    iteration: int
    action: str = Field(
        description="edge_removal, edge_addition, perturbation_encoding, sign_change, "
                    "test_relabel (needs test_id, doi and a verbatim quote), "
                    "test_exclusion (needs test_id and reason), "
                    "node_split (merge repair: needs split_node and split_into)"
    )
    description: str
    reason: str
    biological_justification: str = ""
    source: str = Field(default="", description="Source node (for edge changes)")
    target: str = Field(default="", description="Target node (for edge changes)")
    sign: Optional[int] = None
    modifier_type: Optional[str] = None
    value: Optional[float] = None
    # Quote gate (spec D4/§5.3): a label edit must cite the paper and carry a verbatim
    # sentence from it; without a quote the test is excluded instead.
    doi: DoiStr = Field(default="", description="DOI of the paper the quote comes from")
    quote: str = Field(default="", description="Verbatim sentence from that paper")
    original_edge_doi: DoiStr = Field(default="", description="Original relationship citation for a removal")
    original_edge_quote: str = Field(default="", description="Verbatim original relationship evidence reviewed before removal")
    context_justification: str = Field(default="", description="Why the original source context does not support retaining the edge")
    # Joins a relabel or exclusion to its test (structure check 8, addendum §1.2).
    test_id: str = Field(default="", description="Test the fix changes (label change or exclusion)")
    # Merge repair (merge_repair.check_fixes): why an edge is removed, the longer route a
    # redundant shortcut duplicates, a wrong name-sync join split back into its source
    # networks' nodes, and the name-sync decision an encoding fix follows from.
    removal_reason: Optional[Literal["unconfirmed_evidence", "redundant_shortcut"]] = None
    route: List[str] = Field(default_factory=list,
                             description="redundant_shortcut: the same-sign route source -> ... -> target")
    split_node: str = Field(default="", description="node_split: the joined node")
    split_into: Dict[str, str] = Field(default_factory=dict,
                                       description="node_split: {network abbreviation: node id}")
    name_sync_cid: str = Field(default="", description="perturbation_encoding in merge repair: "
                                                       "the name_map.json decision (cid) that caused it")


class IterationRecord(BaseModel):
    """Summary of one refinement iteration."""
    iteration: int
    description: str = ""
    # None where the method was not run (merge repair validates with the ODE only)
    algebraic_accuracy: Optional[float]
    ode_accuracy: float
    rwr_accuracy: Optional[float]
    failures: List[str] = Field(default_factory=list)
    fixes_applied: int = 0
    edges_added: int = 0
    edges_removed: int = 0


class BestModel(BaseModel):
    location: str = ""
    algebraic_accuracy: Optional[float]
    ode_accuracy: float
    rwr_accuracy: Optional[float]
    total_nodes: int = 0
    total_edges: int = 0


class RefinementReportMetadata(FlashPMetadata):
    iterations_run: int
    best_iteration: int


class RefinementReportFile(BaseModel):
    metadata: RefinementReportMetadata
    iteration_history: List[IterationRecord]
    fixes_applied: List[FixApplied]
    best_model: BestModel


class IterationFixesFile(BaseModel):
    """Per-iteration fixes file (iteration_N/fixes_applied.json)."""
    iteration: int
    date: str
    fixes: List[FixApplied]
    results: Dict[str, Any] = Field(default_factory=dict)
