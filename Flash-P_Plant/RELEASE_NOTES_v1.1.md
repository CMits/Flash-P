# Flash-P Trim 3 v1.1 · Release candidate

Proposed release tag: `flashp-trim3-v1.1`, following the project's existing `flashp-trim3-v1.0` convention. The tag is intended for the reviewed, merged scientific release.

## Scientific improvements

- Trait-driven literature coverage with separate genetic, treatment and combination discovery, precise experimental comparators and documented unresolved mechanisms.
- Evidence-grounded linking and upstream searches, independent contextual reading and official full-text retrieval.
- Focal-species species-scope review: prefer native, directly supported loci, document conserved ortholog aliases and preserve distinct functional contexts. Do not infer an ortholog merely from a similar name.
- Modular Builder preparation, species-scope review, pathway plan and one coherent final model construction. Independent Model Judge node and unused-edge audits are reconciled into a single verified pathway verdict; supported suggestions are evaluated once.
- Source-backed perturbation reconciliation, native simulation checkpoint and complete failure review; refinement uses a fixed visible scored cohort with held-out isolation, convergence and evidence-integrity checks.
- Existing numerical methods remain intact: the reported method is the log-linear ODE, compared with algebraic and signed RWR simulations.
- Saved native outputs and offline Flash-P Studio remain compatible with the scientific workflow.

## Provider support

Both CLI launchers and the shared scientific workflow now use `Flash-P_Plant/` as their project folder.

Claude Code uses `/run-flashp` for the tested Standard (Trim) configuration and `/run-flashp-economy` for the Haiku-only Economy configuration. The previous Trim and Cheap commands remain compatibility aliases. Max is no longer a new-run launcher. The new standalone `run_codex.py` uses the same scientific role documents to generate named Codex workers with the tested GPT-6.2 Sol and GPT-6 Luna configuration. It preserves complete CLI output and the isolated run archive. The optional OpenAI Economy configuration uses Luna at medium effort for every worker and the orchestrator; its end-to-end scientific quality has not yet been benchmarked. See [installation and usage](README.md).

The native Python entry points support the existing isolated invocation convention. The headless Claude launcher retains ordinary system session data needed by the official CLI authentication while excluding inherited nested CLI session variables. Both standalone launchers verify subscription sign-in and reject API-key authentication or overrides.

## Scope and validation

The release keeps the requested phenotype and species as the scope of research, evidence, topology and experimental interpretation. Illustrative schema identifiers are placeholders. Biological examples are context-dependent demonstrations, not mechanisms to include automatically in a new network.

A controlled native OpenAI checkpoint used the same Arabidopsis shoot-branching draft (721 curated edges, 679 experiments, 136 held-out IDs) in both combined and modular Builder/Judge workflows. The modular model contained 178 nodes and 263 edges, compared with 178 and 258. ODE changed-test fit was 173/184 (94.0%) compared with 154/167 (92.2%), and all-test agreement was 175/211 (82.9%) compared with 157/194 (80.9%). Both correctly predicted 138 of the 169 matched scored observations; unchanged-test fit remains weak. All three numerical methods converged and the native structural and output checks passed. The full candidate also includes provider launcher and trait-scope instruction improvements after that checkpoint. Independent live runs on additional traits and species are a subsequent scientific release review item.

No single benchmark establishes generalization, and aggregate fit on different encoded test sets should be interpreted with matched comparisons and the underlying evidence. The native regression suite includes sorghum and pea network fixtures, and additional crop-specific cases for rice, tomato and other species. Local release verification passed 2,224 tests with 20 skipped and no failures. Both Standard and Economy Codex configurations passed account/model preflight. Both actual subscription-authenticated CLI installation probes succeeded against the same existing sorghum fixture, reporting `Model: iteration_1`. The standalone offline Studio was also generated with the sorghum and pea model fixtures. A new end-to-end research run on an additional trait remains a separate review checkpoint.
