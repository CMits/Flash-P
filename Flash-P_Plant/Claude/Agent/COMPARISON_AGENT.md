# COMPARISON AGENT — Cross-Species Network Report

**Purpose:** Fill `networks/comparison_template.html` for any two FLASH-P networks tracking the
same trait, producing a self-contained HTML comparison report identical in style to
`networks/Bud_Outgrowth_comparison_Mango_Macadamia.html`.

**Working directory:** All relative paths below are from the project root
(`Flash-P_Plant/Claude/`).

---

## File layout

```
networks/
  comparison_template.html        ← skeleton (read-only — never edit directly)
  _comparison_work/               ← scratch directory for section files
    _sp1_data.json                ← Phase 1 output: species 1 compact summary
    _sp2_data.json                ← Phase 1 output: species 2 compact summary
    _comparison_data.json         ← Phase 2 output: merged/computed data
    _sec_sp_colors_css.html       ← Phase 3: SP_COLORS_CSS slot
    _sec_header.html              ← Phase 3: HEADER_CONTENT slot
    _sec_sp1_net_header.html      ← Phase 3: SP1_NET_HEADER slot
    _sec_sp2_net_header.html      ← Phase 3: SP2_NET_HEADER slot
    _sec_sp_colors.js             ← Phase 3: SP_COLORS JS slot
    _sec_canvas.js                ← Phase 3: CANVAS_DATA JS slot
    _sec_shared_tests.js          ← Phase 3: SHARED_TESTS_DATA JS slot
    _sec_dois.js                  ← Phase 3: DOI_DATA JS slot
    _sec_accuracy.html            ← Phase 3: ACCURACY slot
    _sec_differences.html         ← Phase 3: DIFFERENCES slot
    _sec_provenance.html          ← Phase 3: PROVENANCE slot
    _sec_perturbations.html       ← Phase 3: PERTURBATIONS slot
    _sec_footer.html              ← Phase 3: FOOTER slot
```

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
python Agent/shared/merge_comparison.py
```

To use a non-default scratch directory:
```bash
python Agent/shared/merge_comparison.py --work-dir networks/_comparison_work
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
  "sp1_unique_tests": [...],
  "sp2_unique_tests": [...],
  "shared_failures": [...],
  "doi_union": ["10.1104/pp.108.134783", ...]
}
```

---

## Phase 3 — Section writing (all agents run in parallel)

Each agent reads ONLY `_comparison_data.json` and writes its section file(s). The files are
substituted verbatim into the template slots by the assembly script.

---

### Header agent (sonnet)

Writes 4 files. All content must be valid HTML fragments (no `<html>`/`<head>`/`<body>` tags).

#### `_sec_sp_colors_css.html`
A `<style>` block setting the species colour CSS custom properties based on the default palette
entry for this species pair. Choose colors that contrast well together. Use the default palette
colors from the template if no preferred colors were provided:

```html
<style>
:root {
  --sp1: #C2600A; --sp1-lt: #FEF3E8; --sp1-dk: #7A3605;
  --sp2: #2775B8; --sp2-lt: #EAF3FC; --sp2-dk: #1A4F88;
}
:root[data-theme="dark"] { --sp1-lt: #2A1A08; --sp2-lt: #0B1E30; }
@media (prefers-color-scheme:dark) {
  :root:not([data-theme="light"]) { --sp1-lt: #2A1A08; --sp2-lt: #0B1E30; }
}
</style>
```

#### `_sec_header.html`
The interior of the `<header>` element. Include:
- `.header-eyebrow`: "FLASH-P Light v1.0-debiasing · Comparative Analysis"
- `<h1>`: "{Trait} Signalling Networks" (replace underscores with spaces)
- `.header-subtitle`: "A structural and predictive comparison across two {species type} species"
- `.intro-section > p`: A 3–5 sentence intro paragraph covering:
  - What the two species are (common + scientific name)
  - Shared regulatory core (how many nodes shared, what axis)
  - Key differences (species-unique nodes, briefly)
  - Overall accuracy in both species
- `.species-strip`: Two `.species-card` divs (class `sp1` / `sp2`) with:
  - `.common`, `.name`, `.stat-row` (nodes, edges, tests, accuracy%)

#### `_sec_sp1_net_header.html` / `_sec_sp2_net_header.html`
Single `<span>` for the scientific name and a `<span class="species-label">` for "N nodes · M edges":
```html
<span>Mangifera indica</span>
<span class="species-label">48 nodes · 75 edges</span>
```

---

### Canvas agent (opus)

Writes 2 JS files. These are substituted into `// SLOT:START:SP_COLORS` and
`// SLOT:START:CANVAS_DATA`. Write only valid JS (no surrounding `<script>` tags).

#### `_sec_sp_colors.js`

Define the color constants that the PALETTES array and ForceGraph renderer use:

```js
const SP1_HEX   = '#C2600A';
const SP1_LT_L  = '#FEF3E8';
const SP1_LT_D  = '#2A1A08';
const SP1_DK    = '#7A3605';
const SP2_HEX   = '#2775B8';
const SP2_LT_L  = '#EAF3FC';
const SP2_LT_D  = '#0B1E30';
const SP2_DK    = '#1A4F88';
const SP1_ACCENT = SP1_HEX;
const SP2_ACCENT = SP2_HEX;
const SP1_LABEL = 'Mango-specific node';
const SP2_LABEL = 'Macadamia-specific node';
```

`SP1_ACCENT` and `SP2_ACCENT` are the border colors for species-unique nodes in the canvas.
`SP1_LABEL` / `SP2_LABEL` are the tooltip strings shown on hover over species-unique nodes.
Use the same hex values as `_sec_sp_colors_css.html`.

#### `_sec_canvas.js`

Define the 6 JS constants (no `const` wrappers for the Sets — they must be redeclaring the stubs):

```js
const SP1_DATA = { "nodes": [...], "edges": [...], "meta": {...} };
const SP2_DATA = { "nodes": [...], "edges": [...], "meta": {...} };
const SP1_ONLY = new Set(['MISVP','MISOC1']);
const SP2_ONLY = new Set(['GA3OX','PIF4','TIE1']);
const SP1_EDGE_ONLY = new Set(['ABA||MISVP', ...]);
const SP2_EDGE_ONLY = new Set(['GA3OX||Gibberellin', ...]);
```

**Node format** (from `network.json`, carry over x,y from original if available):
```json
{"id":"BRC1","ty":"GENE","fn":"BRANCHED1 (TCP18) — master bud repressor","src":false,"x":360.1,"y":377.5}
```

**Edge format:**
```json
{"s":"BRC1","t":"Bud_Outgrowth","x":-1,"id":"E024","bp":[[355.1,385.8],[355.1,601.8]]}
```

**`bp` (bezier polyline):** Array of `[x,y]` waypoints from source node edge to target node
edge. The renderer draws a polyline through these points. **All edges must have a `bp` array.**

#### Layout rules for x,y positions

The canvas space is approximately 130–503 wide, 50–610 tall (based on existing Mango/Macadamia
networks). Follow these rules:

1. **Y assignment by topological depth:**
   - Source nodes (no incoming edges, `src:true`, or ENVIRONMENT type): y ≈ 50–100
   - Phenotype node: y ≈ 600–610
   - Intermediate tiers: evenly spaced between 100 and 590 based on distance from source nodes
     (BFS/topological sort from source nodes to phenotype)

2. **X assignment by biological pathway lane:**
   Use horizontal lanes (spaced across the ~130–503 px range) grouping nodes by their regulatory
   arm. For bud outgrowth networks, the established lanes are:
   - Left (x ≈ 130–200): Cytokinin relay (IPT, CKX, AHK, AHP, ARR_B, ARR_A, PIN1)
   - Centre-left (x ≈ 200–290): Auxin/meristem (CUC2, LAS, STM, WUS, Axillary_Meristem)
   - Centre (x ≈ 270–360): SL cascade (D27, CCD7, CCD8, MAX1, LBO, Strigolactone, D14, MAX2, SMXL7) and sugar (Sucrose, T6P)
   - Centre-right (x ≈ 350–420): BRC1 hub + age/light (SPL, miR156, FHY3, PHYB, BES1, BRC1) and ABA arm (HB21, HB40, HB53, NCED3, ABA)
   - Right (x ≈ 420–503): GA arm (GA20OX, GA3OX, Gibberellin, GID1, DELLA, GA2OX)
   Adapt lanes to the actual nodes present in the network being laid out.

3. **Species-unique nodes:** Place them in the same lane their biology belongs to, near their
   connected neighbors. If they connect mostly to the phenotype, place them at y ≈ 545–560.

4. **`bp` waypoints:** For each edge, derive waypoints as a short orthogonal polyline:
   - Start: the source node position offset 8px in the direction of the edge.
   - Intermediate corners: add a horizontal or vertical waypoint to route around overlapping nodes.
   - End: the target node position offset 8px back from the edge direction.
   - Long-distance edges (y-span > 200px) need at least 4 waypoints to avoid crossing nodes.
   Reference the existing Mango/Macadamia `bp` arrays in `Bud_Outgrowth_comparison_Mango_Macadamia.html`
   as concrete examples of correct waypoint patterns.

5. **For new traits:** If this is not a bud-outgrowth network, derive lane groupings from the
   network's biological pathway structure. Group nodes by their upstream/downstream position and
   functional module (e.g. receptor → second messenger → TF → output).

---

### DOI agent (sonnet)

Writes `_sec_dois.js`. Valid JS only, no `<script>` tags.

For each DOI in `_comparison_data.doi_union`, provide author, title, and year metadata if you
can confidently recall it from training data. Leave a partial entry `{au:'', ti:'', yr:0}` for
DOIs you do not recognise — do not fabricate.

```js
const SP1_DOIS = {
  "Auxin||D27": ["10.1104/pp.108.134783"],
  ...
};
const SP2_DOIS = {
  "Auxin||D27": ["10.1104/pp.108.134783"],
  ...
};
const DOI_META = {
  "10.1104/pp.108.134783": {"au":"Brewer, Dun, Ferguson et al.","ti":"Strigolactone Acts Downstream of Auxin to Regulate Bud Outgrowth in Pea and Arabidopsis","yr":2009},
  ...
};
```

Derive `SP1_DOIS` and `SP2_DOIS` from the edge `d` field in `_comparison_data.sp1.edges` and
`_comparison_data.sp2.edges`. Key is `"source||target"`, value is `["doi"]`.

---

### Accuracy agent (sonnet)

Writes `_sec_accuracy.html`. Valid HTML fragment only.

Two `.acc-card` divs inside `.accuracy-grid`. Use classes `sp1` / `sp2` on `.acc-header`.
Table columns: Method | Accuracy | Correct/Total | κ | MCC | Failures.

```html
<div class="accuracy-grid">
  <div class="acc-card">
    <div class="acc-header sp1">{SP1_COMMON} ({SP1_SCIENTIFIC}) — Validation Results</div>
    <table>
      <thead><tr><th>Method</th><th>Accuracy</th><th>Correct/Total</th><th>κ</th><th>MCC</th><th>Failures</th></tr></thead>
      <tbody>
        <tr><td class="method-col">Algebraic</td><td class="pct sp1-val">96.2%</td><td class="dim">51/53</td><td>0.92</td><td>0.93</td><td class="dim">T052, T027</td></tr>
        <tr><td class="method-col">ODE</td>...</tr>
        <tr><td class="method-col">RWR</td>...</tr>
      </tbody>
    </table>
    <div class="acc-note">Best method: Algebraic. Figures shown are post-refinement (Iteration 1) where applicable.</div>
  </div>
  <div class="acc-card">...</div>
</div>
```

---

### Differences agent (sonnet)

Writes `_sec_differences.html`. Valid HTML fragment only.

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

**Edge sources** (`#sub-edge-sources`): A summary paragraph and a `.source-table` listing
pathway modules (SL cascade, CK relay, ABA arm, GA/DELLA, age pathway, meristem module, etc.)
with columns: Module | SP1 edges | SP2 edges | Shared DOIs | Notes.

**Perturbation sources** (`#sub-pert-sources`): Two tab panes (SP1 / SP2) wrapped in a
`.tab-group`. Each pane contains expandable `<details>` blocks (one per biological module)
with `.sp-test-table` rows showing gene, perturbation type, expected direction, and DOI
citation metadata.

Use the DOI metadata from `_comparison_data.sp1.edges` / `_comparison_data.sp2.edges` (the `d`
field). For citation display use the `DOI_META` structure that will be filled by the DOI agent
— write the HTML using DOI strings, not hardcoded author/year (the JS will populate tooltips).

---

### Perturbations agent (sonnet)

Writes 3 files.

#### `_sec_shared_tests.js`

Defines the `SHARED_TESTS` array. Valid JS only.

```js
const SHARED_TESTS = [
  {"gene":"MAX3_CCD7","m_tid":"T001","c_tid":"T001","m_pred":"increased","c_pred":"increased","exp":"increased","m_ok":true,"c_ok":true,"pt":"ko"},
  ...
];
```

`m_` fields = species 1; `c_` fields = species 2.
Derive from `_comparison_data.shared_tests`.

#### `_sec_perturbations.html`

The body of the perturbation section. Valid HTML fragment only. Include:

1. `.pert-summary` stat cards:
   - Shared tests count (no class)
   - Both correct (class `ok`)
   - Both failures (class `fail`) — with count from `shared_failures`
   - Divergent predictions (class `fail`)
   - SP1-unique tests (class `sp1`)
   - SP2-unique tests (class `sp2`)

2. If `shared_failures` is non-empty, a `.fail-box` with `.fail-box-title` and one `.fail-row`
   per failure listing the test ID and a brief description of what failed.

3. A `.pt-legend` explaining the perturbation type codes (`ko`, `oe`, `trt`, `tko`, `dko`,
   `gof`, `cmb`).

4. A note that the shared test table is populated by JS below.

5. `.unique-tests-grid` with two `.unique-panel` divs (class `sp1`/`sp2`), each containing a
   `.pert-table` with columns: Gene/Perturbation | Type | Expected | Predicted | Correct?

#### `_sec_footer.html`

```html
<div class="footer">
  <p>Generated by FLASH-P Light v1.0-debiasing · Comparative analysis of
    <em>{SP1_SCIENTIFIC}</em> and <em>{SP2_SCIENTIFIC}</em> · {trait} networks ·
    <a href="https://github.com/CMits/FlashP" target="_blank" rel="noopener">FLASH-P pipeline</a>
  </p>
</div>
```

---

## Assembly

After all Phase 3 agents complete, run:
```bash
python Agent/shared/build_comparison.py <NET1> <NET2>
```

The script:
1. Reads `networks/comparison_template.html`.
2. Replaces `<!-- SLOT:START:NAME --> ... <!-- SLOT:END:NAME -->` with `_sec_*.html` content.
3. Replaces `// SLOT:START:NAME ... // SLOT:END:NAME` with `_sec_*.js` content.
4. For any missing section file, leaves a `<!-- SLOT:NAME — PENDING -->` placeholder.
5. Derives output filename from `_sp1_data.json` (phenotype + species slugs).
6. Appends `_v2`, `_v3`, etc. if the output file already exists.
7. Writes to `networks/` and prints the path.

---

## Quality checklist

Before reporting success to the user:

- [ ] Both canvas networks render without blank screens (check `SP1_DATA.nodes.length > 0`)
- [ ] Every node has valid x,y coordinates (no NaN, no 0,0 unless intentional)
- [ ] Every edge has a `bp` array with ≥ 2 waypoints
- [ ] `SP1_ONLY` / `SP2_ONLY` sets match the set-diff computed in Phase 2
- [ ] `SP1_EDGE_ONLY` / `SP2_EDGE_ONLY` sets match the edge set-diff
- [ ] Accuracy percentages are on the 0–100 scale (not 0–1)
- [ ] All slot markers in the output HTML are replaced (no `PENDING` in a successful run)
- [ ] Output file opens in browser without JS errors (no undefined variable references)
