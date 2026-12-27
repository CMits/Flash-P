"""Standalone provider adapter coverage without a model connection."""
import importlib.util
import json
from pathlib import Path
import re
import tomllib


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("run_codex", ROOT / "run_codex.py")
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_codex_adapters_preserve_native_role_bodies(tmp_path):
    runner.prepare_workspace(ROOT, tmp_path)
    files = list((tmp_path / ".codex/agents").glob("*.toml"))
    assert len(files) == len(runner.MODEL_SETTINGS)
    for file in files:
        definition = tomllib.loads(file.read_text())
        source = (ROOT / ".claude/agents" / (file.stem + ".md")).read_text()
        native = source.split("\n---\n", 1)[1]
        assert definition["developer_instructions"].endswith(native)
        protocol = re.search(r"`(Agent/[^`]+\.md)`", native)
        assert protocol, file.stem
        assert (tmp_path / protocol.group(1)).read_bytes() == (ROOT / protocol.group(1)).read_bytes()
        assert (definition["model"], definition["model_reasoning_effort"]) == runner.MODEL_SETTINGS[file.stem]
    assert 'fork_turns="none"' in (tmp_path / "AGENTS.md").read_text()


def test_command_uses_requested_trait_and_shared_workflow(tmp_path):
    for trait in ("Grain size in Oryza sativa", "Salt exclusion in Triticum aestivum"):
        command = runner.commands("codex", tmp_path / "workflow", tmp_path, trait)
        assert trait in command[-1]
        assert "Agent/ORCHESTRATOR.md" in command[-1]
        assert "Run mode: trim" in command[-1]
        assert "--sandbox" in command and "workspace-write" in command
        assert "--subagents" in command


def test_incomplete_run_cannot_enter_network_library(tmp_path):
    folder = tmp_path / "networks"
    net = folder / "Grain_Size_Osa"
    (net / "network").mkdir(parents=True)
    (net / "network/network.json").write_text('{"nodes":[{"id":"Trait"}],"edges":[]}')
    (folder / "Flash-P_Studio.html").write_text('<html></html>')
    assert runner.completed_networks(tmp_path) == []
    for file, content in {
        "validation/validator_verification.json": '{"validated": true}',
        "refinement/refinement_verification.json": '{"verified": false}',
        "supplementary/Fig_Data/network_summary.csv": 'fit\n80\n',
        "pipeline_manifest.json": '{"run_mode":"trim","current_step":6}',
    }.items():
        path = net / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    assert runner.completed_networks(tmp_path) == []
    (net / "refinement/refinement_verification.json").write_text('{"verified": true}')
    import os
    studio = folder / "Flash-P_Studio.html"
    os.utime(studio, (1, 1))
    assert runner.completed_networks(tmp_path) == []
    studio.touch()
    assert runner.completed_networks(tmp_path) == [net]
    assert runner.completed_networks(tmp_path, "cheap") == []
    (net / "validation/validator_verification.json").write_text("invalid")
    assert runner.completed_networks(tmp_path) == []


def test_copy_network_does_not_replace_an_existing_model(tmp_path):
    root = tmp_path / "native"
    net = tmp_path / "run" / "workflow" / "networks" / "Trait_Species"
    net.mkdir(parents=True)
    (net / "data.json").write_text(json.dumps({"original": True}))
    (root / "networks" / net.name).mkdir(parents=True)
    (root / "networks" / net.name / "data.json").write_text('{"old": true}')
    copies = runner.copy_networks(root, tmp_path / "run", [net])
    assert copies[0].name == "Trait_Species__run"
    assert (copies[0] / "data.json").read_bytes() == (net / "data.json").read_bytes()
    assert json.loads((root / "networks" / net.name / "data.json").read_text()) == {"old": True}


def test_subscription_environment_drops_api_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "fake-api-key")
    monkeypatch.setenv("CODEX_ACCESS_TOKEN", "fake-token")
    env = runner.subscription_environment()
    assert "OPENAI_API_KEY" not in env
    assert "CODEX_ACCESS_TOKEN" not in env


def test_economy_pins_every_worker_and_orchestrator_to_luna(tmp_path):
    runner.prepare_workspace(ROOT, tmp_path, "economy")
    for file in (tmp_path / ".codex/agents").glob("*.toml"):
        config = tomllib.loads(file.read_text())
        assert config["model"] == runner.LUNA
        assert config["model_reasoning_effort"] == "medium"
    cmd = runner.commands("codex", tmp_path, tmp_path, "Salt exclusion in Triticum aestivum", mode="economy")
    assert cmd[cmd.index("-m") + 1] == runner.LUNA
    assert "Run mode: cheap" in cmd[-1]
    assert "Salt exclusion in Triticum aestivum" in cmd[-1]
