# Flash-P Trim · Standalone scientific workflow

Flash-P builds evidence-backed mechanistic networks for a plant trait in a specified species, reconciles published perturbations, runs three native validation methods, refines the network and exports an offline interactive Studio. The same scientific workflow and native Python scripts are used by Claude Code and OpenAI Codex. A desktop application is optional.

## Install

From the repository root, enter `Flash-P_Plant`. Use Python 3.11 or later and an active Python environment. Python 3.12 was used for the release checkpoint.

```bash
cd Flash-P_Plant
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

For complete offline Studio graphics and static exports, install Node.js and the pinned visual dependencies once:

```bash
npm ci --prefix Agent/shared/visual
```

The scientific scripts use public literature and biological databases. An internet connection is required for retrieval. Install and authenticate your preferred official CLI with its supported subscription account. The standalone headless launchers check subscription authentication and do not fall back to API-key billing. Subscription usage limits and supported models depend on the provider and plan; long research runs may reach those limits.

## Run with Claude Code

Install [Claude Code](https://code.claude.com/docs/en/setup) and sign in with a supported Claude subscription using `claude auth login`. Confirm the subscription authentication with `claude auth status`. In the same folder, open Claude Code and enter a research question with the plant species:

```text
/run-flashp Grain size in Oryza sativa
```

For a monitored headless run with subscription verification, from the same folder:

```bash
./run_headless.sh "Grain size in Oryza sativa" rice_grain_size --mode standard
```

Standard (`/run-flashp`) uses the tested Trim configuration. Economy (`/run-flashp-economy`) runs all agents on Haiku at medium effort; it uses the same scientific workflow and its results may have lower coverage or fit. The old `/run-flashp-trim` and `/run-flashp-cheap` commands remain compatibility aliases. Historical mode identifiers in saved networks remain `trim` and `cheap`.

```bash
./run_headless.sh "Grain size in Oryza sativa" rice_grain_economy --mode economy
```

## Run with OpenAI Codex

Install the [official Codex CLI](https://developers.openai.com/codex/cli) and use `codex login` to sign in through ChatGPT. On macOS, the launcher can also locate the official Codex CLI bundled with ChatGPT. The `--check` command verifies the installed CLI, subscription sign-in, configured models and generated agent roles without starting research.

```bash
python run_codex.py --check
python run_codex.py "Grain size in Oryza sativa" rice_grain_size
```

Standard uses the tested GPT-6.2 Sol orchestration and scientific synthesis configuration and GPT-6 Luna for selected reading and numerical-review tasks. Economy configures GPT-6 Luna at medium effort for every role, including orchestration; its end-to-end scientific quality is awaiting a separate benchmark. Individual reasoning efforts are recorded in the launcher. Access varies by account and CLI version. Use Economy explicitly with `python run_codex.py "Grain size in Oryza sativa" rice_grain_economy --mode economy`. If preflight cannot confirm the models, it stops with a clear message.

For a brief installation test using the saved sorghum fixture (consumes a small amount of provider usage), optional commands are `./run_headless.sh "Stay green in Sorghum bicolor" claude_smoke --mode standard --smoke` and `python run_codex.py "Stay green in Sorghum bicolor" codex_smoke --smoke`. They do not perform literature research or write a new scientific network.

The launcher prepares an isolated scientific workspace under `runs/<label>/workflow`, deriving the Codex worker instructions from the original role definitions in `.claude/agents`. It calls the same native scientific orchestrator in the selected mode, using the current trait and species for the scope. The full CLI transcript, standard error and run metadata are stored in `runs/<label>/`. Completed, verified scientific models are copied to the standard `networks/` directory for easy sharing; the original isolated research remains available. An interrupted or incomplete run retains its existing artifacts in the archive.

## Inspect and share a network

Completed runs produce a scientific model folder in `networks/` with the original literature evidence, curated edges, reproducible model and equations, encoded perturbations, validation and refinement records, supplementary tables and visual exports. Copy the entire model folder to share its research artifacts.

For full CLI runs, both launchers record the provider, run label, mode and configuration in each completed model’s `execution-provider.json`. Check `runs/<label>/run_meta.json` for completion status and any archive error. Partial research files remain available for inspection.

Open `networks/Flash-P_Studio.html` in a browser. The interactive Studio supports network exploration, evidence and simulations. To rebuild the library after adding another model folder:

```bash
python Agent/shared/network_to_studio.py networks --no-open
```

## Contributor checks

```bash
python -m pip install pytest
python -m pytest
```

The suite uses saved plant-network fixtures and local checks. It consumes no Claude or OpenAI research usage. Installing pytest and running these checks is optional for researchers. See the [repository map and maintenance protocol](docs/WORKFLOW_MAP.md) for the scientific tools, fixture history, developer checks and generated outputs.

This source is provided under the existing [Flash-P licence](LICENSE), CC BY-NC-SA 4.0. See the licence and citation details for reuse.
