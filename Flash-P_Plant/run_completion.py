"""Completion checks shared by the standalone CLI launchers."""
import json
from pathlib import Path


def verified_network(net: Path, mode: str) -> bool:
    if net.is_symlink() or not net.is_dir():
        return False
    try:
        def read(relative):
            return json.loads((net / relative).read_text(encoding="utf-8"))

        manifest = read("pipeline_manifest.json")
        network = read("network/network.json")
        summary = net / "supplementary/Fig_Data/network_summary.csv"
        studio = net.parent / "Flash-P_Studio.html"
        return (
            manifest.get("run_mode") == mode
            and manifest.get("current_step", 0) >= 6
            and bool(network.get("nodes"))
            and isinstance(network.get("edges"), list)
            and read("validation/validator_verification.json").get("validated") is True
            and read("refinement/refinement_verification.json").get("verified") is True
            and bool(summary.read_text(encoding="utf-8").strip())
            and studio.is_file()
            and studio.stat().st_size > 0
            and studio.stat().st_mtime_ns >= summary.stat().st_mtime_ns
        )
    except (OSError, ValueError, TypeError, AttributeError):
        return False


def record_provider(net: Path, meta: dict) -> None:
    info = {key: meta[key] for key in ("provider", "mode", "configuration")}
    info["runId"] = meta["label"]
    path = net / "execution-provider.json"
    with path.open("x", encoding="utf-8") as output:
        json.dump(info, output, indent=2)
        output.write("\n")
