# /run-flashp-compare

Generate a cross-species comparison HTML report for two FLASH-P networks that **already exist**
and track the same trait.

This command **never builds a network.** It is a reporting step that runs over finished pipeline
output. There is no path through it that creates, completes, refines or repairs a network.

## Usage

```
/run-flashp-compare <NET1> <NET2>
```

**Example:**
```
/run-flashp-compare networks/Bud_Outgrowth_Mango networks/Bud_Outgrowth_Macadamia
```

If `<NET1>` and `<NET2>` are not provided as arguments, ask the user for them before proceeding.
To show what is available, with each network's trait, species and readiness:

```bash
python Agent/comparison/comparison_guard.py list
```

---

## Orchestrator instructions

Read `Agent/comparison/COMPARISON_AGENT.md` before starting. That file contains the full phase
structure, data schemas, normalization rules, layout rules, and section-by-section
fill instructions. Follow it exactly.

**Three rules override convenience at every step:**

1. **Compare only existing networks; never build one.** Do not run `/run-flashp` or any
   LITERATURE REVIEW / BUILDER / JUDGE / PERTURBATION / VALIDATOR / REFINEMENT / EXPORT step as
   part of a comparison, and do not create or modify a network directory. Both networks must be
   byte-identical when the run finishes — the guard fingerprints them and checks.

   **If a network the user names does not exist, is ambiguous, or is unfinished — ask them.**
   Do not create it, do not fill in its missing files, and do not quietly substitute the network
   you think they meant. `Days_To_Flowering`, `Days_To_Flowering_Pea` and
   `Days_To_Flowering_Pea_v2` are three different networks; "the pea flowering one" does not
   identify any of them. Put the choice to the user with the candidates listed, wait for the
   answer, then proceed. A wrong guess here produces a scientifically wrong document that looks
   entirely correct.

2. **Existing comparison reports are outputs, never inputs.** Never open a
   `networks/_comparisons/*.html` file — not to copy formatting, not for a citation, not for
   example coordinates. Every fact in the new report must come from `<NET1>` and `<NET2>`.
   The format is fully specified by `networks/_comparisons/comparison_template.html` and
   `Agent/comparison/hierarchical_layout.py`; you do not need a previous report to produce one.
3. **Canvas coordinates are generated, never authored.** `_sec_canvas.js` comes from
   `hierarchical_layout.py`, which lays both species out on the union graph so the two panels
   stay pixel-registered and keep the yFiles-style hierarchic look with orthogonal routing.

### Setup (Phase 0)

```bash
python Agent/comparison/comparison_guard.py preflight <NET1> <NET2>
```

This creates `networks/_comparisons/_work/`, **clears any files left over from a previous
comparison** (the main way one report's content leaks into the next), checks that both networks
carry the required inputs, and pins the run by writing `_run_manifest.json`.

Cleared files are archived to `networks/_comparisons/_archive/<pair>_<timestamp>/`, not deleted, so
an interrupted run can be recovered from there by hand. Do not read from that archive during
this run — it is another comparison's content.

Preflight also resolves each argument to exactly one existing network and **stops rather than
guessing**. If it stops, take its message to the user as a question and wait:

| Guard code | What to ask |
|------------|-------------|
| `NETWORK-NOT-FOUND` | "That network doesn't exist. Did you mean one of these?" — list the candidates it printed |
| `AMBIGUOUS-NETWORK` | "That matches N networks — which one?" |
| `INEXACT-NETWORK` | "Did you mean `<full name>`?" |
| `INCOMPLETE-NETWORK` | "That network hasn't finished the pipeline — use a different one, or run FLASH-P on it separately first?" |
| `TRAIT-MISMATCH` | "These track different traits — compare them anyway?" → re-run with `--confirm-different-traits` |
| `SAME-SPECIES` | "Both are the same species — did you mean two versions of one network?" → re-run with `--confirm-same-species` |

Never answer any of these yourself by building the network or picking a candidate. The
`--confirm-*` flags record a decision the **user** made; do not pass them on your own initiative.

Required per network — preflight reports any that are missing:
- `network/network.json`
- `validation/accuracy_metrics.json`
- `data/reconciled_perturbation_dataset.json`
- `data/curated_edges.json`
- `network/node_annotations.json` (optional — skipped gracefully if absent)

Then follow the phases in `Agent/comparison/COMPARISON_AGENT.md`:
Phase 1 (extractors) → Phase 2 (merge) → Phase 2b (layout) → Phase 2c (deterministic sections) →
Phase 3 (prose + biology agents) → Phase 3b (render prose-backed sections) → Assembly.

### Merge, layout and deterministic sections (Phases 2, 2b, 2c)

```bash
python Agent/comparison/merge_comparison.py
python Agent/comparison/hierarchical_layout.py
python Agent/comparison/render_sections.py
```

All three are deterministic Python — no agent is spawned for any of them. The first computes
every set-difference and test match; the second writes `_sec_canvas.js` and `_layout_audit.json`;
the third writes the six section files that carry no judgement (`_sec_shared_tests.js`, both
`_sec_sp{1,2}_net_header.html`, `_sec_footer.html`, `_sec_sp_colors.js`,
`_sec_sp_colors_css.html`).

### Prose-backed sections (Phase 3b)

After the Phase 3 agents finish, render the four sections whose skeleton is deterministic but
which carry an agent-written prose insert:

```bash
python Agent/comparison/render_sections.py --stage prose
```

It reads `_prose_accuracy.json`, `_prose_header.json`, `_prose_perturbations.json` and
`_prose_dois.json` and emits `_sec_accuracy.html`, `_sec_header.html`,
`_sec_perturbations.html` and `_sec_dois.js`. A missing prose file only warns — the section
renders without that sentence.

**11 of the 13 section files are script-generated.** Phase 3 agents must not write any of them —
retyping derivable content is where this pipeline's real defects have come from. Only
`_sec_differences.html` and `_sec_provenance.html` are hand-written HTML.

### Assembly (Phase 4)

After all Phase 3 agents complete, run:

```bash
python Agent/comparison/build_comparison.py <NET1> <NET2>
```

The script runs the provenance and style guard, then reads
`networks/_comparisons/comparison_template.html`, fills all slots, and writes the output file. It prints the
output path on success.

**If the guard blocks assembly** (exit code 2) it names the section and the reason. Fix that
section, or delete it and re-run the agent that produces it, then build again. Do not resolve a
block by copying the missing value from an existing report. `--force` overrides, but only use it
for a false positive you have confirmed yourself — it stamps the override into the output HTML.

You can run the guard on its own at any point:

```bash
python Agent/comparison/comparison_guard.py verify
```

---

### Crash recovery

If Phase 3 is interrupted, completed section files remain in `networks/_comparisons/_work/`.
Run the assembly script at any time to produce a partial HTML with `PENDING` placeholders:

```bash
python Agent/comparison/build_comparison.py <NET1> <NET2>
```

To resume, re-run only the agents whose section files are missing from `_comparisons/_work/`.

Do **not** re-run `comparison_guard.py preflight` to resume — it clears the scratch directory and
you would lose the completed sections. Preflight is for starting a new comparison only.
