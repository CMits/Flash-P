#!/usr/bin/env python3
"""Run the shared Flash-P Trim workflow with the official, signed-in Codex CLI."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from run_completion import record_provider, verified_network

ROOT = Path(__file__).resolve().parent
SOL = "gpt-6.2-sol"
LUNA = "gpt-6-luna"
ORCHESTRATOR = (SOL, "medium")
ECONOMY_MODEL = (LUNA, "medium")
NATIVE_MODES = {"standard": "trim", "economy": "cheap"}
MODEL_SETTINGS = {
    "flashp-literature": (SOL, "high"),
    "flashp-discovery": (SOL, "high"),
    "flashp-step1-worker": (SOL, "medium"),
    "flashp-results-reader": (LUNA, "high"),
    "flashp-literature-judge": (SOL, "medium"),
    "flashp-evidence-reader": (SOL, "medium"),
    "flashp-kegg-resolver": (LUNA, "high"),
    "flashp-builder": (SOL, "high"),
    "flashp-judge": (SOL, "high"),
    "flashp-perturbation": (SOL, "medium"),
    "flashp-validator": (LUNA, "medium"),
    "flashp-refinement": (SOL, "high"),
    "flashp-export": (LUNA, "medium"),
    "flashp-merge-repair": (SOL, "medium"),
    "flashp-name-sync": (SOL, "medium"),
}
WORKER_PREFIX = """You are the named Flash-P scientific worker. Use the shared native instructions below. The provider is Codex; model selection is set by this agent configuration.

Translate Claude tool names into available Codex tools: use shell Python commands for the native scripts, read files with read-only shell commands, and write files with apply_patch or a confined script. Use the native scientific literature search and retrieval tools. Respect the native held-out rule, original source evidence, scoped outputs and scientific responsibilities. Do not modify the agent instructions, tool scripts, or other workers' assigned outputs."""
AGENT_GUIDE = """# Flash-P scientific workflow

The scientific workflow is the shared native Flash-P protocol. Read CLAUDE.md and Agent/ORCHESTRATOR.md. Use custom Codex agents matching the original flashp-* roles; their instructions are generated from the native definitions. Translate the provider-specific model names and Claude-specific tool invocation syntax into the configured Codex roles and available tools. Preserve the scientific rules, order, artifacts and validations. Do not modify the workflow or these instructions.

Use spawn_agent with fork_turns="none", the matching named agent_type and a concise task_name describing the native job. Supply the full task, absolute working directory and run folder, species, phenotype orientation, assigned batch or share, and relevant native protocol. Independent workers must be given independent contexts. Dispatch the named workers, wait for them, and complete the native checks. Do not substitute generic agents or override their configured model. Do not read held-out observations during construction or the blind Judge. The requested trait and species determine all searches, coverage and biological model content."""


def role_settings(mode: str) -> dict[str, tuple[str, str]]:
    return {name: ECONOMY_MODEL for name in MODEL_SETTINGS} if mode == "economy" else MODEL_SETTINGS


def orchestration_settings(mode: str) -> tuple[str, str]:
    return ECONOMY_MODEL if mode == "economy" else ORCHESTRATOR


def prepare_agents(work: Path, mode: str = "standard") -> None:
    """Generate Codex role adapters from the single canonical Claude worker definitions."""
    source = work / ".claude" / "agents"
    destination = work / ".codex" / "agents"
    destination.mkdir(parents=True, exist_ok=True)
    files = sorted(source.glob("flashp-*.md"))
    if {file.stem for file in files} != set(MODEL_SETTINGS):
        raise ValueError("The native agent names differ from the configured Codex roles.")
    for file in files:
        definition = file.read_text(encoding="utf-8")
        match = re.fullmatch(r"---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)", definition)
        if not match:
            raise ValueError(f"Invalid native agent definition: {file.name}")
        frontmatter, instructions = match.groups()
        protocol = re.search(r"`(Agent/[^`]+\.md)`", instructions)
        if not protocol or not (work / protocol.group(1)).is_file():
            raise ValueError(f"Missing scientific protocol for {file.name}.")
        description = re.search(r"^description:\s*(.+)$", frontmatter, re.MULTILINE)
        model, effort = role_settings(mode)[file.stem]
        fields = {
            "name": file.stem,
            "description": description.group(1) if description else file.stem,
            "model": model,
            "model_reasoning_effort": effort,
            "developer_instructions": WORKER_PREFIX + "\n\n" + instructions,
        }
        (destination / f"{file.stem}.toml").write_text(
            "".join(f"{key} = {json.dumps(value, ensure_ascii=False)}\n" for key, value in fields.items()),
            encoding="utf-8",
        )
    (work / "AGENTS.md").write_text(AGENT_GUIDE + "\n", encoding="utf-8")


def codex_binary() -> str:
    path = shutil.which("codex")
    if path:
        return path
    bundled = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    raise RuntimeError("Install the official OpenAI Codex CLI and run 'codex login'.")


def subscription_environment() -> dict[str, str]:
    # Match the desktop's clean CLI environment, preserving the user's normal login context.
    keys = ("HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "__CF_USER_TEXT_ENCODING",
            "PATH", "LANG", "TERM", "CODEX_HOME", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE")
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", os.defpath)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def checked_output(command: list[str], *, combine: bool = True) -> str:
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, env=subscription_environment())
    if result.returncode:
        raise RuntimeError(f"CLI preflight failed: {' '.join(command[1:])}")
    return result.stdout + result.stderr if combine else result.stdout


def preflight(root: Path, mode: str = "standard") -> str:
    if importlib.util.find_spec("pydantic") is None:
        raise RuntimeError("Install the standalone Python requirements in your active environment.")
    binary = codex_binary()
    status = checked_output([binary, "login", "status"])
    if "logged in using chatgpt" not in status.lower():
        raise RuntimeError("Sign in to Codex with your ChatGPT account using 'codex login'.")
    help_text = checked_output([binary, "exec", "--help"])
    if "--subagents" not in help_text:
        raise RuntimeError("Update Codex to a version that supports the custom scientific subagents.")
    raw = checked_output([binary, "debug", "models"], combine=False)
    try:
        parsed = json.loads(raw)
        records = parsed if isinstance(parsed, list) else parsed["models"]
        available = {item.get("slug", item.get("id")) for item in records}
    except (ValueError, TypeError, KeyError) as error:
        raise RuntimeError("Could not read the current Codex model list.") from error
    required = {model for model, _ in role_settings(mode).values()} | {orchestration_settings(mode)[0]}
    missing = required - available
    if missing:
        raise RuntimeError("Your Codex account does not expose the tested models: " + ", ".join(sorted(missing)))
    with tempfile.TemporaryDirectory() as temporary:
        test_work = Path(temporary)
        prepare_workspace(root, test_work, mode)
    return binary


def prepare_workspace(root: Path, work: Path, mode: str = "standard") -> None:
    excluded = shutil.ignore_patterns("__pycache__", "*.pyc", "node_modules", "settings.local.json", ".DS_Store")
    shutil.copytree(root / "Agent", work / "Agent", ignore=excluded)
    shutil.copytree(root / ".claude", work / ".claude", ignore=excluded)
    shutil.copy2(root / "CLAUDE.md", work / "CLAUDE.md")
    # Use the installation's pinned visual dependencies without copying hundreds of MB per run.
    modules = root / "Agent" / "shared" / "visual" / "node_modules"
    if modules.is_dir():
        (work / "Agent" / "shared" / "visual" / "node_modules").symlink_to(modules, target_is_directory=True)
    (work / "networks").mkdir()
    prepare_agents(work, mode)


def commands(binary: str, work: Path, run: Path, trait: str, *, smoke: bool = False, mode: str = "standard") -> list[str]:
    prompt = (
        f"Target phenotype and species: {trait}\nRun mode: {NATIVE_MODES[mode]}.\n"
        "Read CLAUDE.md and Agent/ORCHESTRATOR.md and execute the complete shared Step 0–7 workflow. "
        "Use the generated custom Codex agents and configured OpenAI models. Ignore Claude-specific model override syntax; the generated roles set the model and effort for this mode. "
        "Keep all scientific inputs, outputs and checks native. Finish the run and report the exact network and Studio paths."
    )
    if smoke:
        prompt = (
            "Perform a read-only installation smoke probe. Spawn the configured flashp-validator role with "
            "fork_turns=\"none\", task_name=\"installation_probe\", and tell it to execute exactly "
            "python3 -I Agent/shared/best_model.py tests/fixtures/Stay_Green_In_Sorghum in the current workspace. "
            "Wait for that tool's output and report the first line. Do not start the scientific workflow, "
            "perform research, or change files."
        )
    model, effort = orchestration_settings(mode)
    return [binary, "exec", "--json", "--subagents", "--skip-git-repo-check", "--sandbox", "workspace-write", "--trust",
            "-C", str(work), "--add-dir", str(run), "-m", model,
            "-c", f'model_reasoning_effort="{effort}"', "-c", 'model_provider="openai"',
            "-c", 'approval_policy="never"', "-c", "sandbox_workspace_write.network_access=true",
            "-c", "agents.max_concurrent_threads_per_session=16", "-c", "features.apps=false",
            "-c", "features.plugins=false", "-c", "features.memories=false",
            "-c", 'shell_environment_policy.set.PYTHONDONTWRITEBYTECODE="1"', prompt]


def completed_networks(work: Path, mode: str = "trim") -> list[Path]:
    return [net for net in (work / "networks").iterdir() if verified_network(net, mode)]


def copy_networks(root: Path, run: Path, networks: list[Path]) -> list[Path]:
    """Keep the isolated original and publish a local copy into the usual networks folder."""
    dest = root / "networks"
    dest.mkdir(exist_ok=True)
    copied = []
    for net in networks:
        target = dest / net.name
        if target.exists():
            target = dest / f"{net.name}__{run.name}"
        if target.exists():
            raise FileExistsError(f"Network destination already exists: {target}")
        with tempfile.TemporaryDirectory(dir=dest, prefix=".flashp-copy-") as temporary:
            staged = Path(temporary) / "model"
            shutil.copytree(net, staged)
            staged.rename(target)
        copied.append(target)
    return copied


def source_revision(root: Path) -> dict[str, str]:
    revision = {"version": (root / "Agent/shared/VERSION").read_text(encoding="utf-8").strip()}
    try:
        for key, args in (("git_commit", ["rev-parse", "HEAD"]), ("git_describe", ["describe", "--tags", "--always", "--dirty"])):
            result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=3)
            if result.returncode == 0:
                revision[key] = result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return revision


def run(root: Path, binary: str, trait: str, label: str, *, smoke: bool = False, mode: str = "standard") -> int:
    output = root / "runs" / label
    output.mkdir(parents=True, exist_ok=False)
    work = output / "workflow"
    prepare_workspace(root, work, mode)
    if smoke:
        fixture = Path("tests/fixtures/Stay_Green_In_Sorghum")
        shutil.copytree(root / fixture, work / fixture)
    meta = {"provider": "openai", "mode": NATIVE_MODES[mode], "configuration": mode, "trait": trait, "label": label,
            "started_at": datetime.now(timezone.utc).isoformat(), "model": orchestration_settings(mode)[0],
            "source_revision": source_revision(root), "smoke": smoke}
    meta_file = output / "run_meta.json"
    meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    env = subscription_environment()
    print(f"Research archive: {output}", flush=True)
    with (output / "run_transcript.jsonl").open("w", encoding="utf-8") as transcript, (output / "run_stderr.log").open("w", encoding="utf-8") as stderr:
        process = subprocess.Popen(commands(binary, work, output, trait, smoke=smoke, mode=mode), cwd=work, env=env,
                                   stdout=subprocess.PIPE, stderr=stderr, text=True, encoding="utf-8")
        try:
            for line in process.stdout:
                transcript.write(line)
                transcript.flush()
                print(line, end="", flush=True)
            status = process.wait()
        except KeyboardInterrupt:
            process.terminate()
            process.wait()
            status = 130
    meta.update(exit_code=status, finished_at=datetime.now(timezone.utc).isoformat())
    if status == 0 and not smoke:
        try:
            networks = completed_networks(work, meta["mode"])
            if not networks:
                raise RuntimeError("Codex returned successfully but the full scientific output is incomplete.")
            for net in networks:
                record_provider(net, meta)
            copied = copy_networks(root, output, networks)
            meta["networks_created"] = [str(net) for net in copied]
            subprocess.run([sys.executable, str(root / "Agent/shared/network_to_studio.py"), str(root / "networks"), "--no-open"], cwd=root, check=True)
            print("Saved networks: " + ", ".join(str(net) for net in copied))
            print(f"Studio: {root / 'networks/Flash-P_Studio.html'}")
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            status = 1
            meta["archive_error"] = str(error)
            print(f"Scientific archive preserved at {output}: {error}", file=sys.stderr)
    meta["exit_code"] = status
    meta_file.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return status


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trait", nargs="?", help="Research trait in a named plant species")
    parser.add_argument("label", nargs="?", help="Unique local research run label")
    parser.add_argument("--mode", choices=tuple(NATIVE_MODES), default="standard", help="Standard (default) or Economy (all agents use Luna; quality not yet benchmarked)")
    parser.add_argument("--check", action="store_true", help="Check login, models and agent configuration without starting research")
    parser.add_argument("--smoke", action="store_true", help="Run a minimal CLI and custom-agent installation probe on a saved fixture")
    args = parser.parse_args()
    if not args.check and (not args.trait or not args.label or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", args.label)):
        parser.error("supply a trait including the species and a unique label containing letters, numbers, dots, underscores or hyphens")
    try:
        binary = preflight(ROOT, args.mode)
        print(f"Codex CLI: signed in with ChatGPT; configured {args.mode} models are available.", flush=True)
        if args.check:
            return 0
        return run(ROOT, binary, args.trait, args.label, smoke=args.smoke, mode=args.mode)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"Flash-P: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
