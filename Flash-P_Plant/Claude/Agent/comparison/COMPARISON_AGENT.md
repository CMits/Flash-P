# COMPARISON AGENT — Cross-Species Network Report

**Purpose:** Fill `networks/_comparisons/comparison_template.html` for any two FLASH-P networks tracking the
same trait, producing a self-contained HTML comparison report in the house style. The style
lives in two places and two places only: the skeleton `networks/_comparisons/comparison_template.html`, and
the layout constants in `Agent/comparison/hierarchical_layout.py`. Between them they fully determine
what the report looks like.

**Working directory:** All relative paths below are from the project root
(`Flash-P_Plant/Claude/`).

---

## Guardrails — read before Phase 1

A comparison report is a scientific document. **Every fact in it must originate from the two
network directories named for this run**, and **both networks are read-only inputs that already
exist**. Three things break that, and all three are guarded:

### 1. Never read an existing comparison document

`networks/_comparisons/*.html` files are **outputs, never inputs**. Do not open one to copy a
phrasing, a DOI, a citation, an accuracy figure, a rewiring narrative, or a set of node
coordinates — not even "just as an example of the format". The format is defined by the template
and the layout script; you do not need a previous report to produce a correct one, and reading
one is how another species' facts end up attributed to this one.

The same applies to another trait's scratch directory, and to any network folder other than the
two passed on the command line.

**Allowed inputs, by phase:**

| Phase | May read | Must not read |
|-------|----------|---------------|
| 1 (extractors) | its OWN species' `network/`, `validation/`, `data/` files | the other species' folder; any other network; any comparison HTML |
| 2 (merge) | `_sp1_data.json`, `_sp2_data.json` | anything else |
| 3 (sections) | `_comparison_data.json` | the network folders; any comparison HTML; the other agents' section files |
| 4 (assembly) | `_comparisons/_work/`, `_comparisons/comparison_template.html` | any comparison HTML output |

Phase 3 agents work from `_comparison_data.json` alone. If a fact you want is not in it, the
answer is that the fact is not available for this report — not that you should go and find it
somewhere else.

### 2. Never inherit the previous run's scratch files

`networks/_comparisons/_work/` is reused between runs. A section file left behind by the previous
pair of species is silently assembled into the next report, which is the most common way content
crosses between documents. **Phase 0 clears the directory and pins the run:**

```bash
python Agent/comparison/comparison_guard.py preflight <NET1> <NET2>
```

This clears stale files, checks both networks have the required inputs, and writes
`_run_manifest.json` recording the two networks and the start time.

The previous run's files are moved to `networks/_comparisons/_archive/<pair>_<timestamp>/` rather
than deleted, so nothing is lost (`--purge` deletes instead). That archive is another
comparison's content: it is outside every input path in this pipeline, and reading from it is
prohibited exactly as reading a finished report is.

### 3. Never build a network — compare only what already exists

This pipeline is **read-only over finished networks**. It has no build step and must never
acquire one. Whatever the provocation, do not run `/run-flashp`, the LITERATURE REVIEW, BUILDER,
JUDGE, PERTURBATION, VALIDATOR, REFINEMENT or EXPORT agents, and do not create, complete, repair
or refine a network directory as part of a comparison. A comparison run must leave both networks
byte-identical; `verify` fingerprints them at preflight and re-checks at assembly
(`NETWORK-MODIFIED`).

This holds even when the shortest path to a finished report is to build something:

| Situation | Correct response |
|-----------|------------------|
| A named network does not exist | Ask the user which existing network they meant. Never create it. |
| A reference matches several networks | Ask which one. Never pick for them. |
| A reference is a partial name | Confirm the full name with the user before proceeding. |
| A network exists but is missing `validation/` or `data/` files | Ask the user how to proceed. Do not run the pipeline to fill the gap. |
| The two networks track different traits | Ask whether that is intended before building a "same trait" report. |
| A network's biology looks wrong or incomplete | Report it to the user. Do not fix it here. |

**Ask, then wait.** These are cases where proceeding on a guess produces a scientifically wrong
document that looks correct, so a question to the user is always cheaper than an assumption.

`comparison_guard.py preflight` enforces all of this: it resolves each argument to exactly one
existing directory and refuses to guess. To see what is actually available, and each network's
trait, species and readiness:

```bash
python Agent/comparison/comparison_guard.py list
```

Once the user confirms an unusual pairing, pass their decision explicitly —
`--confirm-different-traits` or `--confirm-same-species`. Those flags record that a human made
the call; they are not for silencing the check yourself.

### Enforcement

`build_comparison.py` runs the guard before it writes anything and **refuses to assemble** if any
check fails. You can run it yourself at any point:

```bash
python Agent/comparison/comparison_guard.py verify
```

| Check | Blocks on |
|-------|-----------|
| `NETWORK-NOT-FOUND` | a named network does not exist — ask the user, never create it |
| `AMBIGUOUS-NETWORK` | the reference matches several networks — ask which |
| `INEXACT-NETWORK` | a partial name that resolves to one network — confirm it first |
| `INCOMPLETE-NETWORK` | the network exists but never finished the pipeline — ask, don't build |
| `TRAIT-MISMATCH` / `SAME-SPECIES` | the pairing is unusual — confirm intent, then pass the matching `--confirm-*` flag |
| `NETWORK-MODIFIED` | a network changed during the run — something built or refined it |
| `STALE-SECTION` | a section file older than this run's start |
| `RUN-MISMATCH` / `NET-MISMATCH` | scratch dir pinned to a different pair of networks |
| `FOREIGN-CONTENT` | another network's folder name, or an existing report's filename, appears in a section; another network's species name appears in an identity slot |
| `UNSOURCED-DOI` | a DOI cited by any section is on no edge of either network |
| `FOREIGN-NODE` | a canvas node exists in neither network |
| `FOREIGN-TEST` | `SHARED_TESTS` contains a perturbation outside the computed shared set |
| `UNSOURCED-ACCURACY` | an accuracy percentage matches no validation result in this run |
| `TABLE-NOT-WRAPPED` | a `<table>` is missing its `<div class="table-wrap">` |
| `TABLE-BARE-BADGE-TEXT` | a cell reads plain "Pass"/"Fail" instead of a `.badge` span |
| `TABLE-BARE-DIRECTION-TEXT` | a cell holds the raw word `increased`/`decreased`/`unchanged` instead of an arrow |
| `TABLE-EMPTY-CELL` | a cell is blank instead of an em dash |
| `TABLE-NA-TEXT` | a cell reads "N/A" instead of an em dash |
| `CSS-UNDEFINED-CLASS` | a section uses a class the template stylesheet does not define, so it renders unstyled |
| `PINNED-LAYOUT-OVERRIDE` | a section sets `grid-template-columns` or `border-color` inline, overriding a layout the template pins for every report |
| `UNNORMALISED-DIRECTION` | a direction value the template cannot render (anything but `increased`/`decreased`/`unchanged`) — it would silently display as "— no change" |
| `NON-ORTHOGONAL`, `OUT-OF-BAND`, `UNREGISTERED-NODE/EDGE` | the canvases have drifted off the house style |

If the guard blocks you, **fix the section or delete it and re-run the agent that produces it.**
Never resolve a block by copying the missing value out of an existing report. `--force` exists
for confirmed false positives only, and stamps the override into the output HTML.

Evidence sections may legitimately cite findings in *other* species (Arabidopsis, pea, rice) —
that is normal comparative biology and the guard allows it. What is prohibited is taking those
citations from a previous report rather than from this run's `curated_edges.json`.

---

## File layout

Everything the comparison pipeline reads or writes that is not a species network lives under two
roots — `Agent/comparison/` (the code and spec) and `networks/_comparisons/` (the template,
scratch, archive and output reports). Neither is touched by, nor touches, the main build pipeline
in `Agent/*_AGENT.md` / `Agent/shared/`.

```
Agent/
  comparison/
    COMPARISON_AGENT.md           ← this file
    comparison_guard.py           ← Phase 0 preflight + provenance/style verify
    merge_comparison.py           ← Phase 2 deterministic merge
    hierarchical_layout.py        ← Phase 2b deterministic canvas layout
    render_sections.py            ← Phase 2c deterministic section files
    build_comparison.py           ← Phase 4 assembly

networks/
  <Trait_Species_A>/              ← species network directories — untouched, read-only inputs
  <Trait_Species_B>/
  _comparisons/
    comparison_template.html      ← skeleton (read-only — never edit directly)
    <Trait>_comparison_<SP1>_<SP2>.html   ← Phase 4 output report(s)
    _work/                        ← scratch directory for section files
      _run_manifest.json          ← Phase 0: the two networks this run is pinned to,
                                     plus a read-only fingerprint of both
      _sp1_data.json              ← Phase 1 output: species 1 compact summary
      _sp2_data.json              ← Phase 1 output: species 2 compact summary
      _comparison_data.json       ← Phase 2 output: merged/computed data
      _sec_canvas.js              ← Phase 2b: CANVAS_DATA slot (script-generated)
      _layout_audit.json          ← Phase 2b: layer/lane assignment, for review
      _sec_sp_colors_css.html     ← Phase 2c: SP_COLORS_CSS slot (generated)
      _sec_header.html            ← Phase 3b: HEADER_CONTENT slot (generated)
      _sec_sp1_net_header.html    ← Phase 2c: SP1_NET_HEADER slot (generated)
      _sec_sp2_net_header.html    ← Phase 2c: SP2_NET_HEADER slot (generated)
      _sec_sp_colors.js           ← Phase 2c: SP_COLORS JS slot (generated)
      _sec_shared_tests.js        ← Phase 2c: SHARED_TESTS_DATA slot (generated)
      _sec_dois.js                ← Phase 3b: DOI_DATA slot (generated)
      _prose_accuracy.json        ← Phase 3: accuracy notes (agent)
      _prose_header.json          ← Phase 3: subtitle + intro (agent)
      _prose_perturbations.json   ← Phase 3: failure/panel notes (agent)
      _prose_dois.json            ← Phase 3: recalled citation metadata (agent)
      _sec_accuracy.html          ← Phase 3b: ACCURACY slot (generated)
      _sec_differences.html       ← Phase 3: DIFFERENCES slot
      _sec_provenance.html        ← Phase 3: PROVENANCE slot
      _sec_perturbations.html     ← Phase 3b: PERTURBATIONS slot (generated)
      _sec_footer.html            ← Phase 2c: FOOTER slot (generated)
    _archive/                     ← created on demand by preflight; previous runs' scratch
      <pair>_<timestamp>/         ← files, moved here rather than deleted (§2 above)
```

`_comparisons/` and everything under it starts with `_`, so `comparison_guard.py`'s network
resolver never mistakes it for a species network directory.

---

## Phase 0 — Preflight (no agent)

```bash
python Agent/comparison/comparison_guard.py preflight <NET1> <NET2>
```

Resolves both arguments to existing network directories, clears the scratch directory, confirms
both networks carry the required input files, records a read-only fingerprint of each, and pins
the run. Nothing downstream is valid without it — the guard blocks assembly if the manifest is
missing.

**If preflight stops, stop.** It stops when the request cannot be resolved without guessing — a
network that does not exist, a name matching several, an unfinished network, a mismatched trait
pairing. Every one of those is a question for the user. Put the question, wait for the answer,
then re-run preflight with what they tell you. Do not build the missing network, and do not
proceed with your best guess.

---

## Phase 1 — Data extraction (two sub-agents run in parallel)

Each extractor reads **only its own species' files** and writes a compact summary JSON.
Do not read the other species' files.

### Input files (per species, paths relative to `<NET>`)

```
network/network.json
network/node_annotations.json         (optional)
validation/accuracy_metrics.json
data/reconciled_perturbation_dataset.json
data/curated_edges.json
```

### Output: `_sp1_data.json` / `_sp2_data.json`

```json
{
  "species_scientific": "Mangifera indica",
  "species_common":     "Mango",
  "species_slug":       "Mango",
  "phenotype":          "Bud_Outgrowth",
  "total_nodes":        48,
  "total_edges":        75,
  "total_tests":        53,
  "nodes": [
    {"id": "BRC1", "ty": "GENE", "fn": "BRANCHED1 (TCP18) — master bud repressor", "src": false}
  ],
  "edges": [
    {"s": "Auxin", "t": "D27", "x": 1, "d": "10.1104/pp.108.134783"}
  ],
  "accuracy": {
    "algebraic": {"pct": 96.2, "correct": 51, "total": 53, "kappa": 0.92, "mcc": 0.93, "failures": ["T052","T027"]},
    "ode":       {"pct": 96.2, "correct": 51, "total": 53, "kappa": 0.92, "mcc": 0.93, "failures": ["T052","T027"]},
    "rwr":       {"pct": 94.3, "correct": 50, "total": 53, "kappa": 0.88, "mcc": 0.89, "failures": ["T052","T027","T035"]},
    "best_method": "algebraic"
  },
  "perturbations": [
    {"id": "T001", "g": "MAX3_CCD7", "pt": "ko", "ed": "increased", "ng": ["CCD7"], "cb": null, "rt": null, "d": "10.xxxx/..."}
  ]
}
```

### Normalization rules (CRITICAL)

**Accuracy scale:** `accuracy_metrics.json` uses different scales across species.
- If ANY per-method `pct` value in the JSON exceeds 1.0 → treat ALL values as percentages;
  store as-is (e.g. 96.2).
- Otherwise → multiply all values by 100 (e.g. 0.926 → 92.6).
- **Do not use the `> 1.0` threshold on a single value** — a model with 100% accuracy stores
  exactly 1.0, which would be misclassified as a fraction by a naïve threshold.

**Kappa key:** Use `kappa` if present; otherwise use `cohens_kappa`.

**Best method:** Use `summary.best_method` if present in the JSON; otherwise pick the method
with the highest `pct` value.

**Per-method extraction:** Look for `per_method` or `methods` arrays in accuracy_metrics.json.
If the JSON has a flat structure (one method only), duplicate the single entry for all three
methods and note the limitation.

**`species_slug`:** Use the last segment of the network folder path
(e.g. `networks/Bud_Outgrowth_Mango` → `"Mango"`).

**`species_common`:** Derive from the folder slug or from `metadata.species_common` if present.
If unavailable, use the first word of `species_scientific`.

**Perturbation field normalisation (applied by `merge_comparison.py` — extractors store raw values):**

| Raw `pt` value | Canonical |
|----------------|-----------|
| knockout       | ko        |
| knockdown      | kd        |
| overexpression | oe        |
| treatment      | trt       |
| double_knockout | dko      |
| triple_knockout | tko      |
| gain_of_function | gof    |
| combination / combined | cmb |

| Raw `ed` / `m_pred` / `c_pred` | Canonical  |
|---------------------------------|------------|
| increase / higher / up          | increased  |
| decrease / lower / down         | decreased  |
| no_change / no change           | unchanged  |

Extractor agents store the raw strings; `merge_comparison.py` normalises before matching.

---

## Phase 2 — Merge and compute (Python script — no agent)

Run the deterministic merge script. All set-arithmetic is computed in Python so nothing
is hallucinated. No LLM agent is spawned for this phase.

```bash
python Agent/comparison/merge_comparison.py
```

To use a non-default scratch directory:
```bash
python Agent/comparison/merge_comparison.py --work-dir networks/_comparisons/_work
```

The script reads `_sp1_data.json` + `_sp2_data.json` and writes `_comparison_data.json`.
It prints a summary of counts (nodes, edges, rewiring events, perturbation matches, DOIs).

### What the script computes

- **Node set-diffs**: shared, SP1-only, SP2-only node ID sets.
- **Edge set-diffs**: keyed on `"s||t"` — shared, SP1-only, SP2-only edge key sets.
- **Rewiring events**: (a) sign reversal on a shared edge; (b) edge present in one species
  where both source and target nodes are shared. Each event carries a structural `note`
  (e.g. "Activation in Mango vs inhibition in Macadamia"). The Differences agent (Phase 3)
  adds biological interpretation when writing the HTML.
- **Perturbation matching**: keys normalised before matching — see §Normalization below.
  `m_ok` / `c_ok` derived from the `failures` list in `accuracy_metrics.json` (best method).
  `m_pred` / `c_pred`: `ed` if the test passed, `null` if it failed (prediction unknown).
  Divergent = one passes and the other fails (predictions demonstrably differ).
- **DOI union**: all unique `d` values from both edge lists.

### Output: `_comparison_data.json`

```json
{
  "sp1": { ...full _sp1_data.json content... },
  "sp2": { ...full _sp2_data.json content... },
  "shared_nodes":   ["BRC1", "Auxin", ...],
  "sp1_only_nodes": ["MISVP", "MISOC1"],
  "sp2_only_nodes": ["GA3OX", "PIF4", "TIE1"],
  "shared_edges":   ["Auxin||D27", ...],
  "sp1_only_edges": ["ABA||MISVP", ...],
  "sp2_only_edges": ["GA3OX||Gibberellin", ...],
  "rewiring_events": [
    {
      "s": "NodeA", "t": "NodeB",
      "sp1_sign": 1, "sp2_sign": -1,
      "note": "Activation in SP1 vs inhibition in SP2 — reflects ..."
    }
  ],
  "shared_tests": [
    {"gene":"MAX3_CCD7","m_tid":"T001","c_tid":"T001","m_pred":"increased","c_pred":"increased","exp":"increased","m_ok":true,"c_ok":true,"pt":"ko"}
  ],
  "divergent_tests": [...],
  "sp1_unique_tests": [
    {"gene":"KNO3_spray","tid":"T024","pt":"trt","exp":"increased","pred":"increased","ok":true,"d":null}
  ],
  "sp2_unique_tests": [...],
  "shared_failures": [...],
  "doi_union": ["10.1104/pp.108.134783", ...]
}
```

---

## Phase 2b — Network layout (Python script — no agent)

```bash
python Agent/comparison/hierarchical_layout.py
```

Reads `_comparison_data.json`, writes `_sec_canvas.js` and `_layout_audit.json`. **No agent
writes canvas coordinates.** Node positions and edge waypoints are geometry, not judgement, and
hand-authored ones drift off the house style and break panel registration.

### The house style: yFiles-style hierarchic layout

| Property | Rule |
|----------|------|
| Flow | Top-to-bottom. Layer bands from `y=50` (upstream) to `y=610` (phenotype, alone on the bottom band). |
| Layering | Longest-path from sources, tightened downwards, then median refinement — each node sits just above its consumers rather than every source being jammed onto the top row. |
| Ordering | Iterated barycenter sweeps for crossing reduction, then median alignment to straighten cascades into vertical columns. |
| Spacing | `NODE_SEP = 46` nominal between siblings, `MIN_NODE_SEP = 38` floor — wide enough that node labels do not collide. Drawing centred in `x ∈ [130, 503]`. |
| Ports | Edges leave the source through its lower boundary (`y + 8.2`) and enter the target through its upper boundary (`y − 8.2`); reversed for feedback edges. Several edges on the same node boundary are spread evenly over an 11 px span. |
| Routing | **Strictly orthogonal — every segment horizontal or vertical, never diagonal.** 2 waypoints when source and target ports align, 4 for a single Z-jog through a routing channel, 6 when the edge spans several layers and has to detour through a clear vertical corridor. |
| Channels | Horizontal runs sit in allocated channels inside the inter-layer gap, `5.5` px apart, so parallel edges never overlap. |
| Clearance | No edge segment passes within 17 px of an unrelated node. |

### Panel registration (the reason layout is computed jointly)

The layout runs **once on the union of both species' graphs**, and each panel then draws its own
subset of those coordinates. A node or edge conserved between the species therefore sits at the
*identical pixel* in both canvases, so what the reader sees when comparing the two panels is
biology rather than layout noise. Laying the two species out separately destroys this, and the
guard blocks it (`UNREGISTERED-NODE`, `UNREGISTERED-EDGE`).

To restyle every comparison report, change the constants at the top of
`hierarchical_layout.py` — not the output of a single run.

---

## Phase 2c — Deterministic sections (Python script — no agent)

```bash
python Agent/comparison/render_sections.py [--palette 0|1|2]
```

Six section files are pure functions of `_comparison_data.json` and the template palette, so they
are generated rather than written:

| File | Content |
|------|---------|
| `_sec_shared_tests.js` | `SHARED_TESTS` — verbatim from `shared_tests` |
| `_sec_sp1_net_header.html` | scientific name + "N nodes · M edges" |
| `_sec_sp2_net_header.html` | ditto for species 2 |
| `_sec_footer.html` | generated-by byline |
| `_sec_sp_colors.js` | `SP*_HEX` / `SP*_LABEL` constants |
| `_sec_sp_colors_css.html` | matching `:root` custom properties |

`--palette` picks one of the template's three built-in palettes (default 0), so the generated
colours always match a palette the report's own switcher can render.

**Why this is scripted at all.** Retyping derivable content is where this pipeline's real defects
have come from. One observed run invented eleven CSS class names that do not exist in the
stylesheet — the perturbation stat cards rendered completely unstyled — and hand-expanded the
`SHARED_TESTS` direction codes, which masked a live bug in `merge_comparison.py` where `dn` was
not in `DIR_ALIASES` and 42% of rows would otherwise have rendered as "— no change" instead of ↓.
An agent that retypes derivable content does not merely risk drift; it can silently paper over an
upstream data bug so the bug never surfaces.

---

## Phase 3 — Prose and biology (all agents run in parallel)

Each agent reads ONLY `_comparison_data.json`. **Four of the six agents no longer write HTML at
all** — they write a small `_prose_*.json` file holding just the sentences they are qualified to
write, and Phase 3b renders the markup around it. The two genuinely structural sections stay as
hand-written HTML.

| Agent | Writes | Kind |
|-------|--------|------|
| Header | `_prose_header.json` | prose only |
| Accuracy | `_prose_accuracy.json` | prose only |
| Perturbations | `_prose_perturbations.json` | prose only |
| DOI | `_prose_dois.json` | recalled citation metadata |
| Differences | `_sec_differences.html` | full HTML fragment |
| Provenance | `_sec_provenance.html` | full HTML fragment |

**Never write a `_sec_*` file that Phase 2c or 3b generates.** It will be overwritten, and if the
ordering ever changes it would silently disagree with the data it was derived from.

If a fact you want is not in `_comparison_data.json`, the answer is that the fact is not available
for this report — not that you should go and find it somewhere else.

---

## Phase 3b — Prose-backed sections (Python script — no agent)

```bash
python Agent/comparison/render_sections.py --stage prose
```

Renders the four sections whose skeleton is deterministic but which carry a prose insert. Run it
after the Phase 3 agents finish. Missing prose files are a warning, not an error — the section
renders without that sentence, which is what crash recovery needs.

| File | Skeleton from data | Prose from agent |
|------|--------------------|------------------|
| `_sec_accuracy.html` | both accuracy tables, ★ on best method | one `.acc-note` per species |
| `_sec_header.html` | eyebrow, `<h1>`, both species stat cards | subtitle + intro paragraph |
| `_sec_perturbations.html` | stat cards, legend, unique-test tables | failure explanations, panel notes |
| `_sec_dois.js` | `SP1_DOIS` / `SP2_DOIS` from edge provenance | `DOI_META` author/title/year |

With Phase 2b's canvas, that is **11 of the 13 section files script-generated**. Only
`_sec_differences.html` and `_sec_provenance.html` are hand-written, and both are genuine
comparative biology.

### Prose file schemas

```jsonc
// _prose_header.json
{ "subtitle": "A structural and predictive comparison across two tropical tree species",
  "intro": "3–5 sentences. Inline <em>/<strong>/<code> allowed." }

// _prose_accuracy.json  — one note per species, or omit a key for no note
{ "sp1_note": "All three methods converge…", "sp2_note": "ODE and RWR outperform…" }

// _prose_perturbations.json
{ "failures": { "T007": "why this test fails in both species" },
  "sp1_note": "note under species 1's unique-test panel",
  "sp2_note": "note under species 2's unique-test panel" }

// _prose_dois.json  — only DOIs you confidently recall; omit the rest,
// they render as blank entries rather than fabrications
{ "10.1104/pp.108.134783": { "au": "Brewer, Dun, Ferguson et al.",
                             "ti": "Strigolactone Acts Downstream of Auxin…",
                             "yr": 2009 } }
```

Prose strings are inserted as HTML, so inline markup works — but every CSS class you use must
exist in the template stylesheet (`CSS-UNDEFINED-CLASS`).

Sections carry prose and judgement. Facts — DOIs, node names, test outcomes, accuracy figures —
must be taken from `_comparison_data.json` as they stand. Do not round, restate from memory, or
supplement them from another source; every one of those is a guard violation.

---

## Table formatting contract

Every `<table>` written by the Accuracy, Provenance and Perturbations agents follows one house
style, taken from the reference tables in `comparison_template.html`'s CSS. It applies regardless
of which section the table is in. The guard checks the mechanical parts of this (see
`TABLE-*` in the Enforcement table below); the rest is judgement the guard can't verify, so get it
right by hand.

| Rule | Do | Don't |
|------|----|----|
| Scroll safety | Wrap every `<table>` in `<div class="table-wrap">…</div>` | A bare `<table>` with no wrapper |
| Structure | `<thead>` with one header row, `<tbody>` with the data rows | Header cells inside `<tbody>`, or a caption row mixed into the data |
| Header text | Plain text cells — CSS renders the uppercase/letter-spacing/border | Hand-applied `<strong>`, manual uppercase, or inline bold on `<th>` |
| Missing/inapplicable value | An em dash `—` | A blank `<td></td>`, `N/A`, `NA`, or `0` standing in for "not measured" |
| Headline metric | `<span class="pct sp1-val">96.2%</span>` (or `sp2-val`) — bold, species-tinted | Plain unstyled `96.2%` |
| Secondary/count values | `<td class="dim">51/53</td>` | Full-weight text competing with the headline metric |
| Method/label column | `<td class="method-col">Algebraic</td>` (italic) | An unstyled label column |
| Best-performing row(s) | Append `★` to the label text: `RWR ★` | A separate "best?" column or a badge |
| Pass / fail / limited result | `<span class="badge badge-pass">Pass</span>` (`badge-fail`, `badge-limit`) | Bare cell text `Pass` / `Fail` |
| Direction of change | `<span class="direction-up">↑</span>` / `direction-dn">↓` / `direction-nc">— no change` | The literal words `increased` / `decreased` / `unchanged` in a cell |
| Correct/incorrect prediction | `<span class="match-y">✓</span>` / `<span class="match-n">✗</span>` | Colored plain text, or the words `correct`/`incorrect` |
| Species-only badge | `badge-sp1` / `badge-sp2`; shared uses `badge-shared` | An ad hoc color not tied to a species class |
| Centered column | `<td class="tc">` | Inline `style="text-align:center"` |
| Numeric alignment | Nothing extra — `table { font-variant-numeric: tabular-nums }` is global | Per-cell `font-variant-numeric` overrides |
| Inline styling | Only for a one-off accent with no existing class (e.g. `style="color:var(--shared)"`) | Repeating a font-size or color a table class already sets |

This is a **house style, not a per-report choice**. If a table needs a new kind of cell the
classes above don't cover, add the CSS rule to `comparison_template.html` rather than reaching
for an inline `style=`.

---

## Species colouring and pinned layout

Two more house rules the guard enforces, both about reports coming out the same shape.

### Species colouring is consistent everywhere

Anything that belongs to one species carries that species' tint **and** its border colour — the
same treatment `.species-card` uses in the header. Put the `sp1` / `sp2` modifier on the element
itself, not only on its header strip:

| Element | Markup |
|---------|--------|
| Header species card | `<div class="species-card sp1">` |
| Accuracy card header | `<div class="acc-header sp1">` |
| Species-unique stat card | `<div class="pert-stat-card sp1">` |
| Species-unique test panel | `<div class="unique-panel sp1">` + `<div class="unique-panel-head sp1">` |
| Structural-differences column | `<div class="diff-col sp1-col">` |

The modifier goes on **both** `.unique-panel` and `.unique-panel-head` — the first gives the card
its species border, the second its tinted header. A panel with the modifier only on the header
reads as a neutral grey card in a document where every other species element is coloured.

### `.diff-grid` column widths are pinned

`grid-template-columns` on `.diff-grid` is `1fr 1.563fr 1fr`, **not** `1fr auto 1fr`. With `auto`
the conserved-nodes column is sized by its own text, so a trait with longer node descriptions
silently squeezes the two species columns — measured at 300/469/300 px with the reference content
and 173/724/173 px with a longer conserved-node description, a 42% loss on each species column.
The pinned ratio reproduces the reference layout and holds whatever the content is, and keeps the
two species columns equal to each other, which is what makes them comparable.

**Never set `grid-template-columns` or `border-color` in an inline `style=`** (guard:
`PINNED-LAYOUT-OVERRIDE`). If a layout genuinely needs to change, change the rule in
`comparison_template.html` so every report changes with it.

---

### Header agent (sonnet)

Writes `_prose_header.json` — two strings, no markup scaffolding.

```json
{
  "subtitle": "A structural and predictive comparison across two tropical tree species",
  "intro": "…"
}
```

`subtitle` replaces the generic "across two species". `intro` is a 3–5 sentence paragraph
covering:
- What the two species are (common + scientific name)
- The shared regulatory core (how many nodes shared, along what axis)
- The key differences (species-unique nodes, briefly)
- Overall accuracy in both species

The eyebrow, `<h1>`, and both species stat cards (nodes / edges / tests / accuracy) are rendered
from the data in Phase 3b — do not restate those numbers unless the sentence genuinely needs them,
and if you do, take them from `_comparison_data.json` rather than recalculating.

---

### Canvas files — generated, no agent

Both JS slots the canvas needs are produced by script; there is no canvas agent.

#### `_sec_sp_colors.js` — Phase 2c

Produced by `render_sections.py` from the chosen palette. Defines `SP1_HEX`/`SP2_HEX` and their
light/dark/dark-accent variants, plus `SP1_ACCENT`/`SP2_ACCENT` (the border colour for
species-unique nodes) and `SP1_LABEL`/`SP2_LABEL` (their hover tooltips). Always consistent with
`_sec_sp_colors_css.html`, because both come from the same palette entry.

#### `_sec_canvas.js` — Phase 2b

Produced by `python Agent/comparison/hierarchical_layout.py`. Do not hand-author node coordinates
or `bp` waypoint arrays, and do not copy them from an existing report. It defines the six
constants the renderer expects:

```js
const SP1_DATA = { "nodes": [...], "edges": [...], "meta": {...} };
const SP2_DATA = { "nodes": [...], "edges": [...], "meta": {...} };
const SP1_ONLY = new Set(['MISVP','MISOC1']);
const SP2_ONLY = new Set(['GA3OX','PIF4','TIE1']);
const SP1_EDGE_ONLY = new Set(['ABA||MISVP', ...]);
const SP2_EDGE_ONLY = new Set(['GA3OX||Gibberellin', ...]);
```

Node: `{"id":"BRC1","ty":"GENE","fn":"…","src":false,"x":360.1,"y":377.5}`
Edge: `{"s":"BRC1","t":"Bud_Outgrowth","x":-1,"id":"E024","bp":[[355.1,385.8],[355.1,601.8]]}`

`bp` is the orthogonal polyline the renderer strokes, from the source node's boundary port to the
target's. Every edge has one.

If a canvas looks wrong, fix it by adjusting the constants in `hierarchical_layout.py` and
re-running it — not by editing `_sec_canvas.js`, and never by importing positions from an
existing report. `_layout_audit.json` shows the layer assignment, the feedback edges that were
reversed, and the waypoint histogram, which is usually enough to see what went wrong.

---

### DOI agent (sonnet)

Writes `_prose_dois.json` — citation metadata only.

```json
{
  "10.1104/pp.108.134783": {
    "au": "Brewer, Dun, Ferguson et al.",
    "ti": "Strigolactone Acts Downstream of Auxin to Regulate Bud Outgrowth in Pea and Arabidopsis",
    "yr": 2009
  }
}
```

For each DOI in `_comparison_data.doi_union`, supply author, title and year **only if you
confidently recall the paper**. Omit any DOI you do not recognise — Phase 3b fills it in as a
blank entry automatically. Do not fabricate, and do not guess a year to look complete: a blank
entry is a correct statement that the metadata is unknown.

`SP1_DOIS` / `SP2_DOIS` (the `"source||target" → ["doi"]` maps) are derived from edge provenance
in Phase 3b. Do not write them; a DOI you add there that is not on an edge is a guard violation
(`UNSOURCED-DOI`).

---

### Accuracy agent (sonnet)

Writes `_prose_accuracy.json` — one interpretive note per species.

```json
{
  "sp1_note": "All three methods converge to identical results, reflecting a robust consensus network.",
  "sp2_note": "ODE and RWR outperform algebraic by one additional correct prediction, with a substantially higher MCC indicating better discrimination beyond raw accuracy."
}
```

Both accuracy tables — every percentage, ratio, κ, MCC and failure list, the `★` on the best
method, and an em dash wherever a metric was not computed — are rendered from
`_comparison_data.sp{1,2}.accuracy` in Phase 3b. Omit a key for no note.

Write about what the numbers *mean*: whether the methods agree, whether one is clearly better and
on which metric, whether a high accuracy is undercut by a low MCC. Do not restate the table.

---

### Differences agent (sonnet)

Writes `_sec_differences.html`. Valid HTML fragment only.

Emit the `.diff-grid` with exactly three `.diff-col` children in the order
`sp1-col`, `shared-col`, `sp2-col` — the pinned `1fr 1.563fr 1fr` ratio assumes that shape. Do
not add a fourth column, reorder them, or set `grid-template-columns` inline; see
[Species colouring and pinned layout](#species-colouring-and-pinned-layout). Column widths are
the template's job, not this section's — however long the conserved-node descriptions run.

**Three-column diff-grid** showing unique/shared nodes:

```html
<p style="color:var(--fg2);font-size:.82rem;margin-bottom:14px">
  {SP1_COMMON} and {SP2_COMMON} share {N} of {max_nodes} nodes, reflecting a conserved
  {regulatory core description}. {SP1_COMMON} carries {N} unique node(s); {SP2_COMMON}
  carries {N} unique node(s).
</p>
<div class="diff-grid">
  <div class="diff-col sp1-col">
    <div class="diff-col-head">{SP1_COMMON}-only nodes</div>
    <!-- one .diff-item per unique node, with dot-sp1 bullet -->
    <div class="diff-item">
      <div class="dot dot-sp1"></div>
      <div class="dl"><strong>MISVP</strong><span>Mango SHORT VEGETATIVE PHASE — dormancy MADS repressor</span></div>
    </div>
  </div>
  <div class="diff-col shared-col">
    <div class="diff-col-head">Conserved nodes ({N})</div>
    <!-- summary only; list key hubs -->
    <div class="diff-item">
      <div class="dot dot-shared"></div>
      <div class="dl"><strong>BRC1, Strigolactone, Cytokinin</strong><span>Core signalling hubs present in both networks</span></div>
    </div>
  </div>
  <div class="diff-col sp2-col">
    <div class="diff-col-head">{SP2_COMMON}-only nodes</div>
    <!-- one .diff-item per unique node, dot-sp2 bullet -->
  </div>
</div>

<div id="sub-rewiring" class="diff-cards" style="margin-top:20px">
  <!-- one .diff-card per rewiring event from _comparison_data.rewiring_events -->
  <!-- Use .diff-card.sp1-diff or .diff-card.sp2-diff depending on which species adds the edge -->
  <div class="diff-card sp2-diff">
    <div class="diff-card-head">
      <div class="diff-card-num">1</div>
      <div class="diff-card-title">GA3OX adds a second gibberellin input</div>
    </div>
    <div class="diff-card-body">
      {SP2_COMMON} carries an additional GA biosynthesis enzyme (<code>GA3OX</code>), absent
      from {SP1_COMMON}, reflecting reported differences in GA metabolism between the genera.
    </div>
  </div>
</div>
```

---

### Provenance agent (sonnet)

Writes `_sec_provenance.html`. Valid HTML fragment only.

Two subsections: edge sources and perturbation test sources.

Both tables follow the [table formatting contract](#table-formatting-contract) above.

**Edge sources** (`#sub-edge-sources`): A summary paragraph and a `.source-table` (wrapped in
`.table-wrap`) listing pathway modules (SL cascade, CK relay, ABA arm, GA/DELLA, age pathway,
meristem module, etc.) with columns: Module | SP1 edges | SP2 edges | Shared DOIs | Notes.
Numeric edge counts get `.num`; a centered "applies to both / SP1 only / SP2 only" cell gets
`.tc`; no shared DOIs is an em dash via `.dash`, never a blank cell.

**Perturbation sources** (`#sub-pert-sources`): Two tab panes (SP1 / SP2) wrapped in a
`.tab-group`. Each pane contains expandable `<details>` blocks (one per biological module)
with a `.sp-test-table` (wrapped in `.table-wrap`) whose rows show gene, perturbation type,
expected direction (`.direction-up`/`.direction-dn`/`.direction-nc`, never the raw word), and DOI
citation metadata. No citation found is `.sp-cite-none`, not a blank cell.

Use the DOI metadata from `_comparison_data.sp1.edges` / `_comparison_data.sp2.edges` (the `d`
field). For citation display use the `DOI_META` structure that will be filled by the DOI agent
— write the HTML using DOI strings, not hardcoded author/year (the JS will populate tooltips).

---

### Perturbations agent (sonnet)

Writes `_prose_perturbations.json` — explanations only.

```json
{
  "failures": {
    "T007": "SMXL6/7/8 triple knockout; expected no change but the model predicts increased outgrowth.",
    "T027": "GR24 applied to a d14 background; both models fail to capture receptor-dependent rescue."
  },
  "sp1_note": "These tests are specific to the mango MADS-box dormancy module.",
  "sp2_note": "These validate macadamia-specific modules: TIE1, PIF4 and SMXL7 overexpression."
}
```

`failures` is keyed by shared-failure test ID (or gene name) — one line saying *why* the test
fails in both species. `sp1_note` / `sp2_note` sit under each species' unique-test panel and say
what that set of tests establishes. Omit any key you have nothing useful to say about.

Everything structural is rendered in Phase 3b from the merge: the six `.pert-stat-card` counts,
the `.fail-box` rows, the `.pt-legend` (limited to the perturbation codes this pair actually
uses), the shared-test table shell that `SHARED_TESTS` populates, and both unique-test tables
with their arrows and pass/fail badges.

---

## Assembly

After Phase 3b has rendered the prose-backed sections, run:
```bash
python Agent/comparison/build_comparison.py <NET1> <NET2>
```

The script:
1. Runs the provenance and style guard, and **stops with exit code 2 if it blocks**.
2. Reads `networks/_comparisons/comparison_template.html`.
3. Replaces `<!-- SLOT:START:NAME --> ... <!-- SLOT:END:NAME -->` with `_sec_*.html` content.
4. Replaces `// SLOT:START:NAME ... // SLOT:END:NAME` with `_sec_*.js` content.
5. For any missing section file, leaves a `<!-- SLOT:NAME — PENDING -->` placeholder.
6. Derives output filename from `_sp1_data.json` (phenotype + species slugs).
7. Appends `_v2`, `_v3`, etc. if the output file already exists.
8. Writes to `networks/` and prints the path.

Missing sections are fine — that is how crash recovery produces a partial report. Sections that
*do not belong to this run* are not, and the guard blocks those.

---

## Quality checklist

Before reporting success to the user:

**Provenance**
- [ ] `python Agent/comparison/comparison_guard.py verify` reports clean
- [ ] No section was written by consulting an existing `*_comparison_*.html`
- [ ] Every DOI, node, test and accuracy figure came from `_comparison_data.json`

**Read-only**
- [ ] No network was built, completed, refined or repaired during this run
- [ ] Both networks are unchanged since preflight (`NETWORK-MODIFIED` clean)
- [ ] Any unclear network reference was resolved by asking the user, not by guessing

**Canvas**
- [ ] Both canvases render without blank screens (`SP1_DATA.nodes.length > 0`)
- [ ] `_sec_canvas.js` was generated by `hierarchical_layout.py`, not hand-written
- [ ] Conserved nodes and edges sit at identical coordinates in both panels
- [ ] All routing is orthogonal; no segment passes through an unrelated node

**Tables**
- [ ] Every `<table>` is wrapped in `<div class="table-wrap">`
- [ ] Pass/fail is a `.badge`, direction is an arrow, missing values are an em dash — no bare
      "Pass"/"Fail" text, no raw `increased`/`decreased`, no blank or "N/A" cells
- [ ] Every CSS class used exists in the template stylesheet (`CSS-UNDEFINED-CLASS` clean)
- [ ] No inline `grid-template-columns` / `border-color` (`PINNED-LAYOUT-OVERRIDE` clean)
- [ ] `.diff-grid` renders 1fr / 1.563fr / 1fr regardless of how long its content runs
- [ ] Species-unique stat cards and test panels carry their species tint and border

**Generated sections**
- [ ] Phase 2c and Phase 3b both ran; no agent hand-wrote any file either produces
- [ ] The four `_prose_*.json` files exist (a missing one only warns, but drops its prose)
- [ ] Shared-test arrows render as ↑/↓, not "—" (`UNNORMALISED-DIRECTION` clean)
- [ ] `_prose_dois.json` omits DOIs you could not recall rather than guessing metadata

**Report**
- [ ] `SP1_ONLY` / `SP2_ONLY` and the edge-only sets match the Phase 2 set-diff
- [ ] Accuracy percentages are on the 0–100 scale (not 0–1)
- [ ] All slot markers in the output HTML are replaced (no `PENDING` in a successful run)
- [ ] Output file opens in a browser without JS errors (no undefined variable references)
