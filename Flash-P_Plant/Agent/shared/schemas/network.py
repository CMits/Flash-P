"""
FLASH-P **Light** schemas for Step 2 (BUILDER) output files.

- network.json            -> nodes {id,ty,fn,src,mb} + edges {s,t,x,eid,d}
- algebraic_equations.json -> equations {n,ty,src,a,inh,f} + readable `parameters`
- ode_equations.json       -> equations {n,a,inh,f}
- node_annotations.json    -> annotations {n,fn,ty,desc,src}   (degrees recomputable -> dropped)

`effect`/`mechanism`/`evidence` are gone from edges; `effect` is derived from
`sign` at export/cytoscape. See ../LEXICON.md.
"""

from __future__ import annotations

from typing import List, Optional

from pydantic import Field, field_validator, model_validator

from .common import DoiStr, FlashPMetadata, NodeType, Sign, SlimModel


# ============================================================================
# network.json
# ============================================================================

class NetworkNode(SlimModel):
    id: str
    type: NodeType = Field(alias="ty")
    full_name: str = Field(default="", alias="fn")
    is_source: Optional[bool] = Field(default=None, alias="src")
    # Composite / family node (addendum P6): the genes it stands for. Structure check 6
    # grounds a composite edge through these members; dump_slim omits the key when empty.
    members: List[str] = Field(
        default_factory=list, alias="mb",
        description="Members of a composite or family node (>= 2 when present)")
    # Aliases (BUILDER_AGENT.md §9.1): curated nodes that are this same gene under another name —
    # its ortholog named for another species, or another name of the locus. Unlike a composite
    # member, a test on an alias is a test on this node at the full modifier (rt: oa). Structure
    # check 6 grounds this node's edges through its aliases' curated edges, as for members.
    aliases: List[str] = Field(
        default_factory=list, alias="al",
        description="Curated nodes that are this same gene (ortholog or other name)")
    # ENVIRONMENT node: the conditions, named as the tests name them in g, that its wild-type
    # level (1.0) stands for — a test under one of them is compared with wild type.
    wild_type: List[str] = Field(
        default_factory=list, alias="wt",
        description="Conditions the node's wild-type level (1.0) stands for, as tests name them")

    @field_validator("members", "aliases", "wild_type", mode="before")
    @classmethod
    def _blank_members_is_empty(cls, v):
        return [] if v is None or v == "" else v

    @model_validator(mode="after")
    def _check_aliases(self):
        if not self.aliases:
            return self
        cleaned = [a.strip() for a in self.aliases]
        if any(not a for a in cleaned):
            raise ValueError(f"node {self.id!r}: al holds an empty alias")
        lowered = [a.lower() for a in cleaned]
        if len(set(lowered)) != len(lowered):
            raise ValueError(f"node {self.id!r}: al lists a duplicate alias {cleaned}")
        if self.id.strip().lower() in lowered:
            raise ValueError(f"node {self.id!r}: al must not list the node's own id")
        overlap = set(lowered) & {m.strip().lower() for m in self.members}
        if overlap:
            raise ValueError(f"node {self.id!r}: {sorted(overlap)} is both a member (mb) and an alias (al)")
        self.aliases = cleaned
        return self

    @model_validator(mode="after")
    def _check_members(self):
        if not self.members:
            return self
        cleaned = [m.strip() for m in self.members]
        if any(not m for m in cleaned):
            raise ValueError(f"node {self.id!r}: mb holds an empty member name")
        lowered = [m.lower() for m in cleaned]
        if len(set(lowered)) != len(lowered):
            raise ValueError(f"node {self.id!r}: mb lists a duplicate member {cleaned}")
        if self.id.strip().lower() in lowered:
            raise ValueError(f"node {self.id!r}: mb must not list the node's own id")
        if len(cleaned) < 2:
            raise ValueError(f"node {self.id!r}: mb needs at least 2 members, got {cleaned}")
        self.members = cleaned
        return self


class NetworkEdge(SlimModel):
    source: str = Field(alias="s")
    target: str = Field(alias="t")
    sign: Sign = Field(alias="x", description="1 = activation, -1 = inhibition")
    edge_id: str = Field(default="", alias="eid")
    doi: DoiStr = Field(default="", alias="d")


class NetworkGate(SlimModel):
    """An environment gate (``Agent/shared/gates.py``): the target acts only under the named
    condition ``on`` of ENVIRONMENT node ``e``. Gene level (``n``) or edge level (``s``, ``t``)."""
    gate_id: str = Field(alias="gid")
    node: Optional[str] = Field(default=None, alias="n")
    source: Optional[str] = Field(default=None, alias="s")
    target: Optional[str] = Field(default=None, alias="t")
    env: str = Field(alias="e")
    on: str
    evidence: str = Field(default="pair", alias="ev")
    doi: DoiStr = Field(default="", alias="d")
    tests: List[str] = Field(default_factory=list)
    quote: str = Field(default="", alias="qt")

    @model_validator(mode="after")
    def _one_target(self):
        gene_level = self.node is not None
        edge_level = self.source is not None or self.target is not None
        if gene_level == edge_level or (edge_level and not (self.source and self.target)):
            raise ValueError(f"gate {self.gate_id!r}: give either n (gene level) or both s and t (edge level)")
        if self.evidence not in ("pair", "sentence"):
            raise ValueError(f"gate {self.gate_id!r}: ev must be pair or sentence, got {self.evidence!r}")
        return self


class NetworkMetadata(FlashPMetadata):
    total_nodes: Optional[int] = None
    total_edges: Optional[int] = None
    source_nodes: Optional[int] = None
    source_percentage: Optional[float] = None


class NetworkFile(SlimModel):
    metadata: NetworkMetadata
    nodes: List[NetworkNode]
    edges: List[NetworkEdge]
    gates: List[NetworkGate] = Field(default_factory=list)


# ============================================================================
# algebraic_equations.json
# ============================================================================

class AlgebraicParameters(SlimModel):
    """Load-bearing constants — kept READABLE (one block per file)."""
    epsilon: float = 0.1
    K: float = 10.0
    activator_floor: float = 0.01
    damping: float = 0.7
    direction_threshold: float = 0.01  # must equal validation_common.DIRECTION_THRESHOLD (tests/test_gaps.py)
    max_iterations: int = 100
    convergence_tolerance: float = 0.0001


class AlgebraicEquation(SlimModel):
    node: str = Field(alias="n")
    type: NodeType = Field(alias="ty")
    is_source: bool = Field(default=False, alias="src")
    activators: List[str] = Field(default_factory=list, alias="a")
    inhibitors: List[str] = Field(default_factory=list, alias="inh")
    formula: str = Field(alias="f")


class AlgebraicEquationsMetadata(FlashPMetadata):
    total_equations: Optional[int] = None


class AlgebraicEquationsFile(SlimModel):
    metadata: AlgebraicEquationsMetadata
    parameters: AlgebraicParameters = Field(default_factory=AlgebraicParameters)
    equations: List[AlgebraicEquation]


# ============================================================================
# ode_equations.json
# ============================================================================

class ODEEquation(SlimModel):
    node: str = Field(alias="n")
    activators: List[str] = Field(default_factory=list, alias="a")
    inhibitors: List[str] = Field(default_factory=list, alias="inh")
    formula: str = Field(alias="f")


class ODEEquationsMetadata(SlimModel):
    method: str = "ODE (Hill Functions)"
    K: float = 1.0
    n: int = 2
    direction_threshold: float = 0.01  # must equal validation_common.DIRECTION_THRESHOLD (tests/test_gaps.py)
    activator_floor: float = 0.01


class ODEEquationsFile(SlimModel):
    metadata: ODEEquationsMetadata = Field(default_factory=ODEEquationsMetadata)
    equations: List[ODEEquation]


# ============================================================================
# node_annotations.json  (degrees dropped — recomputable from edges)
# ============================================================================

class NodeAnnotation(SlimModel):
    node: str = Field(alias="n")
    full_name: str = Field(default="", alias="fn")
    type: NodeType = Field(alias="ty")
    description: str = Field(default="", alias="desc")
    is_source: bool = Field(default=False, alias="src")


class NodeAnnotationsMetadata(FlashPMetadata):
    total_nodes: Optional[int] = None


class NodeAnnotationsFile(SlimModel):
    metadata: NodeAnnotationsMetadata
    annotations: List[NodeAnnotation]
