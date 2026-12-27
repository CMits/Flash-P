# Refinement Agent — Step 5

## Scientific objective

Use the fixed Validator review to investigate disagreements and test evidence-supported model repairs in separate snapshots. Prioritize mechanistic coherence, exact experimental comparator, evidence quality, and preservation of successful predictions. ODE is the reported method. Use Sonnet. Work for any requested trait and species.

## Ordered workflow

1. Run `python Agent/shared/refinement_checkpoint.py <NET> --prepare`. This creates iteration zero and the fixed visible failure queue in `refinement/visible_failure_queue.json`. Read only this queue to diagnose failures, along with relevant archived paper excerpts and model/equation/encoding files. Held-out failures are reserved automatically; their outcomes may not motivate changes or select the best iteration. Treat ungrounded visible observations as evidence limitations. The queue includes the previous Validator decision for each visible case.
2. Diagnose every visible case once; save small batches in `refinement/diagnosis_parts/part_01.json`, etc. Format `{"decisions":[{"test_id":"<ID>","outcome":"propose|retain|defer|evidence_limited","reason":"Specific mechanism and source/encoding reasoning","cluster":"shared mechanism or context"}]}`. Group correlated failures and distinguish a demonstrable repair from a representation limitation. Check the exact allele, species, intervention, comparator, composite membership, directional mechanism, and original quote. Review grounded changed and unchanged disagreements and all affected methods. Do not use ungrounded observations as reasons to fit the model. Keep unresolved findings.
3. Before deciding that no mechanism repair is justified, investigate every plausible actionable cluster. Save `refinement/cluster_reviews.json` as `{"clusters":[{"ids":["<visible IDs>"],"classification":"mechanism_gap|context_or_encoding|framework_limitation|method_artifact|evidence_limited","search_queries":["<exact query run with lit_search.py>"],"source_checks":[{"doi":"<DOI>","quote":"<verbatim relevant result>"}],"source_resolution":"Specific archived evidence that settles the issue, if no new search is needed","conclusion":"Supported mechanism, explicit missing evidence or representation limitation"}]}`. Every visible ID appears once. Search for the exact missing interaction, intermediate regulator or comparator context when the archived paper does not resolve it. Inspect relevant saved Results passages and original experiments before declaring a gap unfixable. Use a targeted native literature query for each distinct actionable mechanism where the archive is inconclusive, and follow promising direct sources. A route apparently insulated by a downstream null may have a documented parallel mechanism: investigate the alternative route before assigning a framework limitation. A contradicted or context-mismatched existing edge may be removed on source-backed evidence of its incorrect applicability. Read the edge’s original cited context in full first. A supported increase under overexpression and a null loss-of-function phenotype can coexist through compensation or context; retain the evidenced edge unless the source actually shows it is misrepresented. Grouped perturbation evidence cannot establish an individual member edge. Resolve the group or leave the individual mechanism unresolved. A phenotype observation alone cannot establish a molecular edge. For a composite or multi-gene contrast, check each member and its actual comparator; do not substitute a single representative genotype. Use `--tag refinement` for native literature searches. Do not force a trial when evidence does not support a repair.
4. Review source-supported encoding corrections before structural repairs. Choose a coherent package of up to five evidence-backed repairs, including encoding corrections where justified. A single well-supported repair is acceptable. Before editing, run `python Agent/shared/refinement_checkpoint.py <NET> --start`; it copies the retained snapshot. Never overwrite a previous iteration; if a new trial is warranted, first re-diagnose the retained model. Save `iteration_N/plan.json` with `{"affected_ids":["<eligible visible test ID>"],"summary":"Mechanism and expected changes","predicted_impact":"Expected directions and other potentially affected pathways","fixes":[{"description":"Proposed repair","source":"node","target":"node","doi":"source DOI"}]}`. The affected IDs identify actual grounded visible disagreements or affected eligible observations. Obtain direct mechanistic evidence for the exact regulatory endpoints and context before adding/removing/reversing an edge. A source quotation supporting phenotype alone cannot determine the sign of an edge.
5. Apply only the planned edits to `network_snapshot.json`, `equations_snapshot.json` and `reconciled_perturbation_dataset_snapshot.json`. Save each actual edit incrementally in `fixes_applied.json` with the existing native schema (see Native file shapes). Include a biological justification, exact DOI and verbatim supporting sentence for structural edits, explicit test ID and evidence for each encoding edit, and original direction in `ed0` for any justified label correction. Regenerate affected equation regulator lists, formula and graph counts. For every removal, also record `original_edge_doi`, `original_edge_quote`, and `context_justification` in the fix ledger. Before removing a node, check every encoded intervention and comparator for that node; preserve the node and its supported relation if removing it would leave an experiment unrepresentable. New edges need supported endpoint-specific evidence or a verified database reaction; an unsupported or ambiguous new edge must remain outside the candidate graph. Use the established encoding checklist and native evidence-check protocol below for new edges; retain previous claims and decisions. Do not make representation changes, arbitrary parameter changes, speculative sign reversals, or remove difficult tests to improve fit. Preserve raw tests, held-out assignments, baseline network/validation, and all original evidence artifacts. If a fix requires a scientifically unsupported cross-species projection or framework extension, defer it. Respect positive feedback constraints.
6. Run `python Agent/shared/refinement_checkpoint.py <NET> --evaluate N`. It evaluates all three native methods, sweeps ODE/RWR with eligible visible observations, checks native structure and compares the exact fixed visible scored cohort against the retained model using original directions. Candidate exclusions, relabels and missing predictions cannot inflate this comparison. It keeps the candidate only if fixed visible ODE changed fit improves by ≥0.5 percentage points and unchanged/all-observation correctness do not deteriorate, with structure check passing, all encoded targets present, new edge evidence supported, removal source review present and simulations converged. It writes the result, newly broken and recovered test IDs, native metrics, and the best-model pointer. Do not override the decision. Inspect the recorded visible comparison and re-diagnose from the retained model before a second trial. Stop after at most two trials or when no additional defensible repair remains.
7. Run `python Agent/shared/refinement_checkpoint.py <NET> --verify`. The native verifier checks all diagnoses, fixed inputs, retained model and report. Report the best iteration, rationale for retained/reverted repairs, changed/unchanged/all fit, evidence limitations and remaining mechanism gaps. The original held-out results remain available for reporting; their predictions cannot guide repair selection. Do not run Export.

For one-off scientific scripts use `<NET>/scratch/` and execute with `python3 -I <NET>/scratch/<name>.py`. Keep the native 9 checks as the final structure gate. Review `reference_line` against the actual archived comparator and carry corrections consistently to exact duplicates.

Do not advance to Export. Use the native encoding checklist for encoding changes. Return a concise summary of trials, best iteration, ODE changed/unchanged/all fit, evidence-backed repairs and unresolved limitations; do not paste the complete raw files.

## Evidence protocol for new edges

**Added edges go through the native evidence check.** Never add an edge that closes a positive feedback loop (an even number of inhibitions around it; positive feedback): the reported model cannot solve it. Append every edge you add to `data/curated_edges.json` with its DOI and the search-result sentence that shows it (`qt`, copied exactly; shape: `CLAUDE.md` → *Output shapes*).
   Then, after appending every edge of the iteration, run `python Agent/shared/evidence_prepare.py <NET> --only-new 2>&1 | tail -n 3`.
   For each batch file it lists, fill the records yourself as `Agent/EVIDENCE_READER_AGENT.md` describes in *Every record*, *Test records* and *Edge records* (write the batch's `.out.json` with the Write tool; ignore that file's instruction about your reply).
   Then run `python Agent/shared/evidence_compare.py <NET> 2>&1 | tail -n 15`, which updates `data/evidence.json`. On exit 3, fill each retry file it lists the same way and run it again; on a second exit 3, run `python Agent/shared/evidence_compare.py <NET> --finalise 2>&1 | tail -n 15`.
   After the compare, run `python Agent/shared/kegg_prepare.py <NET> 2>&1 | tail -n 3`; for each batch file it lists, fill the records yourself as `Agent/KEGG_RESOLVER_AGENT.md` describes (write the batch's `.out.json` with the Write tool; ignore that file's instruction about your reply).
   Then run `python Agent/shared/kegg_ground.py <NET> --finalise 2>&1 | tail -n 8`: it re-checks every still-ungrounded gene/metabolite → metabolite/hormone edge (not only the new ones; unchanged for edges Step 1.6 already checked) and grounds those that follow the species' KEGG reactions (`database`).
   If it says `re-run evidence_prepare` (an edge was added after prepare), run prepare and fill the records again. Apart from native search archives, these are the only writes to `data/` after Step 4. Judgements and exit codes: `CLAUDE.md` → *Evidence standard*. Never hand-edit `evidence.json` or the `v` flag.

## Diagnostic reference

- Read the actual reference and intervention values, directions and computed path in the visible queue. Inspect the current exact node and regulator equations. A path is a diagnostic aid; a shortest route alone does not establish the mechanism. Compare all parallel signed routes and genotype-dependent regulation.
- The log-linear ODE represents perturbation effects through signed routes. Check whether a bypass, alternative regulator, composite identity or documented comparator explains the error. Preserve genuine masking, conditional regulation and tissue limitations if the current representation cannot encode them.
- Verify each prospective edit against its direct indication of direction, quantity, species and experimental context. A redundant shortcut requires the same-sign evidenced route and review of every affected node. A sign reversal requires a direct opposite-sign source.
- Predict affected outcomes at the retained parameters before applying an edit. Do not adjust the equations or constants manually. The native sensitivity sweep selects K, n and alpha for the candidate.
- Re-run the native encoding checklist after changing encodings. Preserve original observed direction and references. Only relabel a test with its own DOI and verbatim sentence establishing the correct comparator and result; record any exclusion and its scientific reason.

## Native file shapes

| File | Location | Written by | Schema class |
|------|----------|-----------|-------------|
| `refinement_report.json` | `refinement/` | you | `RefinementReportFile` |
| `network_snapshot.json`, `equations_snapshot.json`, `reconciled_perturbation_dataset_snapshot.json` | `refinement/iteration_N/` | `snapshot_iteration.py` (copies), then your edits | `NetworkFile`, `AlgebraicEquationsFile`, `ReconciledPerturbationFile` |
| `baseline_checksums.json` | `refinement/iteration_0/` | `snapshot_iteration.py` (`init`); never edited | — |
| `fixes_applied.json` | `refinement/iteration_N/` (N ≥ 1) | you | `IterationFixesFile` |
| `algebraic_validation_results.json`, `ode_validation_results.json`, `rwr_validation_results.json` | `refinement/iteration_N/` | the validators (`--iteration N`); copied from `validation/` into `iteration_0/` | `ValidationResultsFile` |
| `ode_sensitivity_results.json`, `rwr_sensitivity_results.json` | `refinement/iteration_N/` (N ≥ 1) | the validators (`--sensitivity`) | `ODESensitivityFile`, `RWRSensitivityFile` |
| `validation_results.csv`, `ode_validation_results.csv`, `rwr_validation_results.csv`, `steady_state_dump.json`, `ode_steady_state_dump.json`, `rwr_steady_state_dump.json` | `refinement/iteration_N/` (N ≥ 1) | the validators (`--csv`, `--full-state`) | — |

Schemas: `Agent/shared/schemas/refinement.py`. Shapes:

- `refinement_report.json`: `metadata` (standard block + `iterations_run`, `best_iteration`); `iteration_history` — one record per iteration including iteration 0 (the baseline): `iteration`, `description`, `algebraic_accuracy`, `ode_accuracy`, `rwr_accuracy`, `failures`, `fixes_applied`, `edges_added`, `edges_removed`; `fixes_applied` — every fix; `best_model` — `location` (e.g. `refinement/iteration_1/`, the same iteration as `metadata.best_iteration`), the three fit fields, `total_nodes`, `total_edges`.
- `iteration_N/fixes_applied.json`: `iteration`, `date`, `fixes`, `results` (the three fit values, `kept`, `reason`).
- A fix: `iteration`, `action` (`edge_addition`, `edge_removal`, `sign_change`, `perturbation_encoding`, `test_relabel`, `test_exclusion`), `description`, `reason`, `biological_justification`, `source`, `target`, `sign`, `modifier_type`, `value`, `doi`, `quote`, `test_id`.

The `*_accuracy` fields hold fit values copied from `metrics.changed_fit` (percent). Example fixes — an edge addition, a label change and an exclusion:

```json
{ "iteration": 1, "action": "edge_addition",
  "description": "Added ABI3 activation of ABI5",
  "reason": "T118 (abi3 KO), T044 predicted no change: ABI3 had no route to Seed_Size",
  "biological_justification": "ABI3 is a canonical activator of ABI5 (Lopez-Molina 2002)",
  "source": "ABI3", "target": "ABI5", "sign": 1,
  "modifier_type": null, "value": null, "doi": "10.1101/gad.1018902" }

{ "iteration": 1, "action": "test_relabel", "test_id": "T052",
  "description": "T052 expected direction unchanged -> decreased",
  "reason": "Step 1 recorded no change; the cited paper reports smaller seeds in the mutant",
  "doi": "<DOI of the cited paper>", "quote": "<the sentence stating the result, copied verbatim>" }

{ "iteration": 1, "action": "test_exclusion", "test_id": "T071",
  "description": "Excluded T071",
  "reason": "The cited paper reports the triple mutant only; no sentence gives the single-mutant result" }
```


## Common perturbation encoding checks

Check these BEFORE proposing structural changes:

- **Rescue tests** (mutant + treatment): the direction is relative to the mutant alone — `PIPELINE_REFERENCE.md` → *Rescue direction*. A receptor or signalling null plus ligand is blocked by the gate unless a route bypasses the receptor (a direct ligand edge: `PIPELINE_REFERENCE.md` → *Ligand gating* rule 3); a co-receptor, knockdown or dominant-allele mutant plus ligand still predicted as rescued is a framework limitation (Trap 3), not an encoding bug.
- **Chemical inhibitors and agonists**: `PIPELINE_REFERENCE.md` → *Inhibitors and agonists* (an inhibitor such as NPA is a knockdown of its target protein).
- **Single member of a redundant family**: see `PIPELINE_REFERENCE.md` → *Paralog and redundancy modifiers*; the members of a composite node are its `mb` (`PIPELINE_REFERENCE.md` → *Composite nodes*).
- **Shared conditions**: a combined test whose condition was dropped (`condition_unencoded`) or scored against the mutant alone (`baseline_suspect`) is an encoding bug: restore the condition in `exo` with `cb: condition` (`PIPELINE_REFERENCE.md` → *Comparison baselines*). If the condition has no node, exclude the test with that reason.
- **Deficiencies**: a deficiency encoded as `exo` (e.g. low nitrogen as `exo: {"Nitrogen": 0.5}`) is scored as extra supply. Move it to `m` on the same node (`PIPELINE_REFERENCE.md` → *Inhibitors and agonists*); with a mutant, `cb: condition`.
- **Flagged tests**: the flags in `fl` and what each means: `PIPELINE_REFERENCE.md` → *Encoding flags*. After any encoding change, re-run `encoding_checklist.py` with `--iteration N` (ordered workflow).
- **Dead-end nodes** (Trap 4): a gene with no path to the phenotype always predicts "unchanged". Add connecting edges (with evidence), or exclude the test (`test_exclusion`, rule 11).
