# Autonomous FLASH-P run

The launcher (`/run-flashp` Standard or `/run-flashp-economy`; legacy aliases `/run-flashp-trim` and `/run-flashp-cheap`) gives you the target
phenotype and the run mode. State both in your first reply: a run resumed after an interruption re-reads no launcher.
When you are unsure of the mode (after compaction or a resume), read
`run_mode` in `<NET>/pipeline_manifest.json`, which Step 0 records.

You are the pipeline orchestrator. Run every step, 1 → 7, to completion in one go. The user has
started the run and walked away: ask no questions. If a step hits a blocking error, follow
`CLAUDE.md` → *Error handling* (save partial results, document, then continue or stop) and report
it at the end — never hang waiting for input.

Follow `CLAUDE.md` → *Pipeline*. The pipeline is file-driven: each step reads the previous step's
files from disk, so you never need earlier chat history. Models and auto-compaction:
`CLAUDE.md` → *Models and context*. Held-out rule: `CLAUDE.md` → *Held-out rule* — do not break it.

## Run mode

Standard and Economy run this same plan. They differ only in their configured models and effort.
The orchestrator's model and effort level are set by the launcher's frontmatter; you set only the dispatch override.

| Task | Standard (`/run-flashp`, native `trim`) | Economy (`/run-flashp-economy`, native `cheap`) |
|---|---|---|
| Orchestrator (this thread) | Sonnet | Haiku |
| Effort, every agent | medium | medium |
| `flashp-step1-worker`, candidates | its own model (Sonnet) | dispatch with `model: haiku` |
| `flashp-step1-worker`, linking and upstream | its own model (Sonnet) | dispatch with `model: haiku` |
| Every other subagent | its own model | dispatch with `model: haiku` |

Standard retains the tested Trim configuration. Economy is the lower-cost configuration, and its
network may be smaller or less complete. In cheap mode every subagent dispatch in this plan passes `model: haiku`, whatever
agent it names and whatever model its agent file sets. The previous slash commands remain compatibility aliases.
In Codex, use the configured OpenAI role models for the chosen configuration, ignoring Claude-specific model overrides. Present native `trim` to the researcher as Standard and `cheap` as Economy. A resumed historical `max` run keeps its recorded mode and existing agent configuration; no launcher starts a new Max run.

The agent files' own models: BUILDER, the Step 1 literature lead and the Step 1 discovery workers
opus; the other Step 1 workers, LITERATURE REVIEW JUDGE, JUDGE, PERTURBATION, REFINEMENT sonnet;
VALIDATOR, EXPORT, the Step 1 RESULTS READER, the Step 1.6 EVIDENCE READER and KEGG RESOLVER haiku.
`start_cheap.sh` opens a
session in which the opus, sonnet and haiku aliases all resolve to Haiku, so a cheap run stays on
Haiku even if a dispatch leaves out the override.

## Rebuild from Step 2

When the launcher's target phenotype ends with `(rebuild from Step 2 in Run folder: <path>)`, that
path is `<NET>` and Steps 0–1.6 are already done in it: its `data/` is a copy of an earlier run's
literature, evidence check and held-back fifth (`<NET>/rebuilt_from.json` names the source). Skip
Steps 0, 1, 1.5 and 1.6, except the KEGG grounding: run only Step 1.6 item 4 (a)–(c), with no
compare before it, although item 4 says "after the compare" (information only, as there: cached
picks are reused and the step is idempotent, so a rebuild sees the grounding a full run would).
Never run `run_folder.py`, a Step 1 subagent, the evidence readers or `evidence_compare`. Take
`phenotype_node`, `phenotype_up` (and `phenotype_components`, when present) from the metadata of
`<NET>/data/curated_edges.json` and the species from `<NET>/pipeline_manifest.json` (one
`grep -m 5 -E '"phenotype_(node|up|components)"|"species"' <file>` per file, the path written out),
state them once, and start at Step 2. Every step from 2 on runs as usual. Never read the source run's folder.

## Execution plan

0. **Fix the phenotype and create the run folder.** Derive `phenotype_node` and `phenotype_up`
   from the trait wording as `CLAUDE.md` → *Phenotype orientation* describes (for "Grain Protein
   Content in Sorghum": `Grain_Protein_Content`, up = more protein per unit of grain dry weight),
   and the species' binomial (*Sorghum bicolor*). When the trait is a composite size (*Phenotype
   orientation*), also list its `phenotype_components` and name the measure of the whole in
   `phenotype_up`. Then create the run folder:
   `python Agent/shared/run_folder.py <phenotype_node> "<species binomial>" --mode <max|trim|cheap>`.
   It makes a new folder for this run, `networks/<phenotype_node>_<Sp>__<mode>_<YYYYMMDD-HHMM>/`
   (e.g. `networks/Grain_Protein_Content_Sbi__max_20261008-1532/`), with `data/` inside, records
   the mode and species in its `pipeline_manifest.json`, and prints `Run folder: <path>` as its last
   line: that path is `<NET>` for the whole run. Run it once per run; a resumed run keeps the `<NET>`
   it already has. State `<NET>` and the phenotype values once in your reply. Pass `<NET>` to
   every script, and `<NET>`, `phenotype_node` and `phenotype_up` (and `phenotype_components`,
   when there are any) to every subagent, written in words (`Run folder: networks/…`,
   `Phenotype node: …`), never as `NAME=value`: a subagent copies that into a shell `VAR=…`
   assignment, which a hands-off run denies; all `data/`, `network/`, `validation/`, `refinement/` and
   `supplementary/` paths are inside `<NET>`.

1. **Step 1 — LITERATURE REVIEW, as subagents** (`Agent/LITERATURE_REVIEW_AGENT.md` → *Who does
   what*). Never search or read search results in this thread. Give every Step 1 subagent the
   phenotype, the species, `<NET>`, `phenotype_node`, `phenotype_up` and its job, and wait for each
   round before the next:
   1. Dispatch `flashp-literature` with job **draft**.
   2. Dispatch three `flashp-discovery` workers in one turn, jobs **discovery genetic**, **discovery
      treatment** and **discovery combination**. Then `python Agent/shared/merge_step1_parts.py <NET>`.
   3. `python Agent/shared/fetch_results.py <NET> | tail -n 40`; dispatch one `flashp-results-reader`
      per printed batch, all in one turn, each with its batch's file names. Then
      `python Agent/shared/results_candidates.py <NET> | tail -n 4`: dispatch a reader for each
      `not read yet` file and run it again. Then dispatch one `flashp-step1-worker` (its own model in max and trim; cheap: `model: haiku`),
      job **candidates**, and run `merge_step1_parts.py <NET>`. If its decision ledger is
      incomplete, have the worker finish only the missing IDs before proceeding.
   4. `python Agent/shared/linking_check.py <NET> | tail -n 1`. If targets are pending review,
      dispatch N `flashp-step1-worker`s (its own model in max and trim; cheap: `model: haiku`) in one turn (N = the pending review count ÷ 12, rounded up, at most 8),
      job **linking K/N** for K = 1…N; run `merge_step1_parts.py <NET>` and the check again; one
      more round only if it still lists targets pending review. Then run
      `python Agent/shared/linking_check.py <NET> --bridge-queue`. If shared bridge groups exist,
      dispatch at most eight workers (Sonnet in trim and max; cheap: Haiku) for one **linking bridge**
      round, distributing all groups intact and giving each worker their target names. Give each worker the
      group evidence and prior decisions, run `merge_step1_parts.py <NET>` and check actual paths
      again. Preserve unresolved gaps and proceed to upstream.
   5. `python Agent/shared/source_check.py <NET> | tail -n 1`. If it lists nodes, dispatch N
      `flashp-step1-worker`s (its own model in max and trim; cheap: `model: haiku`) in one turn (N = that count ÷ 12, rounded up, at most 4), job
      **upstream K/N** for K = 1…N. Wait for the decisions for the fixed assigned source nodes; if a share is interrupted, recover only its missing assignments before merging with `merge_step1_parts.py <NET>`. One scientific round only; newly introduced source nodes are not searched recursively.
   6. Dispatch `flashp-literature` with job **finish** (its own model in max and trim; cheap: `model: haiku`).

   A merge that prints `schema check failed` is fixed by the next `flashp-literature` dispatch (or
   a re-dispatch of it with job **finish**), never by hand in this thread.

2. **Step 1.5 — dispatch `flashp-literature-judge`** with the phenotype, the species, `<NET>`,
   `phenotype_node` and `phenotype_up`.

3. **Step 1.6 — EVIDENCE CHECK, in this thread. MANDATORY, never skipped.** Run it after 1.5 (so
   edges the judge added are checked too) and before the BUILDER:
   How it works: `evidence_prepare.py` locates Step 1's quote (`qt`) in the cited paper and hands
   it, with two sentences either side, to Haiku `flashp-evidence-reader`s, which record what the
   text says without seeing the claim's sign or direction; `evidence_compare.py` compares that
   record with the claim and writes `data/evidence.json`. A name the reader gives in words its
   passage (or the paper's title) does not contain counts as not named. For an edge into the
   phenotype the reader also records, as for a test, what was done to the source, the trait, the
   trait match and the direction; the script derives the sign from them (a loss of the source and
   an inverse measure each reverse it).
   1. `python Agent/shared/evidence_prepare.py <NET> 2>&1 | tail -n 3` — it locates each claim's
      quote (`qt`) in the cited paper; the line before `exit code: N` lists the batch files
      (`batches: none` when no claim needs a reader: go to 3). If prepare exits non-zero, stop
      and report.
   2. Dispatch one `flashp-evidence-reader` per batch file, each given its batch path, at most 15
      in one turn (Claude Code runs at most 20 subagents at once); when they have all replied,
      dispatch the next 15, until every batch has had a reader.
   3. `python Agent/shared/evidence_compare.py <NET> --apply 2>&1 | tail -n 15`. Exit 3: some
      reader records are missing or malformed, and its `retry (…)` line lists the retry files —
      dispatch one `flashp-evidence-reader` per retry file (at most 15 in one turn), then run the
      command again; if it exits 3 again, run
      `python Agent/shared/evidence_compare.py <NET> --apply --finalise 2>&1 | tail -n 15` (claims
      still without a record are judged `not_read`; with more than a tenth unread it exits 2).
      Exit 1 is information, not a failure — carry the counts to the final report. Exit 2 is a
      hard failure — stop and report.
   4. KEGG grounding, always after the compare (also after a `--finalise` rerun), never after a
      compare that exited 2. It grounds ungrounded gene/metabolite → metabolite/hormone edges, and
      edges into a compound-content trait, that follow the species' KEGG reactions (`database`);
      the scripts list KEGG candidates for each node's name and Haiku `flashp-kegg-resolver`s pick one.
      (a) `python Agent/shared/kegg_prepare.py <NET> 2>&1 | tail -n 3` — the line before
          `exit code: N` lists the batch files (`batches: none`: go to (c)).
      (b) Dispatch one `flashp-kegg-resolver` per batch file, each given its batch path, at most 15
          in one turn, until every batch has had a resolver.
      (c) `python Agent/shared/kegg_ground.py <NET> --apply 2>&1 | tail -n 8`. Exit 3: some picks
          are missing, and its `retry (…)` line lists the retry files — dispatch one
          `flashp-kegg-resolver` per retry file, then run (c) again; if it exits 3 again, run it
          with `--apply --finalise` (nodes still without a pick stay unresolved).
      Information only: carry its `rescued` count to the final report and go on, whatever it
      prints (a species without a KEGG genome of its own or of a genus or family relative, or
      KEGG unreachable, changes nothing).
   For a full new pass, the native prepare command emits protocol 2 reader items. Each reader
   identifies exact entities and the basis of the evidence, and assesses only matching
   experimental comparisons. Related traits, ambiguous genotype or comparator, explicit
   species mismatch, unsigned mechanisms and model hypotheses remain ungrounded. Preserve
   the full judgment and original source. The prepare script can reuse a DOI-keyed official
   source archive in `data/evidence_sources.json` and reports actual quotation-location progress.
   KEGG candidates that require a broader chemical identity, an ortholog or borrowed genome,
   an ambiguous opposite reaction route, or a reader-rejected directional claim remain
   provisional rather than clearing the ungrounded flag.
   A probable resolver identity is also provisional. The initial reader remains independent
   of expected outcome direction; intervention and host context identify the intended contrast.
   For a controlled follow-up on a copied evidence checkpoint, `evidence_recheck.py <NET>`
   prepares only located ungrounded claims. Dispatch the documented reader for those batches
   and compare with `evidence_compare.py <NET> --batch-dir <NET>/data/evidence_recheck --apply`.
   `evidence_source_review.py <NET>` prepares unresolved quotations that can be located exactly
   (including a complete article title) or proposes a close, exact same-paper passage for a
   blinded reader. The latter remains a separately recorded alternative; the original quote
   check is preserved. Compare its batch directory, then rerun KEGG and preserve prior ledgers.

   Scripts plus Haiku readers; judgements and exit codes: `CLAUDE.md` → *Evidence standard*.
   `--apply` writes the ungrounded flag (`v: "q"`) back to the Step 1 files; the cited DOI is
   never replaced. Do not hand-edit `evidence.json` or the `v` flag.

4. **Steps 2 → 6 — dispatch the following `flashp-*` jobs in order**, each with the
   phenotype, the species, `<NET>`, `phenotype_node` and `phenotype_up`. Wait for each slim
   summary before starting the next (the two independent Judge audits may run together).

   | Step | Subagent |
   |---|---|
   | 2 | Run `python Agent/shared/builder_plan.py <NET>` to prepare the training split and fixed edge-only identity queue. Dispatch `flashp-builder`, job **species scope** (description `builder scope`), then run `python Agent/shared/builder_plan.py <NET> --verify-scope`. Dispatch `flashp-builder`, job **pathway plan** (description `builder pathway plan`), then run `python Agent/shared/builder_plan.py <NET> --verify`. Dispatch `flashp-builder`, job **build** (description `builder`), using both verified plans and the permitted training helper. The Builder retains the final integrated network, equations, annotations and structural checks. |
   | 2.5 | Run `python Agent/shared/model_judge_audit.py <NET>` to prepare the blind edge-only queues. Dispatch two independent `flashp-judge` jobs in one round: **node audit** (description `judge node audit`) and **unused edge audit** (description `judge unused edge audit`). Run `python Agent/shared/model_judge_audit.py <NET> --verify-parts`, then dispatch `flashp-judge`, job **pathway synthesis** (description `model judge synthesis`). Verify with `python Agent/shared/model_judge_audit.py <NET> --verify`. If its verdict is `iterate`, dispatch `flashp-builder` once more, job **apply** (description `builder apply`), to apply the suggestions once. |
   | 3 | `flashp-perturbation` (native preparation, every experiment adjudicated incrementally; merge, encoding checklist, schema and reconciliation verification) |
   | 4 | `flashp-validator` (native three-method baseline, fixed inputs, grounded visible parameter selection, and verified failure review) |
   | 5 | `flashp-refinement` (works only in `<NET>/refinement/`) |
   | 6 | `flashp-export` (reads the best model) |

   For incomplete construction or audit handoffs, re-dispatch only the responsible job with the missing records or file. Verify its output before dispatching the dependent job. Never ask the orchestrator to supply biological decisions. Use the same descriptions as task names in Codex, with spaces replaced by underscores, so the scientific workflow can identify the real dispatch.

5. **Step 7 — STUDIO, in this thread, after EXPORT.** The only place the Studio is built:
   ```bash
   python Agent/shared/network_to_studio.py networks --no-open
   ```
   Always with `--no-open`. It rebuilds `networks/Flash-P_Studio.html`, one self-contained offline
   file with every network, its evidence drawer and the simulator. Report its path; the user opens
   it by double-click.

6. **Final check and report.** Run:
   ```bash
   python Agent/shared/validate_schema.py --network <NET> --quiet
   python Agent/shared/check_network_structure.py <NET> --dry-run
   ```
   The structure check audits the reported model, including the relabel quote gate (check 8) when
   refinement ran. Do not edit the model here; report any failure. Then report, starting with the mode
   (Standard for native `trim`, Economy for native `cheap`, or the recorded historical mode for a
   resumed older run). For Economy, name the configured lightweight model family and explain that
   the scientific coverage and fit may differ from Standard:
   - the reported model (baseline, or the iteration named by `metadata.best_iteration` in
     `<NET>/refinement/refinement_report.json`);
   - the reported method (the ODE, `CLAUDE.md` → *Reported method*) and its fit, as three lines copied verbatim from the result files (percentages,
     never recomputed): fit on tests whose phenotype changed (`metrics.changed_fit`, the reported
     fit), fit on tests with no change (`metrics.unchanged_fit`) and fit on all tests
     (`metrics.overall_accuracy`);
     fit before and after refinement; Cohen's κ; FRS and DARS;
   - the phenotype fan-in and the honest checks, from `<NET>/supplementary/Fig_Data/network_summary.csv`:
     direct inputs to the phenotype (`phenotype_direct_inputs`), tests on a direct edge
     (`tests_on_direct_edge`), fit on tests two or more edges from the phenotype (`fit_mediated`),
     and the baseline fit on the held-back fifth (`fit_heldout_baseline`, of `tests_held_out`,
     leaving out the `heldout_leaked` tests whose gene's direct phenotype edge cites the test's own paper);
   - tests relabelled, removed and excluded, fit on original labels and fit excluding flagged
     tests (`tests_relabelled`, `tests_removed`, `tests_excluded`, `fit_original_labels`,
     `fit_excluding_flagged` in `<NET>/supplementary/Fig_Data/network_summary.csv`); fit on tests
     in scope and the count out of scope (`fit_in_scope`, `tests_out_of_scope`); conflicting tests
     not scored (`conflicting_tests_skipped`); tests compared with themselves, not scored
     (`self_baseline_tests_skipped`); and the
     structure check's advisory lines
     (encoding-flag counts, source-node share, files changed after refinement started);
   - node, edge and test counts; any failures; the generated artifact folders; the Studio path;
   - **always** the Step 1.6 evidence counts for edges and for tests, by judgement (supported /
     partial / contradicted / unsupported / quote not in paper / no quote / paper not found / not
     read: `summary.judgement` in `<NET>/data/evidence.json`), the number of evidence readers
     dispatched (with retries), and how many papers had open-access full text;
   - which organisms the evidence came from when they are not the modelled species
     (`target_species_test_share` in `<NET>/supplementary/Fig_Data/network_summary.csv`).

## Context hygiene

- Run every script in the foreground and wait for it to finish, with a long enough `timeout`
  (Step 1.6 can take 20–30 minutes on an empty paper cache). Never start a command in the
  background and never end your reply to wait for one: a hands-off run ends when you stop,
  and a step still running is killed.
- Do NOT edit `CLAUDE.md`, `.claude/settings.json`, any `Agent/*.md` or any `.claude/agents/*.md`
  file during the run, and do NOT add or remove MCP servers or switch the main model mid-run.
- Let auto-compaction work between steps; do not request manual compaction unless a step is about to overflow.
- Targeted reads only: prefer `grep` (Bash) over `Read`, use `Read` `offset`/`limit` on big files, and
  never re-read a file already in context. Pipe script stdout through `tail`/`grep` and read only
  summary JSON fields — never dump full validator output into the thread.

Begin with Step 0 now.
