"""Full scripted chain on a fixture: structure -> schema -> 3 validators -> export -> Studio."""
import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

SHARED = Path(__file__).resolve().parent.parent / "Agent" / "shared"


def run(args, cwd, ok_codes=(0,)):
    p = subprocess.run([sys.executable, *args], cwd=str(cwd), capture_output=True, text=True, timeout=1200)
    assert p.returncode in ok_codes, f"{args[0]} exit {p.returncode}\nSTDOUT:\n{p.stdout[-2000:]}\nSTDERR:\n{p.stderr[-2000:]}"
    return p


@pytest.mark.parametrize("name", ["Bud_Outgrowth_In_Pea", "Stay_Green_In_Sorghum"])
def test_full_chain(net_copy, name):
    net = net_copy(name)
    networks = net.parent
    # Structure check may legitimately exit 1 (check 6/7 findings) on legacy fixtures; it must not crash.
    run([str(SHARED / "check_network_structure.py"), str(net), "--dry-run"], networks, ok_codes=(0, 1))
    # Both fixtures pass the schema cleanly; require exit 0 so a future schema regression is caught.
    run([str(SHARED / "validate_schema.py"), "--network", str(net), "--quiet"], networks)
    run([str(SHARED / "flashp_validator.py"), str(net)], networks)
    run([str(SHARED / "ode_validator.py"), str(net)], networks)
    run([str(SHARED / "rwr_validator.py"), str(net)], networks)
    run([str(SHARED / "export_supplementary.py"), str(net)], networks)
    run([str(SHARED / "network_to_studio.py"), str(networks), "--no-open"], networks)

    alg = json.loads((net / "validation" / "script_validation_results.json").read_text())
    for key in ("fit_at_reference_threshold", "direction_only_fit", "skipped_tests", "unknown_modifier_nodes"):
        assert key in alg["metrics"], key
    s1 = list(csv.DictReader(open(net / "supplementary" / "Table_S1_edges.csv")))
    assert s1 and sum(1 for r in s1 if r.get("doi")) / len(s1) > 0.9, "S1 DOIs must be filled"
    assert (networks / "Flash-P_Studio.html").stat().st_size > 10_000
