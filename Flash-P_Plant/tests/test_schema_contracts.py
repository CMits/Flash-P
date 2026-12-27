#!/usr/bin/env python3
"""
Unit tests for FLASH-P v1.0 Pydantic schemas.

Tests known-good and known-bad examples to ensure schemas enforce the rules.

Usage:
    python -m pytest tests/test_schema_contracts.py -v
"""

import pytest
from pydantic import ValidationError

from schemas.common import Direction, NodeType
from schemas.perturbation import ReconciledPerturbation, ReconciledPerturbationMetadata
from schemas.network import NetworkFile, NetworkNode, NetworkEdge, NetworkMetadata


# ============================================================================
# Common types
# ============================================================================

class TestDirection:
    def test_valid_directions(self):
        assert Direction("increased") == Direction.INCREASED
        assert Direction("decreased") == Direction.DECREASED
        assert Direction("unchanged") == Direction.UNCHANGED

    def test_short_values_are_canonical(self):
        """Light stores the short value; the long form is accepted on input."""
        assert Direction("up") == Direction.INCREASED
        assert Direction("dn") == Direction.DECREASED
        assert Direction("nc") == Direction.UNCHANGED
        assert Direction.INCREASED.value == "up"
        assert Direction("Increased") == Direction.INCREASED

    def test_invalid_direction(self):
        with pytest.raises(ValueError):
            Direction("sideways")


class TestNodeType:
    def test_all_types(self):
        """Long names resolve to members whose VALUE is the short code."""
        for t in ["GENE", "HORMONE", "METABOLITE", "ENVIRONMENT",
                   "PROTEIN_COMPLEX", "REGULATORY_RNA", "PHENOTYPE", "PROCESS"]:
            assert NodeType(t).name == t
        assert NodeType("GENE").value == "G"
        assert NodeType("PROTEIN_COMPLEX").value == "PC"
        assert NodeType("Phenotype") == NodeType.PHENOTYPE

    def test_invalid_type(self):
        with pytest.raises(ValueError):
            NodeType("UNKNOWN")


# ============================================================================
# Reconciled perturbation — the most critical schema
# ============================================================================

class TestReconciledPerturbation:
    def test_valid_v2_perturbation(self):
        p = ReconciledPerturbation(
            test_id="T001",
            gene="MAX1",
            perturbation_type="knockout",
            expected_direction="increased",
            in_network=True,
            network_gene=["CCD7"],
            gene_modifiers={"CCD7": 0.0},
            exogenous_supply={},
            phenotype_node="Shoot_Branching",
        )
        assert p.network_gene == ["CCD7"]
        assert p.gene_modifiers == {"CCD7": 0.0}
        assert p.exogenous_supply == {}

    def test_network_gene_string_coerced_to_list(self):
        """v1.0 used bare strings — should auto-convert."""
        p = ReconciledPerturbation(
            test_id="T001", gene="PHYB", perturbation_type="knockout",
            expected_direction="increased", in_network=True,
            network_gene="PHYB",  # bare string — should become ["PHYB"]
            gene_modifiers={"PHYB": 0.0}, exogenous_supply={},
            phenotype_node="Hypocotyl_Length",
        )
        assert p.network_gene == ["PHYB"]

    def test_network_gene_none_coerced_to_empty_list(self):
        p = ReconciledPerturbation(
            test_id="T001", gene="X", perturbation_type="knockout",
            expected_direction="unchanged", in_network=False,
            network_gene=None,
            gene_modifiers={}, exogenous_supply={},
            phenotype_node="Test",
        )
        assert p.network_gene == []

    def test_gene_modifiers_scalar_rejected(self):
        """v1.0 used scalar gene_modifier — must be rejected."""
        with pytest.raises(ValidationError, match="gene_modifiers must be a dict"):
            ReconciledPerturbation(
                test_id="T001", gene="PHYB", perturbation_type="knockout",
                expected_direction="increased", in_network=True,
                network_gene=["PHYB"],
                gene_modifiers=0.0,  # WRONG — scalar
                exogenous_supply={},
                phenotype_node="Test",
            )

    def test_gene_modifiers_none_coerced_to_empty_dict(self):
        p = ReconciledPerturbation(
            test_id="T001", gene="X", perturbation_type="control",
            expected_direction="unchanged", in_network=False,
            network_gene=[], gene_modifiers=None,
            exogenous_supply={}, phenotype_node="Test",
        )
        assert p.gene_modifiers == {}

    def test_exogenous_nested_format_rejected(self):
        """v1.0 used nested {node, value} — must be rejected."""
        with pytest.raises(ValidationError, match="flat dict"):
            ReconciledPerturbation(
                test_id="T001", gene="GA", perturbation_type="treatment",
                expected_direction="decreased", in_network=True,
                network_gene=["Gibberellin"],
                gene_modifiers={},
                exogenous_supply={"node": "Gibberellin", "value": 1.0},  # WRONG
                phenotype_node="Test",
            )

    def test_exogenous_none_coerced_to_empty_dict(self):
        p = ReconciledPerturbation(
            test_id="T001", gene="X", perturbation_type="knockout",
            expected_direction="unchanged", in_network=False,
            network_gene=[], gene_modifiers={},
            exogenous_supply=None, phenotype_node="Test",
        )
        assert p.exogenous_supply == {}

    def test_phenotype_node_not_required_per_record(self):
        """Light keeps phenotype_node once, in metadata; records need not carry it."""
        p = ReconciledPerturbation(
            test_id="T001", gene="X", perturbation_type="knockout",
            expected_direction="unchanged", in_network=True,
            network_gene=["X"], gene_modifiers={"X": 0.0},
            exogenous_supply={},
        )
        assert p.test_id == "T001"
        meta = ReconciledPerturbationMetadata(phenotype_node="Shoot_Branching")
        assert meta.phenotype_node == "Shoot_Branching"


# ============================================================================
# Network
# ============================================================================

class TestNetworkFile:
    def test_valid_network(self):
        nf = NetworkFile(
            metadata=NetworkMetadata(
                flash_p_version="1.0", phenotype="test",
                species="Test species", created="2026-01-01",
                total_nodes=2, total_edges=1,
            ),
            nodes=[
                NetworkNode(id="A", type="GENE"),
                NetworkNode(id="B", type="PHENOTYPE"),
            ],
            edges=[
                NetworkEdge(source="A", target="B", sign=1),
            ],
        )
        assert len(nf.nodes) == 2
        assert nf.edges[0].sign == 1

    def test_invalid_sign(self):
        """sign must be 1 or -1."""
        with pytest.raises(ValidationError):
            NetworkEdge(source="A", target="B", sign="positive")
        with pytest.raises(ValidationError):
            NetworkEdge(source="A", target="B", sign=0)
