# Flash-P repository map

The standalone release runs one scientific workflow with Claude Code or OpenAI Codex. Both use the same scientific instructions, data formats and Python tools. The desktop application is maintained separately.

## What researchers need

Follow [Installation and running Flash-P](../README.md) from `Flash-P_Plant/`.

| Location | Purpose |
| --- | --- |
| `CLAUDE.md` | Scientific operating conventions. |
| `Agent/ORCHESTRATOR.md` | Shared execution order and handoffs between stages. |
| `Agent/*_AGENT.md` | Scientific instructions for each stage and optional network merging. |
| `.claude/agents/` | Short role registrations: names, descriptions, models, tools and references to the canonical scientific instructions. Codex adapts these registrations to its agent format. |
| `.claude/commands/`, `.claude/*settings.json` | Claude commands, mode selection, permissions and hooks. |
| `run_headless.sh`, `run_codex.py` | Subscription-authenticated launchers for Claude and Codex. |
| `run_completion.py` | Both standalone launchers check the model, mode, export manifest, Validator and Refinement verdicts, CSV summary and Studio file before recording the provider. |
| `requirements.txt` | Python runtime dependencies. |
| `Agent/shared/` | Native scientific tools, data contracts and export assets. |

`start_cheap.sh` and the old Trim/Cheap slash commands support existing users. The current public modes are Standard and Economy. `run_merge.sh` starts the optional multi-trait network merge workflow.

## Agent instructions and provider roles

The scientific instructions have one canonical home under `Agent/`. Both provider launchers use the same role registrations in `.claude/agents/flashp-*.md`; each registration directs the agent to read its scientific instruction file for its assigned job. Shared evidence, phenotype and shell rules live in `CLAUDE.md`, and shared scientific conventions in `Agent/shared/PIPELINE_REFERENCE.md` and `LEXICON.md`. Keep provider registrations focused on model, tools, responsibility and references.

| Registered role (`flashp-…`) | Canonical instruction file under `Agent/` |
| --- | --- |
| `literature`, `discovery`, `step1-worker` | `LITERATURE_REVIEW_AGENT.md` (assigned job) |
| `results-reader` | `RESULTS_READER_AGENT.md` |
| `literature-judge` | `LITERATURE_REVIEW_JUDGE_AGENT.md` |
| `evidence-reader` | `EVIDENCE_READER_AGENT.md` |
| `kegg-resolver` | `KEGG_RESOLVER_AGENT.md` |
| `builder` | `BUILDER_AGENT.md` |
| `judge` | `JUDGE_AGENT.md` |
| `perturbation` | `PERTURBATION_AGENT.md` |
| `validator` | `VALIDATOR_AGENT.md` |
| `refinement` | `REFINEMENT_AGENT.md` |
| `export` | `EXPORT_AGENT.md` |
| `name-sync` | `NAME_SYNC_AGENT.md` |
| `merge-repair` | `MERGE_REPAIR_AGENT.md` |

The resolver cache version follows the canonical KEGG scientific instructions, so changes to role metadata do not invalidate cached biological decisions. The original reader protocols were relocated verbatim. The instruction regression tests track the scientific rules in their canonical files and check that Codex copies the referenced protocols into its isolated workspace.

## Scientific Python tools

All file paths below are relative to `Agent/shared/`. Tools are grouped by their main role; the orchestrator and stage instructions define the exact invocation order.

| Stage | Files | Responsibility |
| --- | --- | --- |
| Initialize | `run_folder.py`, `validate_pipeline_inputs.py`, `flashp_version.py` | Create and check the research workspace, record the scientific version. |
| 1. Literature review | `lit_search.py`, `validate_draft_coverage.py`, `merge_step1_parts.py`, `fetch_results.py`, `results_candidates.py` | Search literature, account for mechanisms and experimental coverage, merge discoveries, retrieve results and assemble candidate experiments. |
| 1. Linking and finish | `linking_check.py`, `apply_linking_review.py`, `source_check.py`, `step1_audit.py`, `step1_edit.py`, `step1_snapshot.py` | Find unresolved targets and upstream regulators, apply reviewed edits, audit and preserve the draft. |
| 1.5 Literature Judge | `literature_judge_append.py` | Prepare the fixed review and validate incremental additions. |
| 1.6 Evidence verification | `evidence_prepare.py`, `evidence_compare.py`, `evidence_join.py`, `verify_evidence.py`, `evidence_recheck.py`, `evidence_source_review.py`, `evidence_checkpoint.py` | Locate original claims, evaluate quotations and evidence, join decisions, prepare targeted rereads and verify the completed pass. The checkpoint is also used by the desktop integration. |
| 1.6 KEGG grounding | `kegg_prepare.py`, `kegg_ground.py`, `kegg/` | Match organism-specific biological records and record supported biochemical mechanisms. |
| 2. Builder | `builder_plan.py`, `builder_tests.py`, `check_network_structure.py`, `loop_gain.py` | Prepare construction inputs, reserve held-back experiments, inspect the network and feedback structure. |
| 2.5 Model Judge | `model_judge_audit.py`, `model_apply_audit.py` | Review the biological model and audit decisions on proposed edits. |
| 3. Perturbations | `perturbation_reconciliation.py`, `encoding_checklist.py`, `path_check.py` | Reconcile interventions and baselines and flag encoding or path problems. |
| 4. Validation | `flashp_validator.py`, `ode_validator.py`, `rwr_validator.py`, `validator_checkpoint.py`, `validation_common.py`, `validation_progress.py`, `equation_executor.py`, `gates.py`, `rigor_score.py` | Execute the algebraic, ODE and RWR models, conditions, scoring and reproducible reports. |
| 5. Refinement | `refinement_checkpoint.py`, `snapshot_iteration.py`, `best_model.py` | Preserve iterations, compare validation results and select the retained model. |
| 6. Export | `network_to_visual.py`, `network_to_cytoscape.py`, `export_supplementary.py`, `export_atlas.py`, `visual/` | Produce graph visualizations, supplementary tables and optional Atlas contribution. |
| 7. Studio | `network_to_studio.py` | Build the interactive offline Studio for the saved networks. |
| Optional network merge | `merge_names.py`, `merge_networks.py`, `merge_diagnose.py`, `merge_score.py`, `merge_repair.py`, `repair_guard.py` | Synchronize names, combine models of multiple traits in a species, diagnose and review merged-model fit. |
| Shared data and integrity | `schemas/`, `light_io.py`, `toon_codec.py`, `validate_schema.py`, `hook_validate_on_write.py`, `record_provenance.py`, `provenance/`, `cli_exit.py` | Read and write records, enforce schemas, preserve provenance, validate writes and report command status. |
| Scientific references | `LEXICON.md`, `PIPELINE_REFERENCE.md`, `VERSION` | Explain native conventions, data formats and version information. |

Several tools are invoked by instructions at particular stages or by integrations. Keep those entry points available even if a single model run does not call every tool.

## Developer checks

`tests/` contains automated local checks to run after changing scientific instructions or code. The normal research commands do not run pytest. The optional provider smoke commands use a saved fixture to verify CLI connectivity and consume a small amount of provider usage.

| Location | What it checks |
| --- | --- |
| `tests/test_*.py` | Schemas, discovery and evidence handling, ortholog/alias handling, structural checks, perturbations and baselines, solvers and gates, refinements, merging, exports, launchers and instruction integrity. |
| `tests/fixtures/` | Fixed scientific records, including pea bud outgrowth and sorghum stay-green networks. Iteration snapshots enable reproducible comparisons and selection tests. |
| `tests/instruction_lint/`, `tests/js/` | Instruction regression references and browser-side Studio checks. |
| `tests/conftest.py`, test helpers | Shared setup, isolated temporary copies and utilities. |
| `pytest.ini` | Discovers developer tests in `tests/`. |

To run locally, install pytest in the project's Python environment and execute `python -m pytest` from `Flash-P_Plant/`. Individual checks can be run by supplying their filename. Tests exercise deterministic behavior such as evidence bookkeeping and numerical calculations. Scientific quality across novel traits still requires research evaluation. Keeping these regression fixtures protects changes to the shared workflow across providers.

## Documentation and local outputs

| Location | Role |
| --- | --- |
| `README.md`, `RELEASE_NOTES_v1.1.md`, `LICENSE` | Installation, release changes and reuse terms. |
| `CHANGELOG_trim3.md`, `docs/history/agent-changelog.md` | Scientific development history and earlier releases. |
| `networks/` | Completed model folders and Studio HTML, generated locally. Copy an entire model folder to share it. |
| `runs/` | Per-run transcripts, provider metadata, isolated workspaces and partial artifacts, generated locally. |
| `.venv/`, `__pycache__/`, `.pytest_cache/`, `node_modules/`, `.flashp_cache/` | Local dependencies and regenerable caches excluded from Git. |

The scientific repository keeps source, instructions, documentation and controlled test fixtures under version control. Research outputs and local caches are excluded; preserve any research artifacts you need before removing an old run directory.

## Fixture origin and purpose

David Kainer introduced the pytest harness and both plant-network fixtures in commit `067957e` (2026-09-28), and updated the sorghum fixture format in `12a7e48` the same day. All 79 fixture files in this release have the same contents as upstream commit `20fab3c`.

The two networks are saved, reproducible inputs for software tests. The pea fixture covers bud outgrowth (*Pisum sativum*); the sorghum fixture covers stay-green (*Sorghum bicolor*). Tests load their evidence and perturbations, run the three solvers, check the resulting metrics and generate Studio files in temporary copies. These are regression examples across species and data representations, not biological ground truth or training instructions for research agents. They occupy approximately 3 MiB together and are reused by many checks. A normal research run does not load them. The optional CLI smoke command uses the sorghum fixture to demonstrate that a provider can execute the native model resolver.

At the v1.1 review checkpoint, the upstream test directory had 206 tracked files; the release has 214. The seven added Python test files cover new or revised linking review, Builder handoffs, Literature Judge appends, Model Judge audit/application, perturbation reconciliation and the Codex launcher. The eighth was David's existing schema test, moved from `Agent/shared/` into `tests/`. Existing test files also received targeted updates for scientific and launcher changes. The fixture set has remained fixed.

## Maintenance protocol

Follow this checklist when modifying the standalone scientific repository. Keep the workflow map current as part of each change.

1. **Locate the responsibility.** Identify the affected scientific stage and its real call sites in the orchestrator, agent instructions, both launchers and integrations. Reuse a native implementation where it already performs the task correctly. Keep new general scientific logic shared across providers and agnostic to trait and species.
2. **Keep the runtime focused.** Place stage instructions under `Agent/` and keep role registrations as short references to those documents. Place shared scientific code and essential runtime assets under `Agent/shared/`, and developer checks under `tests/`. Keep contributor references and historical records in documentation. Preserve documented entry points and saved model compatibility; remove a redundant script only after checking its callers and supported integrations.
3. **Maintain valuable tests.** Prefer extending a relevant existing check when a scientific contract changes. Add a focused regression for a new behavior or an otherwise uncovered failure. Remove redundant cases only after verifying equivalent coverage. Keep local automated checks reproducible, with compact synthetic data or established fixtures; retain the upstream plant fixtures for cross-species format and solver checks. Review proposed fixture changes independently of changes to the logic being evaluated.
4. **Keep research data local.** Keep new network outputs, transcripts, credentials, caches, dependency directories and temporary scripts out of Git. Use controlled, minimal, non-sensitive fixtures for repeatable developer tests. Preserve the original research artifacts separately when reviewing or rerunning an experiment.
5. **Verify before committing.** Run relevant targeted tests first. Run `python -m pytest` for changes to the runtime, scientific instructions or test harness, and inspect skipped or failing checks. Use `git diff --check`, `git status --short` and `git ls-files` to check changed paths, whitespace and tracked outputs. Check Markdown links and update the map whenever a file's purpose or location changes. Scientific instruction changes may also require separate controlled live evaluation; local tests alone cannot measure discovery completeness or biological accuracy.
6. **Review the release.** Commit a coherent milestone with a descriptive message. Review the staged files and record the test result. Push to the agreed review branch when authorized. Follow the upstream tagging convention for an explicitly approved release.
