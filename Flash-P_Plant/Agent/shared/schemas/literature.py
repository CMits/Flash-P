"""
FLASH-P **Light** schemas for Step 1 (LITERATURE REVIEW) output files.

- curated_edges.json     -> {metadata, nodes:{name:type}, edges:[{eid,s,t,x,d}]}
- perturbation_dataset.json -> {metadata, perturbations:[{id,g,pt,ed,sp,d,inv}]}

Short keys via aliases; readable long keys still accepted (populate_by_name).
Provenance collapses to a single ``doi`` string. ``source_type``/``target_type``
move off every edge into the file-level ``nodes`` map. See ../LEXICON.md.
"""

from __future__ import annotations

from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, StringConstraints, field_validator, model_validator

from .common import Direction, DoiStr, FlashPMetadata, NodeType, Sign, SlimModel


# ============================================================================
# curated_edges.json  (full literature repository)
# ============================================================================

class CuratedEdge(SlimModel):
    edge_id: str = Field(alias="eid", description="Unique edge id, e.g. E001")
    source: str = Field(alias="s")
    target: str = Field(alias="t")
    sign: Sign = Field(alias="x", description="1 = activation, -1 = inhibition")
    doi: DoiStr = Field(default="", alias="d", description="Primary supporting DOI")
    # The search-snippet sentence Step 1 confirmed the sign from, copied exactly. Step
    # 1.6 looks it up in the cited paper (provenance/quote.py). Absent = none recorded.
    quote: str = Field(
        default="", alias="qt",
        description="Snippet sentence the sign was confirmed from, copied verbatim")
    # Written by Step 1.6, and only when the claim could NOT be grounded ("q"). Absent
    # means grounded — which is the common case, so the Light file stays lean and the
    # field's mere presence is the signal the BUILDER acts on. Never hand-edit it.
    verification: str = Field(
        default="", alias="v",
        description="'q' = quarantine: Step 1.6 found no paper stating this claim")
    # Unconfirmed edge kept to close a known gap (spec §3 "unconfirmed-edge policy").
    # Absent = False, like ``v``; dump_slim omits it when False.
    gap: bool = Field(
        default=False, alias="gap",
        description="True = unconfirmed edge kept to fill a known mechanistic gap")

    # Legacy: written by the retired Step 1.7 name check (declared_names.py, removed
    # 2026-10-09) for an ungrounded edge: {node: the words its ``qt`` uses for that node}.
    # Kept so older files still load; verify_evidence.py still reads it. Absent = none.
    declared_names: Dict[str, str] = Field(
        default_factory=dict, alias="qn",
        description="node -> the name the edge's quoted sentence uses for it (legacy)")

    @field_validator("gap", mode="before")
    @classmethod
    def _blank_gap_is_false(cls, v):
        # A TOON row for an edge without ``gap`` decodes the cell as "" (the column
        # exists because another edge set it). Absent means False.
        return False if v is None or v == "" else v


class PhenotypeOrientation(FlashPMetadata):
    """Fixed by /run-flashp at run start (addendum P5) and written by Step 1 into the
    metadata of both Step 1 files: BUILDER reads the curated-edges copy, because the
    held-out rule bars it from the tests. Empty = not recorded (legacy runs)."""
    phenotype_node: str = Field(
        default="", description="The PHENOTYPE node: the trait as a measurable quantity")
    phenotype_up: str = Field(
        default="", description="One sentence saying what an increase at the node means")
    phenotype_components: List[str] = Field(
        default_factory=list,
        description="A composite trait's dimensions, the size of one organ (grain length, "
                    "width, thickness; fruit length, diameter); empty for any other trait")


class CuratedEdgesMetadata(PhenotypeOrientation):
    total_edges: Optional[int] = None


class CuratedEdgesFile(SlimModel):
    metadata: CuratedEdgesMetadata
    # node -> type, stored ONCE (replaces per-edge source_type/target_type)
    nodes: Dict[str, NodeType] = Field(default_factory=dict)
    # node -> its full name ("1-deoxy-D-xylulose 5-phosphate reductoisomerase" for DXR),
    # written by Step 1. The evidence reader is given it beside the node name, so a paper
    # that spells the name out is matched by its words, not by the reader's recall.
    # Optional: absent for a node Step 1 named no further, and in older files.
    full_names: Dict[str, str] = Field(
        default_factory=dict, alias="fn",
        description="node -> full name, for the Step 1.6 evidence reader")
    edges: List[CuratedEdge]


# ============================================================================
# perturbation_dataset.json  (raw, before reconciliation)
# ============================================================================

class RawPerturbation(SlimModel):
    test_id: str = Field(alias="id", description="Sequential ID: T001, ...")
    gene: str = Field(alias="g")
    # free string (short codes in LEXICON.md, e.g. ko/oe/kd); long form also fine
    perturbation_type: str = Field(alias="pt")
    expected_direction: Direction = Field(alias="ed")
    species: str = Field(default="", alias="sp")
    doi: DoiStr = Field(default="", alias="d")
    # See CuratedEdge.quote — the sentence the expected direction was confirmed from.
    quote: str = Field(
        default="", alias="qt",
        description="Snippet sentence the direction was confirmed from, copied verbatim")
    # See CuratedEdge.verification — same meaning, same "absent = grounded" convention.
    verification: str = Field(
        default="", alias="v",
        description="'q' = quarantine: Step 1.6 found no paper stating this claim")
    # Phenotype orientation (addendum P5): ``ed`` is always the direction of the
    # phenotype node; a paper that reports the inverse measure is reversed and marked.
    # Absent = False; dump_slim omits it when False.
    inverse_measure: bool = Field(
        default=False, alias="inv",
        description="The paper reports the inverse measure of the phenotype node; "
                    "Step 1 reversed ed")

    @field_validator("inverse_measure", mode="before")
    @classmethod
    def _blank_inv_is_false(cls, v):
        # Same TOON convention as CuratedEdge.gap: a missing cell decodes as "".
        return False if v is None or v == "" else v


class PerturbationDatasetMetadata(PhenotypeOrientation):
    total_perturbations: Optional[int] = None


class PerturbationDatasetFile(SlimModel):
    metadata: PerturbationDatasetMetadata
    perturbations: List[RawPerturbation]


# ============================================================================
# step1_report.json  (Step 1's account of its test discovery)
# ============================================================================

_TEST_ID = r"^T\d{3,}$"
_EDGE_ID = r"^E\d{3,}$"


class DraftRelationshipTarget(BaseModel):
    source: str = Field(min_length=1)
    target: str = Field(min_length=1)
    sign: Optional[Sign] = None


class DraftExperimentTarget(BaseModel):
    gene: str = Field(min_length=1)
    perturbation_type: str = Field(min_length=1)
    direction: Optional[Direction] = None


class DraftCoverageTarget(BaseModel):
    """One planned mechanism or experiment, with evidence-linked search status."""
    mechanism: Optional[str] = None  # Legacy free-text label.
    relationship: Optional[DraftRelationshipTarget] = None
    experiment: Optional[DraftExperimentTarget] = None
    status: Literal["planned", "supported", "unresolved"]
    records: List[Annotated[str, StringConstraints(pattern=r"^[ET]\d{3,}$")]] = Field(default_factory=list)
    note: Optional[str] = None

    @model_validator(mode="after")
    def status_requires_records(self):
        if self.relationship and self.experiment:
            raise ValueError("list one relationship or one experiment per target")
        if not (self.relationship or self.experiment or self.mechanism):
            raise ValueError("a target needs a relationship or experiment")
        if self.status == "supported" and not self.records:
            raise ValueError("a supported target needs at least one edge or test ID")
        if self.status != "supported" and self.records:
            raise ValueError("only supported targets can cite edge or test IDs")
        if len(set(self.records)) != len(self.records):
            raise ValueError("target record IDs must be unique")
        return self


class DraftCoverageItem(BaseModel):
    """A biological topic and its individual planned mechanisms or experiments."""
    topic: str = Field(min_length=1)
    modality: str = Field(min_length=1)
    status: Literal["planned", "active", "covered", "partial", "unresolved"]
    note: Optional[str] = None
    targets: List[DraftCoverageTarget] = Field(default_factory=list)

    @model_validator(mode="after")
    def status_matches_targets(self):
        # Earlier saved reports only recorded topic status and notes.
        if not self.targets:
            if self.status == "partial":
                raise ValueError("partial coverage requires explicitly listed targets")
            return self
        states = {target.status for target in self.targets}
        expected = ("planned" if states == {"planned"} else "active" if "planned" in states
                    else "covered" if states == {"supported"} else "unresolved" if states == {"unresolved"}
                    else "partial")
        if self.status != expected and self.status != "active":
            raise ValueError(f"topic status must be {expected} for the listed targets")
        return self


class Step1Draft(BaseModel):
    """Counts in the knowledge-first draft, before any *Test discovery* search."""
    edges: int = Field(ge=0)
    tests: int = Field(ge=0)
    coverage: List[DraftCoverageItem] = Field(default_factory=list)


class DiscoveryQuery(BaseModel):
    """One *Test discovery* search, as sent, and the tests it added (may be none)."""
    query: str = Field(min_length=1)
    family: Literal["genetic", "treatment", "combination"]
    tests: List[Annotated[str, StringConstraints(pattern=_TEST_ID)]] = Field(default_factory=list)


class DiscoveredGene(BaseModel):
    """A gene or input that discovery brought in: its tests and its linking edges."""
    name: str = Field(min_length=1)
    tests: List[Annotated[str, StringConstraints(pattern=_TEST_ID)]] = Field(default_factory=list)
    linking_edges: List[Annotated[str, StringConstraints(pattern=_EDGE_ID)]] = Field(
        default_factory=list,
        description="Edges to a draft node other than the PHENOTYPE node; empty = none confirmed")


class Step1Fulltext(BaseModel):
    """What *Results reading* added: papers read, candidates kept, the tests accepted."""
    papers: int = Field(ge=0)
    candidates: int = Field(ge=0)
    accepted: List[Annotated[str, StringConstraints(pattern=_TEST_ID)]] = Field(default_factory=list)


class Step1ReportFile(BaseModel):
    """data/step1_report.json (LITERATURE_REVIEW_AGENT.md -> Test discovery). Readable keys."""
    metadata: FlashPMetadata
    draft: Step1Draft
    discovery_queries: List[DiscoveryQuery] = Field(default_factory=list)
    new_genes: List[DiscoveredGene] = Field(default_factory=list)
    fulltext: Optional[Step1Fulltext] = None
