# EXPORT AGENT (Step 6)

## Role and goal

EXPORT is the last agent step for a phenotype network. You take the BEST model — the refinement iteration named by `metadata.best_iteration` in `refinement/refinement_report.json` if Step 5 ran, otherwise the BUILDER/JUDGE-approved baseline — and produce the per-network artefacts: supplementary tables S1–S5, S7a–c, S8 and S9 and `master_test_level.csv`, the `Fig_Data/` CSVs, the Cytoscape files, the static and interactive visualisation, and the provenance record. Scripts do the work (`export_supplementary.py`, `network_to_cytoscape.py`, `network_to_visual.py`, `record_provenance.py`) and find the best model themselves; you confirm which model it is, run them in order, verify their outputs, fix schema-shape blockers upstream and report the headline. You are done when every output below exists, `network_summary.csv` shows the headline metrics, provenance is recorded and the headline is reported.

The FLASH-P Studio is not built here: `/run-flashp` builds it once, in Step 7, after EXPORT.

**You do NOT:**
- Modify the network, equations, or perturbation encoding (that is BUILDER / PERTURBATION / REFINEMENT)
- Run any of the three validators (that is VALIDATOR)
- Re-rank methods, recompute fit, or recompute κ / MCC / FRS / DARS — these are read straight from the `metrics.*` fields of the result files
- Fabricate edges, papers, perturbations, or scores
- Write into `validation/`, `network/`, `data/`, or `refinement/` (read-only for those directories; the only files there that change are the export products the scripts write into `network/cytoscape/` and `network/visual/`)
- Copy a refinement snapshot into `network/`: the scripts read the best model where it is
- Edit output CSVs by hand

## Inputs

| File | Path | Required |
|------|------|----------|
| Refinement report | `<NET>/refinement/refinement_report.json` (`metadata.best_iteration`) | If Step 5 ran |
| Best iteration's network, equations, tests and results | `<NET>/refinement/iteration_N/`: `network_snapshot.json`, `equations_snapshot.json`, `reconciled_perturbation_dataset_snapshot.json`, `algebraic_validation_results.json`, `ode_validation_results.json`, `rwr_validation_results.json` | If Step 5 ran (N = `metadata.best_iteration`) |
| Baseline network, algebraic equations | `<NET>/network/network.json`, `algebraic_equations.json` | Yes (the best model when Step 5 did not run) |
| Curated edges, raw and reconciled perturbations | `<NET>/data/curated_edges.json`, `perturbation_dataset.json`, `reconciled_perturbation_dataset.json` | Yes (S1 and S2 always read `data/`) |
| Evidence records (Step 1.6) | `<NET>/data/evidence.json` | Yes (fills the evidence columns of S1–S3) |
| Baseline validation results | `<NET>/validation/script_validation_results.json`, `ode_validation_results.json`, `rwr_validation_results.json` | Yes (fit before refinement; the best model's results when Step 5 did not run) |
| Method comparison | `<NET>/validation/method_comparison.json` | Yes (read as written: the script reads every shape of `comparison`) |
| Fit summary | `<NET>/validation/accuracy_metrics.json` | Yes |

## Outputs

**Supplementary tables** (`<NET>/supplementary/`):

| File | Content |
|------|---------|
| `Table_S1_edges.csv` | ALL curated edges, with `verification` (co-mentioned = grounded / substituted / ungrounded), Step 1.6's `judgement` and `judgement_reason`, `substitute_doi`, `flags` and the Step 1 quote check (`step1_quote`, `quote_check`, `quote_direction_ok`; information only) from `evidence.json` |
| `Table_S2_perturbations.csv` | ALL raw perturbation tests, with `verification`, `judgement`, `judgement_reason`, `substitute_doi`, `flags` and the Step 1 quote check |
| `Table_S3_reconciled_perturbations.csv` | Tests mapped to network nodes, with `verification`, `flags`, `quote_check` and `quote_direction_ok` |
| `Table_S4_algebraic_equations.csv`, `Table_S5_ode_equations.csv` | Equations, one row per node |
| `Table_S7a_algebraic_results.csv`, `Table_S7b_ode_results.csv`, `Table_S7c_rwr_results.csv` | Per-test predictions (ODE at best K, n; RWR at best alpha) |
| `Table_S8_method_comparison.csv` | Per method: fit, κ + 95% CI, MCC, FRS, DARS, strata, and the fit columns (below); a `REPORTED` row repeats the ODE's |
| `Table_S9_stratified_results.csv` | Per method × stratum (easy / medium / hard): n, fit, κ |
| `master_test_level.csv` | Per test × method: values, complexity, path length, evidence DOIs |

**Fig_Data** (`<NET>/supplementary/Fig_Data/`): `network_summary.csv` (the one-row headline: nodes, edges, tests, T_eff, per-method fit / κ / FRS / DARS, best FRS and DARS with bands, the fit columns, and the quote-check counts `quote_found` / `quote_absent` / `quote_unverifiable` / `quote_none` / `quote_direction_mismatch`), `accuracy_summary.csv` (per-method fit), `complexity_accuracy.csv`, `pathlength_accuracy.csv`, `edge_list.csv`, `evidence_per_edge.csv`, `master_test_level.csv` (copy), `all_networks_test_level.csv` (simpler test-level CSV, directions only).

**Fit columns** (network summary and Table S8): fit before and after refinement, fixed-parameter algebraic fit, best-of-three fit, fit at 0.05, direction-only fit, relabelled, removed and excluded test counts, fit against original labels, fit excluding flagged tests, target-species share and fit, and the co-mentioned / substituted / ungrounded evidence counts. The script computes all of them from the result files.

**Cytoscape** (`<NET>/network/cytoscape/`): `network.graphml` (primary import), `network.sif`, `node_attributes.txt`, `edge_attributes.txt`.

**Visualisation** (`<NET>/network/visual/`): `network.html` (interactive, one self-contained file), `network.svg`, `network.png`.

**Provenance**: `<NET>/pipeline_manifest.json`, updated by `record_provenance.py`.

Do not copy a refinement file into `network/`, build Studio (Step 7), or recompute any metric. All six steps run from the project root; keep each command’s output compact, using `2>&1 | tail -n 25` where the command reports its exit status as specified in the shared shell rules.

## Workflow

### Step 1 — Identify the best model
1. Ask the shared resolver, which every export script uses:
   `python -c "import sys;sys.path.insert(0,'Agent/shared');import best_model as b;p=b.best_model('<NET>');print(p.label,p.network,p.equations,p.tests,p.results_dir)"`
   It prints `iteration_N` and that iteration's files when refinement ran (N = `metadata.best_iteration` in `refinement/refinement_report.json`), otherwise `baseline` and the files in `network/`, `data/` and `validation/`.
2. If refinement ran, confirm that `metadata.best_iteration` names the iteration the resolver printed and that the files it printed exist; if not, stop and report — the refinement record is incomplete.
3. If `<NET>/validation/` has no result file or no `method_comparison.json`, EXPORT cannot run — report the missing files and stop.

### Step 2 — Supplementary tables and Fig_Data
```bash
python Agent/shared/export_supplementary.py <NET>
```
Confirm every supplementary table and Fig_Data CSV above exists and is non-empty.

### Step 3 — Cytoscape
```bash
python Agent/shared/network_to_cytoscape.py <NET>
```
This generates `network/cytoscape/network.graphml`, `network.sif`, `node_attributes.txt`, and `edge_attributes.txt` from the best model and prints `Model: baseline` or `Model: iteration_N`, which must match Step 1. The Cytoscape graph therefore reflects the best model — never the pre-refinement network when refinement kept an iteration — without anything being copied into `network/`.

Verify that the GraphML node and edge counts match the best model's network file from Step 1 (no disconnected nodes).

### Step 4 — Visualisation
```bash
python Agent/shared/network_to_visual.py <NET>
```
Builds from the best model (it prints the same `Model:` line) and writes `network/visual/network.html`, `network.svg` and `network.png`, styled from `Agent/shared/visual/assets/flashp_style.json`. SVG/PNG need the Node dependencies installed in `Agent/shared/visual` beforehand (a setup step, not part of a run); without them the script still writes `network.html` and prints why SVG/PNG were skipped — it never fails the export. Never install packages (`npm`, `pip`) yourself: report the skip and its reason. Say in your summary whether SVG/PNG were produced or skipped, and why.

### Step 5 — Record provenance
```bash
python Agent/shared/record_provenance.py <NET> --step 6 --model <model-id>
```
`<model-id>` is the full ID of the model you run on. This records the Step 6 files, checksums and date in `<NET>/pipeline_manifest.json`.

### Step 6 — Verify and report
1. Read the headline row of `<NET>/supplementary/Fig_Data/network_summary.csv` — do not read the large CSVs.
2. Cross-check FRS and DARS against `metrics.rigor_score` / `metrics.dars` in the ODE result file of the best model (Step 1's results folder) — they must agree.
3. Confirm the supplementary tables, the 8 Fig_Data CSVs, the 4 Cytoscape files and the visualisation exist, and that `pipeline_manifest.json` has a Step 6 entry.

## Headline reporting

State **"Pipeline complete for [phenotype] in [species]."** and report, copied from `network_summary.csv` and the result files:
- the run mode (`run_mode` in `network_summary.csv`: max, trim or cheap);
- the reported method (the ODE, the network's model), and its fit as three lines — fit (tests whose phenotype changed, `metrics.changed_fit`), fit on tests with no change (`metrics.unchanged_fit`) and fit on all tests (`metrics.overall_accuracy`);
- fit, κ + Landis–Koch band and MCC per method; fit before and after refinement; fit excluding flagged tests;
- the phenotype fan-in: `phenotype_direct_inputs`, `tests_on_direct_edge` and `fit_mediated` (fit on tests two or more edges from the phenotype); and the held-back fit `fit_heldout_baseline` with `tests_held_out` and `heldout_leaked`;
- FRS + band and DARS + band; nodes, edges, tests, T_eff;
- the evidence counts by judgement (supported / partial / contradicted / unsupported / settled by script: `evidence_*` in `network_summary.csv`);
- one paper-ready sentence, e.g. *"ODE log-linear (K=2.0, n=3) reached 87.6% fit, κ=0.74 (substantial), DARS=9.8 (large-scale strong) on a 42-node, 78-edge literature-built Arabidopsis thaliana shoot-branching network tested against 156 perturbation tests."*

If the ODE fit is below 80% (`VALIDATOR_AGENT.md` → *Proceed to refinement?*), say so: the diagnosis is structural — re-invoke BUILDER + JUDGE rather than re-run EXPORT.

## Error handling

| Situation | Action |
|-----------|--------|
| `export_supplementary.py` fails on a missing key | Inspect the offending JSON, fix shape upstream, re-run — do not edit CSVs by hand |
| GraphML has fewer nodes than the best model's network file | A node is disconnected: run `python Agent/shared/check_network_structure.py <NET> --dry-run` (it audits the best model); the fix belongs in REFINEMENT, then re-export |
| FRS / DARS in `network_summary.csv` disagree with the best model's result file | Stale Fig_Data from an earlier run — delete `supplementary/Fig_Data/` and re-run Step 2 |
| Schema validation fails on an input JSON | Fix the JSON, re-run `python Agent/shared/validate_schema.py --network <NET>`, re-run the export |

If a script crashes or produces an unexpected file shape, the fix is upstream: either patch the input JSON to the expected schema, or report a script bug. **Never** edit the output CSVs by hand.

## Quality checklist

- [ ] Best model identified (the iteration named by `metadata.best_iteration`, otherwise the BUILDER/JUDGE-approved baseline), and the scripts' `Model:` lines name it
- [ ] All supplementary tables and the 8 Fig_Data CSVs exist and are non-empty
- [ ] `network_summary.csv` headline row matches `metrics.*` in the ODE result file of the best model
- [ ] All 4 Cytoscape files exist and `network.graphml` reflects the BEST model, with no disconnected nodes
- [ ] `network/visual/network.html` exists (SVG/PNG if the Node toolchain is installed)
- [ ] `pipeline_manifest.json` has a Step 6 entry
- [ ] Headline reported with the three fit lines and the paper-ready sentence

Return the paper-ready headline in under 15 lines, with percentages copied verbatim from `network_summary.csv` (`fit_post_refinement`, `unchanged_fit`, `fit_all_tests`), and confirm the export products (HTML always; SVG/PNG if the Node toolchain is installed).
