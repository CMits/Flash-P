"""Baseline smoke tests: every carried-over module imports, fixtures load."""
import importlib
import json

import pytest

MODULES = [
    "light_io", "toon_codec", "schemas", "validation_common", "flashp_validator",
    "ode_validator", "rwr_validator", "equation_executor", "check_network_structure",
    "validate_schema", "validate_pipeline_inputs", "verify_evidence", "rigor_score",
    "record_provenance", "export_supplementary", "export_atlas", "network_to_cytoscape",
    "network_to_studio", "network_to_visual", "flashp_version", "best_model", "snapshot_iteration",
    "provenance.litapi", "provenance.resolve", "provenance.sentence", "provenance.species",
    "provenance.ground", "provenance.match", "provenance.store", "provenance.atlas_out",
]


@pytest.mark.parametrize("mod", MODULES)
def test_module_imports(mod):
    importlib.import_module(mod)


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_fixture_loads_via_light_io(net_copy, name):
    import light_io
    net = net_copy(name)
    cur = light_io.load(str(net / "data" / "curated_edges.json"))
    rec = light_io.load(str(net / "data" / "reconciled_perturbation_dataset.json"))
    assert cur["edges"] and rec["perturbations"]
    ev = json.loads((net / "data" / "evidence.json").read_text())
    assert ev["edges"] and ev["perturbations"]
