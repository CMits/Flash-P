# FLASH-P Pipeline Orchestrator (Light)

**Author**: Christos Mitsanis, David Kainer | **Institution**: The University of Queensland

This file is loaded on every turn and into every subagent except the Step 1 discovery workers,
Step 1 workers, Results readers, the Step 1.6 evidence readers and KEGG resolvers, VALIDATOR and EXPORT (`omitClaudeMd` in their
`.claude/agents/` files, which direct them to their scientific protocol and the relevant shared rules). Reference detail (equations, traps,
modifiers, fit metrics, run folder layout) is in `Agent/shared/PIPELINE_REFERENCE.md`; short keys
and enum codes are in `Agent/shared/LEXICON.md`; each step's rules are in its `Agent/*_AGENT.md`.
Read those only when a step needs them.

## Role and goal
Orchestrate the FLASH-P Light agents that build, review, validate and refine a plant signalling
network for one phenotype from the literature. The run is complete when every output file passes
its schema check and the fit of the reported method (the ODE, *Reported method*) is reported.

Every run is trait- and species-specific. Derive candidate pathways, names, molecular components,
search terms, environmental inputs, experiments and model structure from the current question and
its curated evidence. Worked examples demonstrate representation or evidence rules only; never
seed the current draft or declare a mechanism present because an example or previous run contains it.

## Output shapes
```
curated_edges.json          {metadata(+phenotype_node,phenotype_up), nodes:{NAME:TYPE}, fn:{NAME:full name}, edges:[{eid,s,t,x,d,qt}]}
perturbation_dataset.json   {metadata(+phenotype_node,phenotype_up), perturbations:[{id,g,pt,ed,sp,d,qt,inv}]}
network.json                {metadata, nodes:[{id,ty,fn,src,mb,al,wt}], edges:[{s,t,x,eid,d}]}
reconciled_perturbation_dataset.json
    {metadata(+phenotype_node,total_tested,total_found), perturbations:[{id,g,pt,ed,ng,m,exo,cb,rt,d,sp,inv,fl}]}
```
Keys and enum codes: `Agent/shared/LEXICON.md`. Files are written as short-key JSON; schemas accept the long form on input. Optional keys (`qt`, `inv`, `mb`, `al`, `wt`, `fl`, `bm`, `be`, `ed0`, `gap`, `v`, `fn`) are omitted when empty.
- `curated_edges.json` stores each node's type once, in `nodes`.
- `reconciled_perturbation_dataset.json` holds only the in-network (testable) tests; the full set stays in `perturbation_dataset.json`.

## Evidence standard
- Every edge and test carries one DOI (`d`) taken from a search result, never from memory, and — from Steps 1 and 1.5 — the search-result sentence that confirmed it (`qt`), copied exactly.
- In Step 1.6 each claim is read once against its cited paper, by scripts and Haiku `flashp-evidence-reader`s (how: `Agent/ORCHESTRATOR.md` → Step 1.6), and `evidence_compare.py` writes `data/evidence.json`. Judgements (`LEXICON.md` → *Evidence judgements and statuses (`data/evidence.json`)*): **supported**, **partial** (right direction, but a related trait, a result cited from other work, an unsigned interaction or a correlation) — both grounded; **contradicted**, **unsupported**, and the script-settled **quote_absent**, **quote_unverifiable**, **no_quote**, **paper_not_found**, **not_read** — ungrounded. `verification` in each row is `co-mentioned` for grounded claims and `ungrounded` otherwise (older files may hold `substituted`; the KEGG step below writes `database`).
- A biosynthetic or catabolic edge (gene or metabolite → metabolite or hormone, or into a compound-content trait) the reader could not ground may be grounded by the trait species' KEGG reactions (`kegg_ground.py`, the last command of Step 1.6; a Haiku resolver picks each node's KEGG entry): its `verification` becomes `database`, which counts as grounded; the reader's `judgement` is kept.
- `--apply` sets `"v": "q"` on ungrounded claims in the Step 1 files, clears it from claims now grounded, and normalises DOI form; it never replaces a cited DOI. No `v` means Step 1.6 found the claim grounded.
- Exit codes of `evidence_compare.py`: 0 no claim ungrounded; 1 some claims ungrounded — information, report the counts; 2 hard failure (a claim changed since the batches were prepared, unreadable batches, more than a tenth of the reader items still unread after `--finalise`, the raw-dataset checksum changed since the last full check, or writing the flags back failed) — stop and report; 3 reader records missing — retry (`Agent/ORCHESTRATOR.md` → Step 1.6).
- Never hand-edit `evidence.json` or the `v` flag. Ungrounded claims stay in `curated_edges.json`; the BUILDER decides per edge.
- When REFINEMENT adds an edge, it runs the evidence check on it itself (`Agent/REFINEMENT_AGENT.md` rule 8).

## Held-out rule
Steps 1.5, 2 and 2.5 never read `validation/` or `refinement/`. BUILDER (2) sees the tests only through `python Agent/shared/builder_tests.py <NET>`, which holds back a fifth (`data/holdout.json`) and, once the equations exist, predicts the shown tests only; JUDGE (2.5) sees no tests and never runs it. Neither reads `perturbation_dataset.json`, `reconciled_perturbation_dataset.json`, `data/holdout.json` or `data/evidence.json` (its test rows carry every observed direction; an edge's status comes from its `v` flag and structure check 6, which lists no held-back test). The baseline fit on the held-back fifth (`fit_heldout_baseline` in `network_summary.csv`) is the honest check of the build; it leaves out held-back tests whose gene's direct phenotype edge cites the test's own paper (`heldout_leaked`). The LITERATURE REVIEW JUDGE (1.5) reads `perturbation_dataset.json` only to audit which tests exist. REFINEMENT (5) is the first step that sees validation results.

## Reported method
The ODE validator is the network's model: BUILDER (2) fits to it through `builder_tests.py`, REFINEMENT (5) keeps an iteration on its fit, and EXPORT (6) and the Studio report it (`best_model.REPORTED_METHOD`). The algebraic and RWR validators still run every time and are reported beside it for comparison (Table S8, `fit_best_of_three`), never chosen after the fact. The ODE's K and n, and RWR's alpha, are chosen on the shown tests, the held-back fifth excluded (*Held-out rule*). The reported fit is the fit on tests whose phenotype changed (`metrics.changed_fit`); tests with no change are reported beside it (`PIPELINE_REFERENCE.md` → *Fit metrics*).

## Phenotype orientation
The PHENOTYPE node is the trait as a measurable quantity, oriented so that an increase at the node means more of the trait. The launcher (`/run-flashp` or `/run-flashp-economy`; legacy aliases `/run-flashp-trim` and `/run-flashp-cheap`) fixes two values before Step 1 and passes them to every step:

- `phenotype_node` — the measurable quantity, in Title_Case with underscores: drop direction words (reduced, increased, delayed, loss of, non-) when what remains is the quantity the user asked to raise (`Reduced Plant Height` → `Plant_Height`); when dropping them would flip the meaning, use the trait's standard positive name instead (`Delayed Senescence` → `Stay_Green`, `Non-shattering` → `Shattering_Resistance`);
- `phenotype_up` — one sentence saying what an increase means;
- `phenotype_components` — only for a **composite trait**: the size of one organ, set by
  dimensions that can move in opposite directions and so change its shape (grain size: length,
  width and thickness; fruit size: length and diameter; leaf size: length and width). List the
  dimensions; `phenotype_up` then also names the measure of the whole (organ weight, volume or
  area). Any other trait has none. A trait built from separate traits (grain yield from grain
  number and grain weight) is not a composite in this sense: its components are no proxy for it
  (`Agent/LITERATURE_REVIEW_AGENT.md` → *Direction of a test*).

| Trait as requested | `phenotype_node` | `phenotype_up` |
|---|---|---|
| Reduced Plant Height | `Plant_Height` | up = taller plants |
| Delayed Senescence | `Stay_Green` | up = more green leaf area retained late in development |
| Non-shattering | `Shattering_Resistance` | up = fewer seeds shed at maturity |
| Days to Heading | `Days_To_Heading` | up = later heading |
| Grain Size in Rice | `Grain_Size` | up = larger grains, measured as a whole by 1000-grain weight or grain volume; components grain length, width and thickness |
| Fruit Size in Tomato | `Fruit_Size` | up = larger fruit, measured as a whole by fruit weight or volume; components fruit length and diameter |

Step 1 writes them into the metadata of `perturbation_dataset.json` and of `curated_edges.json` (BUILDER reads the latter; it never reads the tests). Every `ed` is the direction of `phenotype_node`, not of whatever measure a paper reports. For a composite trait, a result that changes the organ's shape (dimensions moving in opposite directions, or only a shape index) gives no direction for the whole and makes no test (`Agent/LITERATURE_REVIEW_AGENT.md` → *Direction of a test*). When the paper reports the inverse measure (for `Stay_Green`: "accelerated senescence", "earlier chlorophyll loss"), Step 1 reverses the direction and sets `inv: true` on the test. BUILDER uses `phenotype_node` from the `curated_edges.json` metadata unchanged as the PHENOTYPE node; structure check 5 fails on a mismatch and on a negated or directional name.

## Pipeline
**Run folder.** Every run writes into its own folder, `<NET>` =
`networks/<phenotype_node>_<Sp>__<mode>_<YYYYMMDD-HHMM>/` (species code `Sp` = genus initial and
the first two letters of the epithet, e.g. `networks/Grain_Size_Osa__trim_20261008-1532/`), so runs
of one trait sit side by side. The orchestrator creates `<NET>` at Step 0 with
`Agent/shared/run_folder.py` and passes it to every step and subagent. All `data/`,
`network/`, `validation/`, `refinement/` and `supplementary/` paths are relative to `<NET>`, never
the project root. Scripts are run from the project root and take `<NET>` as an argument. Full
layout: `PIPELINE_REFERENCE.md` → *Run folder layout*.

Each step must finish and write its output files before the next step starts; never combine
steps. Before each step, read its instruction file.

| Step | Agent | Instruction file | Reads | Writes |
|------|-------|------------------|-------|--------|
| 1 | LITERATURE REVIEW (subagents: lead, workers, results readers) | `Agent/LITERATURE_REVIEW_AGENT.md` | phenotype query, `phenotype_node`, `phenotype_up` | `data/curated_edges.json`, `data/perturbation_dataset.json` (both with `phenotype_node`, `phenotype_up` in their metadata), `data/step1_report.json`; its scripts, results readers and workers write `data/results_text/`, `data/results_candidates/`, `data/step1_parts/`, `data/lit_search_log.jsonl` |
| 1.5 | LITERATURE REVIEW JUDGE | `Agent/LITERATURE_REVIEW_JUDGE_AGENT.md` | both Step 1 files | Step 1 files (append-only), `data/literature_judge_report.json` |
| 1.6 | EVIDENCE CHECK (scripts and Haiku `flashp-evidence-reader`s and `flashp-kegg-resolver`s) | `Agent/ORCHESTRATOR.md` → Step 1.6: prepare, the readers, then `evidence_compare.py <NET> --apply`, then the KEGG grounding (prepare, the resolvers, then `kegg_ground.py <NET> --apply`) | both Step 1 files | `data/evidence_batches/`, `data/kegg_batches/`, `data/evidence.json` (KEGG-grounded edges: `database`), `data/fulltext/*.txt`, `v` flags in place |
| 2 | BUILDER | `Agent/BUILDER_AGENT.md` | `data/curated_edges.json`, `data/literature_judge_report.json`, the `builder_tests.py` table | `network/network.json`, `algebraic_equations.json`, `ode_equations.json`, `node_annotations.json` |
| 2.5 | JUDGE | `Agent/JUDGE_AGENT.md` | `network/*.json`, `data/curated_edges.json` (no tests) | `network/judge_review_iteration_1.json` |
| 3 | PERTURBATION | `Agent/PERTURBATION_AGENT.md` | `data/perturbation_dataset.json`, `data/evidence.json`, `network/network.json` | `data/reconciled_perturbation_dataset.json` |
| 4 | VALIDATOR | `Agent/VALIDATOR_AGENT.md` | `network/`, `data/reconciled_perturbation_dataset.json` | `validation/*_results.json`, `validation/*.csv` |
| 5 | REFINEMENT | `Agent/REFINEMENT_AGENT.md` | `validation/`, `network/`, `data/` | `refinement/iteration_N/`, `refinement/refinement_report.json` |
| 6 | EXPORT | `Agent/EXPORT_AGENT.md` | the best model and its validation results | `supplementary/`, `network/cytoscape/`, `network/visual/` |
| 7 | STUDIO (script, no agent) | `python Agent/shared/network_to_studio.py networks --no-open` | every `networks/*/` (its best model) | `networks/Flash-P_Studio.html` |

The **best model** is the refinement iteration named by `refinement/refinement_report.json` →
`metadata.best_iteration`, or the baseline (`network/`, `data/`, `validation/`) if refinement did
not run. Every script that reports or exports a model finds it through `Agent/shared/best_model.py`.

Rules per step:
- **1** Extract everything; no network building, no test selection. Subagents only, so no search result reaches the main thread: the `flashp-literature` lead drafts and finishes, `flashp-discovery` workers run test discovery and `flashp-step1-worker`s the results candidates, the linking check and the upstream check, in parallel, into part files that `merge_step1_parts.py` appends (`Agent/LITERATURE_REVIEW_AGENT.md` → *Who does what*): knowledge first, then confirm each edge and test by search (`Agent/shared/lit_search.py`, then WebSearch), taking `d` and `qt` from the search hit. Do not open or download full papers yourself (full text reaches Step 1 only through *Results reading*); confirm from search results only. An unconfirmed edge is left out or kept with `gap: true` — the policy is in `Agent/LITERATURE_REVIEW_AGENT.md`. Every `ed` is relative to `phenotype_node` (*Phenotype orientation*).
- **1.5** Audit Step 1 against a canonical biology checklist and close gaps by search (search results only, as in Step 1) in a single pass, appending in place (append-only). Runs once.
- **1.6** Mandatory; never skip it. It runs after 1.5 (so judge-added claims are checked) and before the BUILDER. See *Evidence standard*.
- **2** Use only edges from `curated_edges.json` (Step 1 + 1.5). Generate both algebraic and ODE equations. Apply the JUDGE's `suggestions[]` once, no loop. `check_network_structure.py <NET> --dry-run` must exit 0 (9 checks; see `PIPELINE_REFERENCE.md` → *Structure check*).
- **2.5** Biological quality review in one pass. The JUDGE suggests only and writes only the slim `{verdict, suggestions[]}`; the BUILDER applies.
- **3** Copy the tests onto network nodes; add no tests and do not change the network. Then run
  `python Agent/shared/encoding_checklist.py <NET>`, which only adds flags to `fl`, and add the
  judgement flags (`PIPELINE_REFERENCE.md` → *Encoding flags*).
- **4** Read-only: run the three validators from the project root; change neither the network nor the tests.
- **5** Diagnose before fixing: cluster failures by mechanism, bundle 2–5 cluster-level fixes per iteration, re-diagnose after each; at most 2 iterations. Document every change with its biological justification, DOI and predicted effect on the ODE fit.
  After Step 4, `network/`, `validation/`, `data/perturbation_dataset.json` and `data/reconciled_perturbation_dataset.json` are read-only.
  The only writes to `data/` after Step 4 are the added-edge route in *Evidence standard*: REFINEMENT appends an edge it adds
  to `curated_edges.json` (with its DOI), and the evidence check on it (`REFINEMENT_AGENT.md` rule 8) updates `evidence.json`. Everything else REFINEMENT writes goes in `refinement/`:
  `snapshot_iteration.py <NET> init` copies the baseline into `iteration_0/`; `snapshot_iteration.py <NET> next`
  creates each new `iteration_N/` with copies of `network_snapshot.json`, `equations_snapshot.json` and
  `reconciled_perturbation_dataset_snapshot.json`; REFINEMENT adds `fixes_applied.json`, and the validators'
  `--iteration N` write the three validation results. `refinement_report.json` → `metadata.best_iteration` names the best model; export, the Studio and the structure check read it from there.
  Step 6 still writes its export products into `network/cytoscape/` and `network/visual/`; they are not model files.
  A label change needs a `test_relabel` fix with the DOI and a verbatim quote from that paper; otherwise the test is excluded with a reason (structure check 8; `Agent/REFINEMENT_AGENT.md`).
- **6** Supplementary tables and Cytoscape files from the best model.
- **7** Build the Studio once, here, and report its path.

## Non-negotiable rules
1. **Fixed equations.** The validators' math is fixed and the same for every node type: the ODE's log-linear response (the reported model; K and n swept by the validator), and the algebraic rules (geometric-mean activation, bounded-inverse inhibition) and RWR, run for comparison. The WT baseline is 1.0 for every node. Math: `PIPELINE_REFERENCE.md` → *Equation formulas*.
2. **Scripts compute, agents reason.** Every prediction, metric and check comes from the Python scripts in `Agent/shared/`; never compute or edit results yourself.
3. **DOI is the only paper field** in the data files (`d`, plus `qt` and the `v` flag on Step 1 records). Sentences, abstracts and full texts live in `data/evidence.json`. No fabricated references.
4. **No overwrite.** Each refinement iteration is saved to `refinement/iteration_N/` and never overwritten; refinement never changes the baseline network, its validation results or the tests.
5. **Every node reaches the phenotype.** No disconnected, floating or knowledge-graph nodes: every node in `network.json` has a directed path to the PHENOTYPE node (structure check 1). Biology that is not on the cascade stays in `curated_edges.json` only.
6. **Comprehensive testing.** Include all known consensus perturbations; never cherry-pick. Count targets come only from the modality-scaled table in `Agent/LITERATURE_REVIEW_AGENT.md`.
7. **`curated_edges.json` is the full repository.** Every edge found goes in, with its DOI (or `gap: true`); the BUILDER selects which to use.
8. **Schema compliance.** Every output file conforms to the Pydantic schemas in `Agent/shared/schemas/`. A non-blocking hook checks each JSON file on write (`.claude/settings.json`); fix any error immediately. Field rules: `PIPELINE_REFERENCE.md` → *Schema field rules*. Manual check:
   `python Agent/shared/validate_schema.py --network <NET>`
9. **Comparison baselines** (rescue tests compare with the mutant alone): `PIPELINE_REFERENCE.md` → *Comparison baselines* and `PIPELINE_REFERENCE.md` → *Rescue direction*.

## Metadata block
```json
"metadata": {"flash_p_version": "<output of flashp_version.py --bare>", "build_variant": "debiasing", "phenotype": "...", "species": "...", "created": "YYYY-MM-DD"}
```
Never hand-type `flash_p_version`: before writing a metadata block yourself, run
`python Agent/shared/flashp_version.py --bare` and paste its exact output (the scripts do this
themselves). `build_variant` is set by hand (`debiasing` for this build) and is unrelated to the version.

## Error handling
| Situation | Action |
|-----------|--------|
| Schema validation fails after a write | Fix the JSON immediately and re-validate |
| Search cannot confirm an edge or test, or supply its DOI | Step 1: leave it out, or keep an edge that closes a known gap with `gap: true`. Step 1.5: record it in `residual_gaps_for_builder`. Never write a placeholder DOI |
| Step 1.6 (`evidence_compare.py`) exits non-zero | See *Evidence standard* (exit codes) and `Agent/ORCHESTRATOR.md` → Step 1.6 |
| Structure check exits non-zero | Fix the network and re-run the check before the next step |
| A step cannot complete | Document what was done, save partial results, report to the user |

## Models and context
Each subagent pins its model in its `.claude/agents/flashp-*.md` frontmatter (the list: `Agent/ORCHESTRATOR.md` → *Run mode*). The orchestrator's model and the effort level come from the launcher: `/run-flashp` (Standard, native `trim`) Sonnet at medium effort, with candidate assessment, linking and upstream workers on Sonnet, and `/run-flashp-economy` (Economy, native `cheap`) Haiku at medium effort, with every subagent dispatched on Haiku. `/run-flashp-trim` and `/run-flashp-cheap` are compatibility aliases. Subagents inherit the launcher's effort, so the agent files never set `effort`. The orchestrator does no searching itself: Step 1's search results would stay in its context for the rest of the run. The session model and the auto-compact threshold are set once, in `.claude/settings.json`.

The pipeline is file-driven: each step reads the previous step's files from disk, so run Steps 1, 1.5 and 2–6
as their `flashp-*` subagents (1.6 is scripts plus evidence readers; 7 is a script) and keep only their short summaries in the main thread. Read
selectively: `grep` (Bash; a session may have no `Grep` or `Glob` tool) or `offset`/`limit` rather than whole files, never re-read a file already in
context, and pipe script output through `tail`/`grep`, reading only summary JSON fields, never the
full dumps.

## Shell commands

Never read an exit code with `$?`, `${PIPESTATUS}` or any other `$…`
expansion, and never write a file with `cat > … <<EOF` or `>` redirection: a hands-off run denies
them. It also denies `for`/`while` loops (search many names with one `grep -E "A|B|C"` or one
script), `VAR=…` assignments (write the path out), anything under `/tmp` (scratch files go under
`<NET>/`), and `rm` and `sed -i` (edit with Edit or Write). For a one-off script, write it with the
Write tool to `<NET>/scratch/<name>.py` and run `python3 -I <NET>/scratch/<name>.py`; never feed a
script to Python through a heredoc (`<<`): a run denies one with a quoted string inside braces. `evidence_compare.py`, `check_network_structure.py` and `validate_schema.py` print
`exit code: N` as their last line, so `… 2>&1 | tail -25` keeps it; for any other command, run it
without a pipe (a non-zero exit is reported by the Bash tool). Write files with the Write tool.
A denied command blocks that command's form only, never the shell: rewrite it in an allowed form (the
path written out, one plain `grep` or `head` per call, a short Python one-liner, or the Read tool) and go on. Never
stop a run, or report that Bash is unavailable, because one command was denied.
