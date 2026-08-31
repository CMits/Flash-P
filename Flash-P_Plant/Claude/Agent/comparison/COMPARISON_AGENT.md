# COMPARISON AGENT — Cross-Species Network Report

**Purpose:** Fill `Agent/comparison/comparison_template.html` for any two FLASH-P networks tracking the
same trait, producing a self-contained HTML comparison report in the house style. The style
lives in two places and two places only: the skeleton `Agent/comparison/comparison_template.html`, and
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
| 4 (assembly) | `_comparisons/_work/`, `Agent/comparison/comparison_template.html` | any comparison HTML output |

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
| `APPLIES-TO-MISMATCH` | an edge-sources row's *Applies to* disagrees with where that module's edges actually are, or names a module absent from `_prose_edge_sources.json` — the column is derived, so re-render rather than editing rows |
| `DIFF-NODE-MISSING` | a conserved or species-unique node is not named in its own `.diff-col` of the structural-differences grid |
| `DIFF-GRID-SHAPE` | `_sec_differences.html` does not carry all three `.diff-col` children |
| `REWIRING-UNCOVERED` | a rewiring event is in no group, in two groups, or a group names an edge that is not a rewiring event |
| `TABLE-NOT-WRAPPED` | a `<table>` is missing its `<div class="table-wrap">` |
| `TABLE-BARE-BADGE-TEXT` | a cell reads plain "Pass"/"Fail" instead of a `.badge` span |
| `TABLE-BARE-DIRECTION-TEXT` | a cell holds the raw word `increased`/`decreased`/`unchanged` instead of an arrow |
| `TABLE-EMPTY-CELL` | a cell is blank instead of an em dash |
| `TABLE-NA-TEXT` | a cell reads "N/A" instead of an em dash |
| `CSS-UNDEFINED-CLASS` | a section uses a class the template stylesheet does not define, so it renders unstyled |
| `PINNED-LAYOUT-OVERRIDE` | a section sets `grid-template-columns` or `border-color` inline, overriding a layout the template pins for every report |
| `UNNORMALISED-DIRECTION` | a direction value the template cannot render (anything but `increased`/`decreased`/`unchanged`) — it would silently display as "— no change" |
| `NON-ORTHOGONAL`, `OUT-OF-BAND`, `UNREGISTERED-NODE/EDGE` | the canvases have drifted off the house style |
| `EDGE-OVERLAP` | two edge segments are drawn on top of each other. Coincident ink cannot be separated by zooming, so clicking there gives whichever citation the picker happens to reach. Regenerate with `hierarchical_layout.py` — never hand-adjust `bp` |
| `EDGE-CROWDED` (warning) | segments closer than the pick threshold but not coincident. Expected around a high-degree node, whose fan cannot be spread across a 20px glyph; the reader resolves these by zooming or via the canvas edge chooser |
| `EDGE-JAGGED` (warning) | the drawing bends more than its budget — long edges have gone back to jogging once per layer they cross instead of reading as columns. Regenerate; if it persists, look at `straighten_chains()` and `simplify_bends()` in `hierarchical_layout.py` |
| `LABEL-OVERLAP` | two node names are drawn on top of each other, so neither reads. `sep()` reserves for this from measured text; regenerate with `hierarchical_layout.py` |
| `LAYER-OVERFLOW` | a row was compressed past its own minimum separations to fit the x band, leaving glyphs closer than they are drawn wide. The band is solved from demand, so this means it could not reach what the row needed — previously only a stdout warning, and it shipped silently |

If the guard blocks you, **fix the section or delete it and re-run the agent that produces it.**
Never resolve a block by copying the missing value out of an existing report. `--force` exists
for confirmed false positives only, and stamps the override into the output HTML.

Evidence sections may legitimately cite findings in *other* species (Arabidopsis, pea, rice) —
that is normal comparative biology and the guard allows it. What is prohibited is taking those
citations from a previous report rather than from this run's `curated_edges.json`.

---

## File layout

Everything the comparison pipeline reads or writes that is not a species network lives under two
roots — `Agent/comparison/` (the code, spec and template — everything tracked in git) and
`networks/_comparisons/` (scratch, archive and output reports — all generated, and ignored by
git). Neither is touched by, nor touches, the main build pipeline in `Agent/*_AGENT.md` /
`Agent/shared/`.

**The template is source, not output.** It lives beside the code that reads it, and both
`build_comparison.py` and `comparison_guard.py` resolve it from `__file__`, so it is found
whatever the working directory is. Putting it under `networks/` would place a tracked file inside
a tree that is deliberately gitignored as generated output, and the pipeline would not survive a
fresh checkout.

```
Agent/
  comparison/
    COMPARISON_AGENT.md           ← this file
    comparison_template.html      ← the skeleton (read-only at run time; edit to restyle
                                     every report — see "house style" below)
    comparison_guard.py           ← Phase 0 preflight + provenance/style verify
    extract_network.py            ← Phase 1 deterministic per-species extraction
    merge_comparison.py           ← Phase 2 deterministic merge
    hierarchical_layout.py        ← Phase 2b deterministic canvas layout
    render_sections.py            ← Phase 2c deterministic section files
    build_comparison.py           ← Phase 4 assembly

networks/
  <Trait_Species_A>/              ← species network directories — untouched, read-only inputs
  <Trait_Species_B>/
  _comparisons/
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
      _prose_perturbations.json   ← Phase 3: callout + failure/panel notes (agent)
      _prose_dois.json            ← Phase 3: recalled citation metadata (agent)
      _prose_edge_sources.json    ← Phase 3: pathway modules + basis (agent)
      _prose_pert_sources.json    ← Phase 3: per-source-species rationale (agent)
      _doi_meta.json              ← Phase 3a: citation metadata resolved from Crossref
      _sec_accuracy.html          ← Phase 3b: ACCURACY slot (generated)
      _sec_differences.html       ← Phase 3: DIFFERENCES slot (the only hand-written one)
      _prose_rewiring.json        ← Phase 3: rewiring card groups (agent)
      _sec_rewiring.html          ← Phase 3b: REWIRING slot (generated)
      _sec_edge_source_rows.html  ← Phase 3b: EDGE_SOURCE_ROWS slot (generated)
      _sec_provenance.html        ← Phase 3b: PROVENANCE slot (generated)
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

Resolves both arguments to existing network directories, clears the scratch directory (every
`_sec_*`, `_prose_*` and derived data file from the previous pair — but not `_doi_cache.json`,
which is species-independent), confirms
both networks carry the required input files, records a read-only fingerprint of each, and pins
the run. Nothing downstream is valid without it — the guard blocks assembly if the manifest is
missing.

**If preflight stops, stop.** It stops when the request cannot be resolved without guessing — a
network that does not exist, a name matching several, an unfinished network, a mismatched trait
pairing. Every one of those is a question for the user. Put the question, wait for the answer,
then re-run preflight with what they tell you. Do not build the missing network, and do not
proceed with your best guess.

---

## Phase 1 — Data extraction (Python script — no agent)

```bash
python Agent/comparison/extract_network.py <NET1> <NET2>
```

Each species is extracted from **only its own files**. This is a pure data transform, so it is
a script: the summaries feed every downstream set-difference and the `doi_species` map that the
edge-sources table cites, and hand-extraction is where drift enters.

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
  "doi_species": {
    "10.1104/pp.108.134783": ["Arabidopsis thaliana", "Pisum sativum"]
  },
  "perturbations": [
    {"id": "T001", "g": "MAX3_CCD7", "pt": "ko", "ed": "increased", "ng": ["CCD7"], "cb": null, "rt": null, "d": "10.xxxx/..."}
  ]
}
```

**`doi_species`** is what makes the edge-sources table's *Evidence source species* column
sourced rather than recalled. Edges carry only a DOI, but `perturbation_dataset.json` records
both a `d` and an `sp` per test, so the study species is recoverable for any DOI that also
backs a test — in practice most of them. It is **restricted to DOIs carried by an edge of
`network.json`**, because the column describes edge evidence and a DOI on no edge would fail
`UNSOURCED-DOI` anyway. DOIs with no species record are simply absent; the renderer shows an
em dash rather than guessing.

For the same reason a test's own `d` is nulled when that DOI is on no edge: REFINEMENT can drop
an edge after Step 1, orphaning the citation of any test that shared its DOI.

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
- **Per-species citations on shared tests** (`m_d` / `c_d`): both are carried, never one.
  A shared test is usually backed by the same paper in both networks, but not always —
  species-specific field trials (GA, temperature, nitrogen) reach the same result from
  different literature. Collapsing the two would attribute one species' evidence to the
  other. `extract_network.py` has already nulled any DOI that sits on no edge, so what
  survives here is citable.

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
    {"gene":"MAX3_CCD7","m_tid":"T001","c_tid":"T001","m_pred":"increased","c_pred":"increased","exp":"increased","m_ok":true,"c_ok":true,"pt":"ko","m_d":"10.1038/nature07271","c_d":"10.1038/nature07271"}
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
| Flow | Top-to-bottom. Layer bands start at `y=50` (upstream); the bottom is an **output**, not a constant — each gap is sized to the routing it carries, so the drawing is as tall as it needs to be (`Y_BOTTOM_MAX` is only a ceiling). The phenotype sits alone on the bottom band. |
| Layering | Longest-path from sources, tightened downwards, then median refinement — each node sits just above its consumers rather than every source being jammed onto the top row. |
| Long edges | An edge spanning more than one layer is split into a chain of per-layer placeholders before ordering. They draw nothing, but they make the long edge part of crossing reduction and reserve it a column, instead of it being threaded past the nodes after the fact. |
| Ordering | Iterated barycenter sweeps for crossing reduction, then median alignment — of cascades and of whole placeholder chains — to straighten them into vertical columns. |
| Width | **The x band is an output, not a constant** — the same treatment the bottom band already had. A real comparison union is 16–18 layers tall, so at the old fixed 440 px the drawing's aspect was about 0.25 against a panel that can show 0.58: the fit was always height-limited, over half the canvas width sat empty, and rows overflowed anyway. `solve_width()` takes the larger of what the widest row needs uncompressed and `affordable_width()` — the width at which the panel stops being height-limited, below which width costs **no zoom at all**. On the reference pair this took the band from 440 to ~900 and, at the same time, the fit from 0.48 to 0.53, mean bends from 3.06 to 2.5, coincident segments from 4 to 0 and row overflows from 2 to none. |
| Spacing | `MIN_NODE_SEP = 38` is only the **floor** between two labelled nodes; the real separation is measured from their names (`label_sep()`). `REAL_DUMMY_SEP = 18` for a routing column beside a glyph, `DUMMY_SEP = 9` between two routing columns. A label constraint spans whatever routing columns lie between two nodes, which no pairwise rule can express, so `row_pair_seps()` spreads the shortfall over the gaps inside the span and stores the result in `PAIR_SEP`. `sep()` reads that, which is how every pass that moves a node — the relax sweeps, `straighten_chains`, `settle_chains`, `decollide_stubs`, `_fit_row` — honours the labels without knowing about them. |
| Labels | **Names are drawn below the glyph, never inside it.** Inside was never survivable: at 6.5 px on a 20 px circle, half the node names in this repository are wider than the glyph they sit on and the longest are three times its width, so they ran through the neighbouring gene — and nothing measured the text, so `MIN_NODE_SEP` was a guess unrelated to it. The size is solved with the layout rather than asserted: the old fixed 6.5 world units rendered at **3.1 CSS px** at the panel fit, so `LABEL_PX_TARGET` names what the reader should actually get and the world size is `target / fit`, capped at `LABEL_WORLD_MAX`. It is emitted as `LABEL_STYLE` beside the coordinates, along with each name's wrap (`lb`), so the renderer cannot draw a label larger than the row reserved for or break it somewhere else. Labels cross the routing lanes under their own node; the renderer's background-coloured halo is what pays for that. `audit_label_overlaps()` measures the drawing that ships, not the reservation, and the guard fails on `LABEL-OVERLAP`. |
| Ports | Edges leave the source through its lower boundary (`y + 8.2`) and enter the target through its upper boundary (`y − 8.2`); reversed for feedback edges. Ports are grouped by the **side** of the node they touch, not by direction — otherwise a reciprocal `A→B` / `B→A` pair puts two stubs on the same x. |
| Attachment | **Every stub starts and ends on the glyph it belongs to.** A boundary port sits within `PORT_X_MAX = 9` of the node centre — never further, because an edge beginning in empty space beside a gene does not read as belonging to it, and at a glance appears to attach to whatever it passes instead. Ports are stored as absolute x but the node can still move under them (`decollide_stubs` cascades whole rows), so `reattach_ports()` pulls them back before the bend pass, respreading a boundary when clamping has put two stubs on one x. |
| End symbols | **The arrowhead or inhibition bar must be visible, and pointed the right way.** Edges are painted *before* nodes, so a symbol placed inside the glyph is simply covered by it. The arriving port therefore stands off by the drawn radius plus `ARROW_GAP` — and that radius is not one number: `glyph_metrics()` accounts for the species-unique node's 1.2× and the phenotype's extra 4. The leaving end draws no symbol and stays tucked under its node, which is both conventional and what stops the drawing growing by twice the difference on every layer. The final leg must also be longer than the 8px symbol (`LANE_MARGIN`, and `ARROW_GAP + SIDE_PORT_GAP` on a side face) or the head reaches back around the corner and reads as a barb pointing sideways. |
| Tapering glyphs | `HORMONE`/`METABOLITE` draw as a diamond and `ENVIRONMENT`/`REGULATORY_RNA` as a triangle, so their boundary narrows to a point. A port fanned out to the side of one arrives level with the apex and several units clear of any ink — an arrow aimed at nothing. Those types get a narrow fan (`PORT_X_MAX_TAPERED = 4`) and send nearly everything out of the side faces instead. |
| Side faces | A boundary is only ~18 px wide, so a node with more hops on one side than fit there sends the outermost ones out of its **left and right faces** instead: the stub starts on the outline at `x ± 8.2`, runs horizontally clear of the glyph, then turns. Which face is not arbitrary — the fan is ordered by where each hop is heading, so the ones reaching left leave leftwards. Side ports are stored as offsets from the node so they travel with it. |
| Routing | **Strictly orthogonal — every segment horizontal or vertical, never diagonal.** Lanes are chosen symbolically (an index, not a y) before the gaps are sized, so the allocator is never forced to double-book one. |
| Channels | Horizontal runs sit in allocated lanes inside the inter-layer gap, `CHANNEL_STEP` apart — **solved per run, not a constant.** It used to be justified as clearing the renderer's 7 px pick threshold, which is not a fixed number of world units at all: the threshold is `7/scale`, so 12 is generous at a fit of 0.9 and not enough at 0.48. It is also the largest single term in the drawing's height — the reference pair spends 39 lane-steps across its 12 gaps, so every unit costs 39 units of height. `solve_channel_step()` spends what pickability needs at the run's own fit and no more. `CHANNEL_STEP_MAX` is a **ceiling, never a target**: letting a poor fit raise the step is a feedback loop pointing the wrong way — wider lanes make the drawing taller, which fits smaller, which demands wider lanes again. |
| Panel height | `PANEL_CANVAS_H` is the panel the whole solver optimises against — band width, label size and lane spacing are all derived from it — and it is **mirrored as `PANEL_H` in the template**, so the two must be changed together or all three derivations go stale. It is set to what a laptop window shows at once: a 1440×900 window has an 813 px viewport and the panel also carries a header and a caption, so 880 made the reader scroll a diagram whose whole point is being taken in at a glance. `resize()` clamps below it again on a shorter window. The drawing is always fitted, so a shorter panel costs zoom, not content — a dense union (90+ nodes, 17 layers) renders its labels around 5 px at the default and wants the maximise button. |
| Corners | Orthogonal bends draw as small arcs, not hard 90° joins. Purely a renderer choice — `arcTo` stays inside the corner, so no leg moves and no audit changes — but hard corners are what make a routed drawing read as a circuit diagram rather than a pathway figure. |
| Difference | This is a comparison document, so **"present in one species only" has to be the loudest thing on the canvas.** It used to be carried by a 0.1 opacity step and a hue shift of about ten units, which is invisible. It is now categorical: a shared edge is quieter, lower-chroma ink; a species-unique edge is full-chroma, thicker, and drawn over a background-coloured casing so it stays legible through a bundle of shared ones. |
| Focus | Hovering a **node** puts its own edges in focus and fades the rest. In a panel carrying 100+ edges this is the only way to read what one gene connects to; before it, hovering a node changed nothing about the edges. Hover also keeps the node's type colour — repainting the glyph white discarded the shape-and-colour encoding at exactly the moment the reader was asking about it — and marks it with a ring instead. |
| Overlap | **No two segments may be coincident.** Coincident ink cannot be separated by zooming, and clicking it returns the wrong citation. `audit_overlaps()` reports the count into `_layout_audit.json` on every run and the guard fails on it (`EDGE-OVERLAP`). Segments that merely come close — mostly the fan into a high-degree node, which no achievable span separates on a 20 px glyph — are accepted and left to zoom and the canvas edge chooser. |
| Bends | **A long edge should read as one column, not a staircase.** Keeping edges apart and keeping them straight pull against each other — the cheapest way to separate two edges is to bend one — so the separation passes run first and `simplify_bends()` then takes back the bends they did not need, proposing one move at a time and keeping it only if the panel audit shows no new coincident ink, no new node crossing and no new crowding. Budget: **≤ 3 bends per edge on average**, and no edge worse than the drawing's genuinely constrained one. Reported as `bends` in `_layout_audit.json`; the guard warns on `EDGE-JAGGED`. A mean near 2 is the floor — an edge between two nodes at different x cannot turn fewer than twice. |
| Node crossings | An edge leg must not run across a glyph it does not connect to; a line ruled through an uninvolved gene reads as an edge touching that gene. `audit_node_hits()` defines this once, so the bend-removal pass and the guard (`EDGE-THROUGH-NODE`) cannot disagree about it. |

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

Eleven section files are pure functions of `_comparison_data.json` and the template palette, so
they are generated rather than written:

| File | Content |
|------|---------|
| `_sec_shared_tests.js` | `SHARED_TESTS` — verbatim from `shared_tests` |
| `_sec_sp1_net_header.html` | scientific name + "N nodes · M edges" |
| `_sec_sp2_net_header.html` | ditto for species 2 |
| `_sec_footer.html` | generated-by byline |
| `_sec_sp_colors.js` | `SP*_HEX` / `SP*_LABEL` constants |
| `_sec_sp_colors_css.html` | matching `:root` custom properties |
| `_sec_intro_networks.html` | preamble for the network-diagram section |
| `_sec_intro_accuracy.html` | preamble for the validation-accuracy section |
| `_sec_intro_differences.html` | preamble for the structural-differences section |
| `_sec_intro_provenance.html` | preamble for the evidence-provenance section |
| `_sec_intro_perturbations.html` | preamble for the perturbation section |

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
write, and Phase 3b renders the markup around it. Provenance is now split: its edge-sources
table is prose-backed, its perturbation tabs remain hand-written.

| Agent | Writes | Kind |
|-------|--------|------|
| Header | `_prose_header.json` | prose only |
| Accuracy | `_prose_accuracy.json` | prose only |
| Perturbations | `_prose_perturbations.json` | prose only |
| DOI | `_prose_dois.json` | recalled citation metadata |
| Differences | `_sec_differences.html` **and** `_prose_rewiring.json` | HTML fragment + prose |
| Provenance | `_prose_edge_sources.json` **and** `_prose_pert_sources.json` | prose only |

**Never write a `_sec_*` file that Phase 2c or 3b generates.** It will be overwritten, and if the
ordering ever changes it would silently disagree with the data it was derived from.

If a fact you want is not in `_comparison_data.json`, the answer is that the fact is not available
for this report — not that you should go and find it somewhere else.

---

## Phase 3b — Prose-backed sections (Python script — no agent)

```bash
python Agent/comparison/render_sections.py --stage prose
```

Renders the six sections whose skeleton is deterministic but which carry a prose insert. Run it
after the Phase 3 agents finish. Missing prose files are a warning, not an error — the section
renders without that sentence, which is what crash recovery needs.

| File | Skeleton from data | Prose from agent |
|------|--------------------|------------------|
| `_sec_accuracy.html` | both accuracy tables, ★ on every method tied for top accuracy | one `.acc-note` per species |
| `_sec_header.html` | eyebrow, `<h1>`, both species stat cards | subtitle + intro paragraph |
| `_sec_perturbations.html` | stat cards, shared-failure box shell, legend, the three-tab group, the shared-table shell and both unique-test tables with their arrows, badges and citation cells | verdict callout, failure head lines + root causes, panel notes |
| `_sec_dois.js` | `SP1_DOIS` / `SP2_DOIS` from edge provenance, plus `sh` (the "Author, year" short form) on every `DOI_META` entry | `DOI_META` author/title/year |
| `_sec_edge_source_rows.html` | *Applies to* + *Evidence source species*, per module | module name, interaction gloss, species gloss, basis |
| `_sec_rewiring.html` | card number, species accent, and each edge as a `<code>` span with its sign's arrow | one title + explanation per group |
| `_sec_provenance.html` | species tabs, per-source-species dropdowns with counts, type key, test tables, citations | one rationale paragraph per source species |

With Phase 2b's canvas, that is **19 of the 20 section files script-generated**. Only
`_sec_differences.html` is hand-written, and it is genuine comparative biology.

### Prose file schemas

```jsonc
// _prose_header.json
{ "subtitle": "A structural and predictive comparison across two tropical tree species",
  "intro": "3–5 sentences. Inline <em>/<strong>/<code> allowed." }

// _prose_accuracy.json  — one note per species, or omit a key for no note
{ "sp1_note": "All three methods converge…", "sp2_note": "ODE and RWR outperform…" }

// _prose_perturbations.json
{ "callout": { "lead": "the one-sentence verdict on the shared tests",
               "body": "2–4 sentences of evidence for it" },
  "failures": { "T007": { "title": "SMXL6/7/8 triple knockout",
                          "expected": "&uarr; branching",
                          "predicted": "Both networks predict &darr;.",
                          "root_cause": "why, and what it would break to fix" } },
  "sp1_note": "note under species 1's unique-test panel",
  "sp2_note": "note under species 2's unique-test panel" }

// _prose_dois.json  — only DOIs you confidently recall; omit the rest,
// they render as blank entries rather than fabrications
{ "10.1104/pp.108.134783": { "au": "Brewer, Dun, Ferguson et al.",
                             "ti": "Strigolactone Acts Downstream of Auxin…",
                             "yr": 2009 } }

// _prose_pert_sources.json — scientific name → why evidence from that organism
// applies here. Plain text, escaped on render (no inline HTML). One key per
// source species in either tab; omitted species render without a description.
{ "Arabidopsis thaliana": "Arabidopsis is the genetic model for angiosperm molecular biology. All branching-pathway genes tested here (MAX1–4, BRC1, SMXL6/7/8, HB21/40/53, NCED3) have confirmed orthologs in mango; KO and OE phenotypes are directionally conserved and reproduced at 96 % ODE accuracy.",
  "Mangifera indica": "Direct in-species evidence — the only tests performed in mango itself." }

// _prose_rewiring.json — one group per biological difference, in the order the
// cards should appear. `edges` are rewiring-event keys ("source||target"); every
// event must be claimed by exactly one group. Card number, species accent and the
// <code> edge list are derived — do not write them.
{ "groups": [
    { "title": "Cytokinin reaches the meristem by different routes",
      "edges": ["Cytokinin||WUS", "ARR_B||WUS"],
      "body": "What the difference means. Inline <em>/<strong> allowed." } ] }

// _prose_edge_sources.json — one entry per pathway module, in the order they
// should appear as rows. `nodes` is the only field the renderer computes from;
// everything else is your prose. Do NOT write an "applies to" field: it is
// derived, and a hand-written one is blocked by APPLIES-TO-MISMATCH.
{ "modules": [
    { "name":  "Strigolactone biosynthesis and perception",
      "nodes": ["D27","CCD7","CCD8","MAX1","LBO","Strigolactone","D14","MAX2","SMXL7"],
      "gloss": "SL biosynthesis: Auxin→D27/CCD7/CCD8→MAX1→LBO→SL; perception: SL→D14→MAX2⊣SMXL7⊣BRC1",
      "species_gloss": { "Arabidopsis thaliana": "max1–max4 mutant series defining the pathway" },
      "basis": "Why this evidence was treated as applicable to the species it is applied to." } ] }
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
| Best-performing row(s) | Append `★` to the label text: `RWR ★`. On a tie for the highest accuracy, **every** tied method is starred | A separate "best?" column or a badge; starring only one of several tied methods |
| Pass / fail / limited result | `<span class="badge badge-pass">Pass</span>` (`badge-fail`, `badge-limit`) | Bare cell text `Pass` / `Fail` |
| Direction of change | `<span class="direction-up">↑</span>` / `direction-dn">↓` / `direction-nc">— no change` | The literal words `increased` / `decreased` / `unchanged` in a cell |
| Correct/incorrect prediction | The same `.badge badge-pass` / `badge-fail` as any other pass/fail cell | A ✓/✗ glyph, colored plain text, or the words `correct`/`incorrect` |
| Species-only badge | `badge-sp1` / `badge-sp2`; shared uses `badge-shared` | An ad hoc color not tied to a species class |
| Species classification in a cell | `<span class="applies applies-sp1\|applies-sp2\|applies-shared">` — bold, in that species' colour, `applies-shared` for "Both" | Plain text, or a tint naming a different species from the word it labels |
| Centered column | `<td class="tc">` | Inline `style="text-align:center"` |
| Numeric alignment | Nothing extra — `table { font-variant-numeric: tabular-nums }` is global | Per-cell `font-variant-numeric` overrides |
| Inline styling | Only for a one-off accent with no existing class (e.g. `style="color:var(--shared)"`) | Repeating a font-size or color a table class already sets |
| Gene / perturbation name | Verbatim, underscores included &mdash; `SMXL6_SMXL7_SMXL8` | Rewriting underscores as spaces; they are identifiers, and one triple-mutant name then reads as three genes |
| Citation | `cite_hover()` &mdash; "Author, year" in the cell, full title + author list + a linked DOI on hover | A bare DOI as the visible text, or a full citation widening the column |

This is a **house style, not a per-report choice**. If a table needs a new kind of cell the
classes above don't cover, add the CSS rule to `comparison_template.html` rather than reaching
for an inline `style=`.

### Citations in test tables

Every test table under *Shared Perturbation Tests & Outcomes* carries a Citation column in one
format, produced by `cite_hover()` (Python, for the server-rendered species tables) and by
`citeOne()` in the template's script (for the shared table, whose rows are built at load).

The visible cell is **"Author, year"** &mdash; `Dun et al., 2011`, `Fletcher &amp; Mader, 2007`,
`Mach, 2015`. That short form is computed **once**, by `short_cite()` in `render_sections.py`, and
carried into `DOI_META` as `sh`. Both renderers read `sh`; neither reimplements the abbreviation
rules. Two implementations of "how do we shorten an author list" drift, and the two halves of one
table then cite the same paper two different ways.

On hover the tooltip adds the title, the full author list, and the DOI as a link to the paper.
Degradation is deliberate and two-stage: an unresolved `DOI_META` entry falls back to the bare DOI
(still linked, since the DOI is always known), and a test with no DOI at all renders an em dash. A
blank entry is a statement that the metadata is unknown &mdash; never a licence to invent a citation.

**A shared test carries two DOIs, `m_d` and `c_d`.** Render one when they match and both,
tinted `cite-sp1` / `cite-sp2`, when they differ. See the merge notes above for why.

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
| Shared-tests panel | `<div class="unique-panel shared">` + `<div class="unique-panel-head shared">` |
| Rewiring card spanning both networks | `<div class="diff-card both-diff">` |

The modifier goes on **both** `.unique-panel` and `.unique-panel-head` — the first gives the card
its species border, the second its tinted header. A panel with the modifier only on the header
reads as a neutral grey card in a document where every other species element is coloured.

**`shared` is a species modifier like `sp1` and `sp2`.** The three test tabs are one family, so
the shared table takes the same `.unique-panel` shell as the two species tables and is headed in
`--shared` — the colour this document already uses for *applies to both*. Anything that belongs
to both networks rather than to one takes that colour: the shared panel, `both-diff` rewiring
cards, `applies-shared` cells, `badge-shared`.

**Species text colour comes from `--sp1-dk` / `--sp2-dk` / `--shared-dk`, never `--sp1` / `--sp2`
/ `--shared`.** The `-dk` tokens are the *ink* role — dark on a light ground, light on a dark one
— and are redeclared in `@media (prefers-color-scheme: dark)`, `:root[data-theme="dark"]` and
`:root[data-theme="light"]`, plus the generated `SP_COLORS_CSS` block and `applyPaletteVars()`.
The base `--sp*` tokens are a single fixed hue meant for borders, canvas accents and fills; used
as text they land around 3–4:1 and dip below 3:1 on some palettes.

Any new dark-ground value has to be added in **all five** places — the two dark CSS blocks, the
`:root[data-theme="light"]` block that restores the light ink, `render_sp_colors_css()` and the
`PALETTES` array feeding `applyPaletteVars()`. Missing the last one is silent: the switcher writes
an inline custom property, which outranks every stylesheet rule.

**The `--shared*` tokens are the exception: they are palette-independent.** `applyPaletteVars()`
sets only `--sp1*` and `--sp2*`, because the two species colours change with the palette while
"both" stays one fixed green. So a new `--shared*` token belongs in the **four stylesheet blocks
only** (`:root`, the `prefers-color-scheme: dark` media query, and both `:root[data-theme=…]`
blocks) and must NOT be added to `PALETTES`. `--shared-lt`, the light ground behind the shared
panel header, was added this way. Declaring a token in only some of the four is the classic
silent failure: it works in whichever theme you happened to test.

### Anything that overflows a table must be `position: fixed`

The citation tooltip taught this the hard way. A `.table-wrap` is `overflow-x: auto`, and per the
CSS spec a non-`visible` value on one axis forces the other to compute to `auto` — so it clips
**vertically** as well. `.unique-panel` is `overflow: hidden` on top of that. An absolutely
positioned popover therefore gets cut off at the table's edge, and **no `z-index` rescues it**: a
stacking order cannot escape an overflow clip. The symptom reads like a stacking bug (a tooltip on
the first row looks like it is hidden behind the panel header), which sends you to the wrong fix.

`.cite-tip` is `position: fixed` and placed by `placeCiteTip()` in the template: above the trigger
when there is room, flipped below when there is not — the first rows of a table never have room —
and clamped to the viewport horizontally so the last column does not run off the right edge. The
listener is delegated from `document`, which is what lets one implementation serve both the
server-rendered species tables and the shared table whose rows are built by script after load.

Two things that will silently break this:

- **A `transform`, `filter`, `perspective`, `will-change` or `contain` on any ancestor.** Each
  makes `position: fixed` resolve against that element instead of the viewport, reinstating the
  clip. Check before adding one to a table container — as of now the only transforms in the
  stylesheet are the fullscreen canvas legend and the provenance disclosure arrow, neither of
  which is an ancestor of a table.
- **Removing the `.cite-tip::before` bridge.** The tooltip holds a clickable DOI, so the pointer
  has to travel into it; the bridge is an `inset: -10px` transparent ring that keeps the hover
  alive across the gap. It is a ring rather than a strip below the tooltip precisely because the
  tooltip flips sides. Visibility is on `:focus-within`, not `:focus`, so tabbing onto the link
  inside does not dismiss it.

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
reversed, the lane count per gap, the drawing's bounds, and the waypoint histogram, which is
usually enough to see what went wrong. It also carries an `overlap` block per panel — coincident
segments (must be zero), crowded-but-separable pairs, and the fit scale the estimate assumed.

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

**Run `python Agent/comparison/fetch_doi_meta.py` first (Phase 3a).** It resolves every DOI in
`doi_union` against Crossref and DataCite, which typically covers 100 % of them with
authoritative metadata — looked up, not remembered. Phase 3b prefers those entries over yours,
so your job is only the remainder: the DOIs the script reports as UNRESOLVED.

For each of those, supply author, title and year **only if you confidently recall the paper**.
A DOI with neither a resolved nor a recalled entry renders as a bare link, which is a correct
statement that the metadata is unknown.

Resolution is also a correctness check, not just coverage: on one run the recalled entry for
`10.1038/nature07271` was the wrong 2008 Nature branching paper, and Crossref corrected it. Omit any DOI you do not recognise — Phase 3b fills it in as a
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

The `★` marks the top of the **Accuracy** column, so where two or three methods share the highest
accuracy each of them is starred — ties are common and a single star would misreport them as a
clear win. `accuracy.best_method` is a different thing: it breaks the tie (accuracy → κ → MCC) to
name one method for the prose and the header stat card. If your note calls one method "best" while
several rows carry a star, say what separates them (usually κ or MCC) rather than ignoring the tie.

Write about what the numbers *mean*: whether the methods agree, whether one is clearly better and
on which metric, whether a high accuracy is undercut by a low MCC. Do not restate the table.

---

### Differences agent (sonnet)

Writes `_sec_differences.html` (the diff-grid, hand-written HTML) and `_prose_rewiring.json`
(the rewiring cards, prose only — the markup is generated in Phase 3b).

Emit the `.diff-grid` with exactly three `.diff-col` children in the order
`sp1-col`, `shared-col`, `sp2-col` — the pinned `1fr 1.563fr 1fr` ratio assumes that shape. Do
not add a fourth column, reorder them, or set `grid-template-columns` inline; see
[Species colouring and pinned layout](#species-colouring-and-pinned-layout). Column widths are
the template's job, not this section's — however long the conserved-node descriptions run.

**Every node must appear in its own column** — all of `shared_nodes` in `shared-col`, all of
`sp1_only_nodes` in `sp1-col`, all of `sp2_only_nodes` in `sp2-col`. The guard enforces this
(`DIFF-NODE-MISSING`), and a node named only in a rewiring card below the grid does not count.

This is the section's whole job. A reader scanning the conserved column cannot tell a node
that was left out for brevity from one the two networks actually disagree on, so partial
coverage does not merely lose detail — it misreports the comparison. "Key hubs only" was the
earlier instruction here and it produced exactly that: a conserved column naming 16 of 46
nodes, in a section whose headline claim is that 46 are shared.

Unique nodes get **one `.diff-item` each** — there are rarely more than a handful and each one
is a substantive finding. Conserved nodes are usually too many to list individually, so group
them into themed `.diff-item` rows — one per pathway module, naming every member in the
`<strong>` and explaining the module's role in the `<span>`. Ten to twelve groups covers a
typical trait. Grouping is a presentation choice; omission is not available.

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
    <!-- themed groups covering EVERY shared node — no node may be omitted -->
    <div class="diff-item">
      <div class="dot dot-shared"></div>
      <div class="dl"><strong>D27, CCD7, CCD8, MAX1, LBO, Strigolactone</strong><span>Strigolactone biosynthesis — the full auxin-inducible route to bioactive SL</span></div>
    </div>
    <div class="diff-item">
      <div class="dot dot-shared"></div>
      <div class="dl"><strong>D14, MAX2, SMXL7, BES1, BRC1</strong><span>SL perception and the branching switch, converging on the master repressor</span></div>
    </div>
    <!-- …one group per pathway module until every shared node is named… -->
  </div>
  <div class="diff-col sp2-col">
    <div class="diff-col-head">{SP2_COMMON}-only nodes</div>
    <!-- one .diff-item per unique node, dot-sp2 bullet — all of them -->
  </div>
</div>

```

**The rewiring cards are not part of this section.** `#sub-rewiring` and its heading are pinned
in the template, and the cards themselves are rendered into the `REWIRING` slot in Phase 3b from
`_prose_rewiring.json`. Do not write `.diff-card` markup into `_sec_differences.html` — it will
sit above the generated cards and duplicate them.

#### Rewiring cards — `_prose_rewiring.json`

One entry per **biological difference**, not per edge. `rewiring_events` in the merge is a list
of individual edges, and several of them usually tell one story: the four edges by which mango
and macadamia each route cytokinin to the meristem are one finding, not four.

```jsonc
{ "groups": [
    { "title": "Cytokinin reaches the meristem by different routes",
      "edges": ["Cytokinin||WUS", "Cytokinin||Axillary_Meristem",
                "ARR_B||WUS", "ARR_B||Axillary_Meristem"],
      "body": "Both networks have cytokinin promoting meristem activity, but model the
               last step at different granularity. …" } ] }
```

You write `title` and `body`. **Everything else is derived** and must not be hand-written:

| Derived | From |
|---------|------|
| Card number | the group's position in the list |
| Species accent | `sp1-diff` / `sp2-diff` if all the group's edges come from one network, `both-diff` if they span both |
| The `<code>` edge list under the body | each event's `s`/`t`, with `&rarr;` or `&#8867;` taken from its sign |

**Every rewiring event must appear in exactly one group** (guard: `REWIRING-UNCOVERED`). An event
in no group is a structural difference the report silently denies; one in two groups is
double-counted against a numbered list. Grouping is your judgement, coverage is arithmetic.

Do not restate an edge in `body` — the code spans below it already list them. Use `body` for what
the difference *means*, and say plainly when it is a modelling-granularity artefact rather than a
biological disagreement, which is common and is the most useful thing the card can tell a reader.

---

### Provenance agent (sonnet)

Writes **two prose files and no HTML**: `_prose_edge_sources.json` (the edge-sources table)
and `_prose_pert_sources.json` (the perturbation-source dropdowns).

**Edge sources** (`#sub-edge-sources`) — **do not write HTML for this table.** Its heading, the
`<table>`, and its four column headings —
`Key interactions / Pathway module | Evidence source species | Applies to | Basis for applicability`
— are pinned skeleton in `comparison_template.html`, identical in every report. You supply
`_prose_edge_sources.json`; Phase 3b renders the rows into the `EDGE_SOURCE_ROWS` slot.

Per module you write `name`, `nodes`, `gloss`, `species_gloss` and `basis`. The renderer derives
the rest.

**`name` is plain text — no HTML entities.** `gloss`, `species_gloss` and `basis` are inserted as
markup and take entities freely, but `name` is escaped on render and then matched back against
this file to derive *Applies to*. An entity there renders as literal `&amp;ndash;` and fails
`APPLIES-TO-MISMATCH`. Write the character itself (`–`, `—`) instead.

**Give species-specific evidence its own module.** A module whose nodes are all shared renders as
*Applies to: Both*, and a species-unique node buried inside such a module disappears into it —
which loses the most informative rows the table has. Every edge into a node that exists in only
one network belongs to that species alone, so those nodes can always be split into a module of
their own, and that module then renders as a species-specific row. `render_sections.py` warns
whenever a `Both` module still contains a species-unique node; treat that warning as a defect to
fix, not as advice. Splitting also exposes the case worth seeing most: a module that *applies to*
one species while its *evidence source species* is a model organism.

Species names in the *Evidence source species* column are set in bold italic automatically
(`.ev-sp`) — do not add markup around them in `species_gloss`, which supplies only the
parenthetical after each name.


| Column | Source |
|--------|--------|
| Key interactions / Pathway module | your `name` in bold (`.mod-name`) over your `gloss` (`.mod-desc`) |
| Evidence source species | **derived** from `doi_species` for the module's edges, ordered by how many edges each species backs; your `species_gloss` supplies each parenthetical |
| Applies to | **derived** — `Both`, or the one species whose edges match. Rendered bold in that species' colour (`applies-sp1` / `applies-sp2` / `applies-shared`), which follows the report's palette switcher. Never write it |
| Basis for applicability | your `basis`, verbatim |

**Edge→module attribution:** an edge belongs to a module when its **target** is one of the
module's `nodes`. Boundary edges therefore attach to the module they feed (`Auxin→D27` counts as
SL biosynthesis). Aim to cover every target node in both networks — the renderer warns about any
edge belonging to no module, and about `nodes` entries present in neither network.

Write `basis` as the actual reasoning for cross-species transfer — orthology, a complementation
result, a direct experiment in that species — and say so plainly when a module is applied on
weaker grounds, or is absent from one network as a coverage gap rather than a biological
difference. That sentence is the point of the section.

**Perturbation sources** (`#sub-pert-sources`) — **do not write HTML for this section either.**
Phase 3b renders the whole thing: the two species tabs, one `<details>` dropdown per **source
species** ordered by test count, the count badge, the fixed perturbation-type key, and the
`ID | Gene / Treatment | Type | Expected | Citation` table. Every value comes from
`_comparison_data.sp{1,2}.perturbations`, whose `sp` field records the organism each test was
actually performed in; citations are built from `_prose_dois.json`.

You supply `_prose_pert_sources.json`: a flat map of **scientific name → one paragraph**,
rendered as the `.sp-rationale` line at the top of that species' dropdown.

Keys must match the `sp` values exactly (`Arabidopsis thaliana`, `Malus domestica`, `Populus`,
`Pisum sativum`, `Oryza sativa`, …) — the renderer warns for any source species you leave out
and renders that dropdown without a description rather than inventing one. Cover every species
that appears in either tab; run Phase 3b once to see the list if you are unsure.

The paragraph answers one question: **why does evidence measured in this organism apply to the
species this network is about?** Name the actual grounds — confirmed orthologs, a
complementation result, a direct measurement in the target species, a conserved mutant
phenotype — and give the accuracy the model reaches on those tests where it is informative. Say
plainly when the transfer rests on weaker grounds, and mark a species that supplies direct
in-species evidence as such: for most networks that is the smallest group and the most
important one.

---

### Perturbations agent (sonnet)

Writes `_prose_perturbations.json` — explanations only.

```json
{
  "callout": {
    "lead": "No shared perturbation produced a different prediction between the two networks.",
    "body": "Despite seven structural differences, all 47 tests that appear in both datasets yield identical ODE predictions in both species models. This indicates the conserved core cascade (SL/BRC1/CK/ABA/GA) is the dominant driver of branching predictions — the species-specific wiring creates distinct physiological nuance without altering the core logic's response to canonical perturbations."
  },
  "failures": {
    "T007": {
      "title": "SMXL6/7/8 triple knockout",
      "expected": "&uarr; branching",
      "predicted": "Both networks predict &darr;.",
      "root_cause": "Topology paradox. SMXL7&rarr;BRC1 is encoded as &ndash;1 (SMXL7 inhibits BRC1). Triple KO removes this inhibition &rarr; BRC1 rises &rarr; outgrowth falls (predicted &darr;). Correcting the sign would break T033 (SL-resistant SMXL7 GOF, expected &uarr;). Framework limitation: this dual role of SMXL7 cannot be resolved within a single signed-edge model."
    },
    "T027": {
      "title": "GR24 treatment on <em>d14</em> receptor mutant",
      "expected": "no change",
      "predicted": "Both networks predict &darr;.",
      "root_cause": "Exogenous SL supply (GR24) cannot be gated by D14 receptor status in FLASH-P v1.0 — the model routes GR24 through D14&rarr;MAX2 regardless of KO status. Framework limitation: requires conditional receptor-gating logic not supported in this pipeline version."
    }
  },
  "sp1_note": "These tests are specific to the mango MADS-box dormancy module.",
  "sp2_note": "These validate macadamia-specific modules: TIE1, PIF4 and SMXL7 overexpression."
}
```

**`callout`** is the reader's takeaway from the whole section, rendered as the `.pert-callout`
strip directly under the stat cards. `lead` is the claim, in one sentence, and gets the shared
colour; `body` is the evidence for it in 2–4 sentences. Read the counts off the merge before
writing it: whether shared predictions agree, what that says about the conserved core versus the
species-specific wiring, and — when divergent tests exist — which edges cause them. Do not
restate the numbers on the cards; say what they mean. A plain string is accepted and renders as
body text with no lead.

**`failures`** is keyed by shared-failure test ID (or gene name), one entry per row of the
`.fail-box`. Each entry answers *what was tested*, *what the models said*, and *why*:

| Field | Content |
|-------|---------|
| `title` | what was perturbed, in words — `SMXL6/7/8 triple knockout`, not `SMXL678` |
| `expected` | the published outcome (`&uarr; branching`, `no change`); omit to fall back to the merge's expected direction |
| `predicted` | what both models said instead — the merge only knows both were wrong, not what they answered |
| `root_cause` | the mechanism, and what fixing it would break; name it a framework limitation when it is one |

A plain string is still accepted for a failure and is treated as `root_cause` alone. Omit any
key you have nothing useful to say about — but a shared failure with no entry renders as a bare
gene name with no explanation, which is the one thing the box exists to avoid.

`sp1_note` / `sp2_note` sit under each species' unique-test panel and say what that set of tests
establishes.

Inline HTML (`<em>`, `<strong>`, `<code>`, entities) is allowed in every field above; it is
inserted unescaped, as in the header intro.

Everything structural is rendered in Phase 3b from the merge: the six `.pert-stat-card` counts,
the `.fail-box` title and row scaffolding, the `.pt-legend` (limited to the perturbation codes
this pair actually uses), the shared-test table shell that `SHARED_TESTS` populates, and both
unique-test tables with their arrows and pass/fail badges.

The three test tables sit in a **`.tab-group` with one tab each** (shared / each species), not
stacked with the two species tables side by side. Side by side each species table gets half the
page for six columns and its gene names wrap; one at a time each spans the full width. This is
the same tab markup as `#sub-pert-sources`, and `switchTab` is scoped to the nearest
`.tab-group`, so the two groups on the page operate independently — but their pane ids must stay
distinct (`tab-shared-tests` / `tab-sp1-tests` / `tab-sp2-tests` versus `tab-sp{1,2}-pert`). The
tab button stays a plain `.tab-btn`; the species tint lives on the `.unique-panel` inside it.

**All three tables use one row format.** The shared table's rows are built by the template's
script rather than rendered here, which is exactly why it drifted from the species tables and had
to be brought back: it once carried a red row tint, bold text on failures, ✓/✗ glyphs, an inline
`Courier New` on the type cell, and gene names with the underscores stripped. A reader switching
tabs is comparing the same kind of result, so two visual languages for it is a defect, not a
style choice. The shared format is now:

| Cell | Rendering |
|------|-----------|
| Gene / perturbation | plain `<td>`, verbatim including underscores |
| Type | `<td><code>` with no inline font |
| Expected / predicted | `direction-up` / `direction-dn` / `direction-nc` arrow |
| Result | `.badge badge-pass` / `badge-fail` &mdash; **not** a ✓/✗ glyph |
| Citation | `cite_hover()` / `citeOne()` &mdash; see *Citations in test tables* |
| Row | no background tint, no bold; a failure is marked by its badge alone |

If you change one of these, change it in both `render_unique_panel()` and the template's
`SHARED_TESTS.forEach` block in the same edit.

---

## Assembly

After Phase 3b has rendered the prose-backed sections, run:
```bash
python Agent/comparison/build_comparison.py <NET1> <NET2>
```

The script:
1. Runs the provenance and style guard, and **stops with exit code 2 if it blocks**.
2. Reads `Agent/comparison/comparison_template.html`.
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
- [ ] No two edge segments are coincident (`EDGE-OVERLAP` clean — check
      `_layout_audit.json` → `overlap.sp1.collinear` / `overlap.sp2.collinear` are both 0)
- [ ] Long edges read as columns, not staircases (`EDGE-JAGGED` clean — check
      `_layout_audit.json` → `bends.mean` is at most 3, and `node_hits` is empty)
- [ ] Every edge visibly starts and ends on its own node (`PORT-OFFSET` clean —
      a polyline end sits either on the top/bottom boundary or on a side face,
      never merely at the right height but off to one side)
- [ ] Every arrowhead and inhibition bar is clear of the node it points at, and
      sits on a final leg longer than the symbol itself

**Tables**
- [ ] Every `<table>` is wrapped in `<div class="table-wrap">`
- [ ] Pass/fail is a `.badge`, direction is an arrow, missing values are an em dash — no bare
      "Pass"/"Fail" text, no raw `increased`/`decreased`, no blank or "N/A" cells
- [ ] Every CSS class used exists in the template stylesheet (`CSS-UNDEFINED-CLASS` clean)
- [ ] No inline `grid-template-columns` / `border-color` (`PINNED-LAYOUT-OVERRIDE` clean)
- [ ] `.diff-grid` renders 1fr / 1.563fr / 1fr regardless of how long its content runs
- [ ] Every conserved and species-unique node is named in its own `.diff-col` (`DIFF-NODE-MISSING`
      clean) — conserved nodes grouped into themed rows, unique nodes one row each
- [ ] Every rewiring event is in exactly one `_prose_rewiring.json` group (`REWIRING-UNCOVERED`
      clean); no `.diff-card` markup was hand-written into `_sec_differences.html`
- [ ] Species-unique stat cards and test panels carry their species tint and border

**Generated sections**
- [ ] Phase 2c and Phase 3b both ran; no agent hand-wrote any file either produces
- [ ] The four `_prose_*.json` files exist (a missing one only warns, but drops its prose)
- [ ] Shared-test arrows render as ↑/↓, not "—" (`UNNORMALISED-DIRECTION` clean)
- [ ] `_prose_dois.json` omits DOIs you could not recall rather than guessing metadata
- [ ] `_prose_pert_sources.json` has a key for every source species in either tab, and each
      paragraph states the actual grounds for transferring that organism's evidence

**Report**
- [ ] `SP1_ONLY` / `SP2_ONLY` and the edge-only sets match the Phase 2 set-diff
- [ ] Accuracy percentages are on the 0–100 scale (not 0–1)
- [ ] All slot markers in the output HTML are replaced (no `PENDING` in a successful run)
- [ ] Output file opens in a browser without JS errors (no undefined variable references)
