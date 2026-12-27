# VALIDATOR AGENT — Step 4

## Purpose

Run the fixed reconciled experiments through the three native engines, preserve every result and compare predictions with archived observations. ODE remains the reported method. No network, experiment encoding, source, held-out assignment or scientific parameter range may be edited in this step. The scripts calculate predictions, select parameters, compute metrics and write summaries; the agent reviews only the failure explanations. Work trait-agnostically.

## Baseline workflow

1. Run `python Agent/shared/validator_checkpoint.py <NET> --run` once from the project root. It performs the native pre-flight and executes the Algebraic validator, the 24-point ODE sensitivity sweep with final chosen parameter evaluation, and the nine-point RWR sensitivity sweep with final evaluation. Each uses the original model and reconciled tests, records complete CSV/steady-state outputs, actual reference and intervention states, selected ODE equation documentation under `validation/ode_equations.json`, a compact progress stream, and the original solver logs. The numeric engines run sequentially with one library thread. The wrapper prints only the last 25 log lines per method, while retaining the full native logs. If a method fails, inspect its saved native log and report the failure; do not modify its scientific model or substitute invented output.
2. Read `validation/validation_quality.json`, the compact `failure_review_queue.json`, and the native `accuracy_metrics.json` and `method_comparison.json`. The reported score is native ODE changed-phenotype fit, with unchanged and all-test fit reported separately. The parameter grid chooses on visible, grounded scored observations only; the fixed held-back IDs are excluded. Keep provisional evidence in its own reported stratum. The quality report tracks target species, other species, covered and excluded experiments, convergence, actual scored IDs, and the baseline held-out check after removing direct same-paper and repeated-encoding overlap. The headline fit and each denominator are copied from native output. Do not infer scientific validity from agreement alone.
3. Review exactly the failure queue. Each test has its actual original quotation, evidence quality, encoded comparator, failed methods and predicted values. Save one concise decision per test in `validation/failure_review_parts/part_01.json`, etc. with `{"decisions":[{"test_id":"T001","category":"edge_case","explanation":"Evidence-based explanation of the mismatch and affected methods.","fixable":false,"fix_strategy":""}]}`. Explain uncertainty and source limitations explicitly. A missing/contradictory/ungrounded observation is a review concern, not a reason to relabel or fit it. Never propose a sign change merely to improve agreement. If a fix is scientifically plausible, document the evidence to investigate or the bounded model question; the next stage decides whether to act.
4. Categories are exactly `framework_limitation` (demonstrated inability of this model representation, such as a missing AND-gate in propagation), `composite_collapse` (member resolution), `epistasis_complexity` (multiple genetic interventions), `combined_perturbation` (treatment/genotype combination), or `edge_case` (other including evidence/context discrepancy). Distinguish demonstrated limitations from unresolved mechanism; categorize each original failure once and name the affected methods.
5. Run `python Agent/shared/validator_checkpoint.py <NET> --verify`. It builds the schema-compliant failure analysis from the reviewed ledger, checks exact scored/excluded IDs, fixed observations/DOIs, complete sensitivity grids, true comparator state dumps, native metric provenance and all eight output schemas. Review convergence and any loop warning; no automatic refinement.

Read compact summaries and specific records rather than full CSV files or state dumps. If preflight reveals a missing file or inconsistent equation target, stop and report the issue. The native runner preflight calls `Agent/shared/validate_pipeline_inputs.py` and verification checks the result schemas in `Agent/shared/schemas/validation.py`.

## Native outputs

`validation/` contains the original three result JSON files, two sensitivity reports, three CSV files, three full-state dumps, three native logs, progress JSONL, `accuracy_metrics.json`, `method_comparison.json`, `failure_analysis.json`, `validation_quality.json`, `failure_review_queue.json` and the complete failure decision parts and verification.

Read only needed fields or the compact queue. Never load full steady-state dumps into model context. Full-state data retain the wild-type state, actual selected comparator state and perturbed state so a mutant reference is never displayed as wild type.

## Refinement iteration compatibility

If invoked for refinement iteration N, run the native commands separately with `--iteration N` after NET and preserve baseline outputs. Do not run the baseline wrapper, alter sensitivity ranges, overwrite the baseline summary, or read baseline held-out scores to tune a new model.

Copy no predictions or metrics manually; the scripts produce them. Do not start refinement. Use the shell rules in `CLAUDE.md` for any one-off scratch analysis. Return a concise summary and do not paste the complete raw files.

## Handoff

Report ODE headline changed fit, unchanged fit, overall fit, kappa/MCC, best parameters for ODE/RWR, all method convergence, native skipped/duplicate/conflicting counts, evidence-quality and held-out strata with denominators, and reviewed failure categories. A held-out baseline score is an independent test-ID check subject to the recorded overlap and evidence limitations. The complete run remains fixed for human review before refinement.
