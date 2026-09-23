---
name: flashp-compare
description: Generate a cross-species comparison HTML report for two FLASH-P networks that already exist and track the same trait. Use whenever the user asks to compare, contrast, or report on the differences between two species' networks for a phenotype — for example, compare the bud outgrowth networks for mango and apple, how do the pea and apple flowering networks differ, or rebuild the comparison documents. Read-only over finished networks — it never builds, completes, refines or repairs a network, and never reads an existing report.
user-invocable: true
---

# FLASH-P cross-species comparison

Produce a self-contained HTML comparison report for two finished FLASH-P networks tracking the
same trait. **This is a reporting step over finished pipeline output. There is no path through it
that creates, completes, refines or repairs a network.**

## When to use

- The user names two species or two networks and asks for a comparison of a trait.
- The user asks to rebuild, refresh or regenerate an existing comparison report.

## When NOT to use

- The user wants a network *built* for a trait → that is `/run-flashp`, a different pipeline.
- Only one network is named, or the trait has no second species → ask, do not substitute.
- The user wants to explore one network interactively → `/run-flashp-studio`.

## Usage

```
/flashp-compare <NET1> <NET2>
```

Example: `/flashp-compare networks/Bud_Outgrowth_Mango networks/Bud_Outgrowth_Apple`

If the two networks are not given, ask. To show what is available with each network's trait,
species and readiness:

```bash
python Agent/comparison/comparison_guard.py list
```

All paths below are relative to the project root (`Flash-P_Plant/Claude/`). If `python` is not on
PATH, use `python3` — the scripts run on either.

---

## Three rules that override convenience at every step

1. **Compare only existing networks; never build one.** Do not run `/run-flashp` or any
   LITERATURE REVIEW / BUILDER / JUDGE / PERTURBATION / VALIDATOR / REFINEMENT / EXPORT step as
   part of a comparison, and do not create or modify a network directory. Both networks must be
   byte-identical when the run finishes — the guard fingerprints them and re-checks at assembly.

   **If a network the user names does not exist, is ambiguous, or is unfinished — ask them.**
   Do not create it, do not fill in its missing files, and do not quietly substitute the network
   you think they meant. `Days_To_Flowering`, `Days_To_Flowering_Pea` and
   `Days_To_Flowering_Pea_v2` are three different networks; "the pea flowering one" does not
   identify any of them. Put the choice to the user with the candidates listed, wait for the
   answer, then proceed. A wrong guess here produces a scientifically wrong document that looks
   entirely correct.

2. **Existing comparison reports are outputs, never inputs.** Never open a
   `networks/_comparisons/*.html` file — not to copy formatting, not for a citation, not for
   example coordinates. Every fact in the new report must come from `<NET1>` and `<NET2>`. The
   same applies to `networks/_comparisons/_archive/`, which holds a previous run's scratch files.
   The format is fully specified by `Agent/comparison/comparison_template.html` and
   `Agent/comparison/hierarchical_layout.py`; you do not need a previous report to produce one.

3. **Canvas coordinates are generated, never authored.** `_sec_canvas.js` comes from
   `hierarchical_layout.py`, which lays both species out on the union graph so the two panels stay
   pixel-registered and keep the yFiles-style hierarchic look with orthogonal routing.

Read `Agent/comparison/COMPARISON_AGENT.md` before starting. It carries the full phase structure,
data schemas, normalisation rules, layout rules, the table/colour house style, and the prose file
schemas. Follow it exactly.

---

## Phase 0 — Preflight

```bash
python Agent/comparison/comparison_guard.py preflight <NET1> <NET2>
```

Creates `networks/_comparisons/_work/`, **clears any files left over from a previous comparison**
(the main way one report's content leaks into the next), checks both networks carry the required
inputs, and pins the run by writing `_run_manifest.json`.

Clearing covers every per-run scratch file: `_sec_*`, `_prose_*`, `_doi_meta.json`, both
`_sp*_data.json`, `_comparison_data.json`, `_layout_audit.json` and the manifest. A stale
`_prose_*` is the most dangerous to leave behind — not a visibly foreign section, but a plausible
sentence about the wrong species that Phase 3b renders straight into the report.
`_doi_cache.json` is deliberately NOT cleared: a DOI's title does not depend on which species are
compared. Cleared files are archived, not deleted — see rule 2 on not reading that archive.

Preflight resolves each argument to exactly one existing network and **stops rather than
guessing**. If it stops, put its message to the user as a question and wait:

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

Required per network: `network/network.json`, `validation/accuracy_metrics.json`,
`data/reconciled_perturbation_dataset.json`, `data/curated_edges.json`, and optionally
`network/node_annotations.json`.

## Phases 1, 2, 2b, 2c — extract, merge, layout, deterministic sections

```bash
python Agent/comparison/extract_network.py <NET1> <NET2>
python Agent/comparison/merge_comparison.py
python Agent/comparison/hierarchical_layout.py
python Agent/comparison/render_sections.py
```

All deterministic Python — no agent is spawned for any of them. They compute every set-difference
and test match; write `_sec_canvas.js` and `_layout_audit.json`; and write the eleven section
files that carry no judgement (`_sec_shared_tests.js`, both `_sec_sp{1,2}_net_header.html`,
`_sec_footer.html`, `_sec_sp_colors.js`, `_sec_sp_colors_css.html`, and the five
`_sec_intro_*.html` section preambles).

## Phase 3a — citation metadata

```bash
python Agent/comparison/fetch_doi_meta.py
```

Resolves every DOI in `doi_union` against Crossref, falling back to DataCite, and writes
`_doi_meta.json`. Deterministic and safe to re-run; results cache in `_doi_cache.json`. Needs
network access — `--offline` emits whatever the cache holds. Requests go out anonymously unless
`$FLASHP_MAILTO` (or `--mailto`) supplies a contact address for Crossref's polite pool; the
metadata is the same either way, so do not put someone else's address there. A DOI neither
agency can identify falls back to recall, then to a bare DOI link, never to an invented title.

## Phase 3 — prose and biology

Work **only** from `_comparison_data.json`. If a fact you want is not in it, the fact is not
available for this report — not that you should go and find it somewhere else. Write:

| File | Content |
|------|---------|
| `_prose_header.json` | subtitle + 3–5 sentence intro |
| `_prose_accuracy.json` | one interpretive note per species |
| `_prose_perturbations.json` | verdict callout, one entry per **shared** failure, per-panel notes |
| `_prose_dois.json` | only DOIs Phase 3a reported UNRESOLVED and you confidently recall; `{}` is correct when it resolved everything |
| `_prose_pert_sources.json` | scientific name → why that organism's evidence applies here; one key per source species in either tab |
| `_prose_edge_sources.json` | pathway modules: `name`, `nodes`, `gloss`, `species_gloss`, `basis` |
| `_prose_rewiring.json` | rewiring cards: one group per biological difference, `edges` as `"source||target"` keys |
| `_sec_differences.html` | the only hand-written HTML in the report |

Two traps worth naming:

- **`name` in `_prose_edge_sources.json` is plain text — no HTML entities.** It is escaped on
  render and then matched back to derive *Applies to*; an entity there fails
  `APPLIES-TO-MISMATCH`. Write the character itself (`–`, `—`). `gloss`, `species_gloss` and
  `basis` go in as markup and take entities freely.
- **Split species-specific evidence into its own module.** A species-unique node left inside a
  shared module renders as *Applies to: Both* and hides the most informative rows in the table.
  `render_sections.py` warns when a `Both` module still contains one — treat it as a defect.
- **Never write a `_sec_*` file that Phase 2c or 3b generates.** It will be overwritten, and if
  the ordering ever changes it would silently disagree with the data it came from.
- **`_sec_differences.html` must name every node, in its own column** — all of `shared_nodes`,
  `sp1_only_nodes` and `sp2_only_nodes`. Group conserved nodes into themed `.diff-item` rows
  (one per pathway module) rather than dropping the ones that are not hubs; the guard blocks a
  partial grid with `DIFF-NODE-MISSING`. A reader cannot distinguish a node omitted for brevity
  from one the networks disagree on, so partial coverage misreports the comparison.
- **The rewiring cards are generated, not hand-written.** Put one group per *biological
  difference* in `_prose_rewiring.json` — several edges usually tell one story — and let Phase 3b
  derive the card number, the species accent (`both-diff` when a group spans both networks) and
  the `<code>` edge list with each edge's sign. Every rewiring event must be claimed by exactly
  one group; the guard blocks otherwise with `REWIRING-UNCOVERED`. Do not write `.diff-card`
  markup into `_sec_differences.html`.

## Phase 3b — render prose-backed sections

```bash
python Agent/comparison/render_sections.py --stage prose
```

Emits `_sec_accuracy.html`, `_sec_header.html`, `_sec_perturbations.html`, `_sec_dois.js`,
`_sec_provenance.html`, `_sec_edge_source_rows.html` and `_sec_rewiring.html`. A missing prose file only warns — the
section renders without that sentence. Read its warnings: it reports edges belonging to no
module, and source species with no rationale.

**19 of the 20 section files are script-generated.** Retyping derivable content is where this
pipeline's real defects have come from.

## Phase 4 — assembly

```bash
python Agent/comparison/build_comparison.py <NET1> <NET2>
```

Runs the guard, fills every slot in `comparison_template.html`, writes the report and prints its
path. The filename is derived from the trait and species slugs, with `_v2`, `_v3`… appended if it
already exists — so a rebuild does not overwrite a previous report.

**If the guard blocks assembly** (exit code 2) it names the section and the reason. Fix that
section, or delete it and regenerate it, then build again. Do not resolve a block by copying the
missing value from an existing report. `--force` overrides, but only for a false positive you
have confirmed yourself — it stamps the override into the output HTML.

Run the guard alone at any point:

```bash
python Agent/comparison/comparison_guard.py verify
```

## Before reporting success

- `comparison_guard.py verify` reports clean.
- No `PENDING` in the output HTML.
- Both networks unchanged since preflight.
- Every DOI, node, test and accuracy figure came from `_comparison_data.json`.
- Any unclear network reference was resolved by asking the user, not by guessing.

A layout `EDGE-THROUGH-NODE` warning is non-blocking and comes from the routing constants in
`hierarchical_layout.py`; it affects every report that layout produces, not this run.

## Crash recovery

Completed section files stay in `networks/_comparisons/_work/`. Running the assembly script at any
time produces a partial HTML with `PENDING` placeholders. To resume, regenerate only the missing
section files.

Do **not** re-run `comparison_guard.py preflight` to resume — it clears the scratch directory and
you would lose every completed section and `_prose_*` file. Preflight starts a new comparison only.
