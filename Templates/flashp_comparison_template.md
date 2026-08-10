# FLASH-P Cross-Species Network Comparison — Claude Generation Template

**Purpose.** This template tells Claude exactly how to generate a self-contained HTML comparison
document for any two FLASH-P networks that predict the same phenotype in two different species.
Follow the task pipeline in §0 — do **not** load all source files at once.

---

## 0 · Task-decomposed orchestration

Each task is run as a **fresh subagent** that loads only its required files, writes a partial
output to disk, and terminates. This keeps peak context small. Run tasks **in sequence** — later
tasks consume outputs written by earlier ones.

### Parts directory

Before starting Task 1, create a parts directory alongside the output file:

```
networks/<output_basename>_parts/
```

Example: output = `networks/Bud_Outgrowth_comparison_Mango_Macadamia.html`  
→ parts dir = `networks/Bud_Outgrowth_comparison_Mango_Macadamia_parts/`

Delete the parts directory after Task 6 (assembly) confirms the output file was written.

### Task pipeline

| Task | Subagent reads | Writes to parts dir |
|------|---------------|---------------------|
| 1 — Graph data | `network/network.json` × 2, `network/node_annotations.json` × 2 | `graph_data.js`, `scalars.json` |
| 2 — Shared tests | `data/reconciled_perturbation_dataset.json` × 2 | `shared_tests.js`, `unique_tests.html`, `shared_stats.json` |
| 3 — Accuracy | `validation/accuracy_metrics.json` × 2, `validation/method_comparison.json` × 2, `parts/scalars.json` | `accuracy_section.html` |
| 4 — Structural differences | `network/network.json` × 2, `network/node_annotations.json` × 2, `parts/graph_data.js` | `differences_section.html` |
| 5 — Provenance | `data/perturbation_dataset.json` × 2, `parts/scalars.json` | `provenance_section.html` |
| 6 — Assembly | All 7 parts files (small) | Final HTML |

All paths in the Tasks column are relative to each species' network directory
(`networks/<Slug>/`). Parts-dir paths are relative to the parts directory itself.

---

## 1 · Choosing colors for the two species

Pick two visually distinct, accessible hues — one for SP1 (left panel), one for SP2 (right panel).
Three built-in palette sets are wired into the sidebar:

| Palette | SP1 (main) | SP1 (light) | SP1 (dark text) | SP2 (main) | SP2 (light) | SP2 (dark text) |
|---------|-----------|------------|----------------|-----------|------------|----------------|
| Default | `#C2600A` | `#FEF3E8` / `#2A1A08` dark | `#7A3605` | `#2775B8` | `#EAF3FC` / `#0B1E30` dark | `#1A4F88` |
| Purple & Teal | `#8B3A9B` | `#F5ECF7` / `#200B27` dark | `#5B1F6B` | `#0E9B8A` | `#E4F7F5` / `#082E2A` dark | `#096B5E` |
| Rose & Sage | `#C0284B` | `#FDEEF2` / `#280D15` dark | `#821A32` | `#4E7D56` | `#EAF3EB` / `#152918` dark | `#2D5235` |

Choose any palette. The first palette is always the default selection when the page loads.
Swap all `{{SP1_*}}` and `{{SP2_*}}` color tokens accordingly.

---

## 2 · Task 1 — Graph data

**Load only:** `network/network.json` × 2, `network/node_annotations.json` × 2

Node type key (used verbatim in JS `ty` field):
`GENE`, `HORMONE`, `METABOLITE`, `ENVIRONMENT`, `PROCESS`, `PHENOTYPE`, `REGULATORY_RNA`

### Compute and write `parts/graph_data.js`

Write a JS file containing exactly these eight const declarations (no surrounding `<script>` tags):

```js
const SP1_DATA = {
  "nodes": [
    { "id": "NodeId", "ty": "GENE", "fn": "Full function description", "src": false },
    ...
  ],
  "edges": [
    { "s": "Source", "t": "Target", "x": 1,  "id": "E001" },
    { "s": "Source", "t": "Target", "x": -1, "id": "E002" },
    ...
  ],
  "meta": { "slug": "Phenotype_SP1Common", "phenotype": "Phenotype_Slug",
            "species": "Genus species", "flash_p_version": "light-1.0-debiasing",
            "n_nodes": 48, "n_edges": 75 }
};
const SP2_DATA = { /* same shape */ };

const SP1_ONLY = new Set(['NodeA', 'NodeB']);   // IDs in SP1 but not SP2
const SP2_ONLY = new Set(['NodeC']);

const SP1_EDGE_ONLY = new Set(['NodeA||Phenotype']); // "S||T" strings in SP1 only
const SP2_EDGE_ONLY = new Set(['NodeD||NodeE']);

const SP1_DOIS = { "Source||Target": ["10.xxxx/xxxxx"] }; // from edge `d` field; omit if no DOI
const SP2_DOIS = { /* same shape */ };
```

Rules:
- `src: true` = no incoming edges from inside the network (exogenous input).
- `x: 1` = activation, `x: -1` = inhibition. Do NOT include `bp` field.
- `fn`: use `node_annotations.json` value; fall back to `fn` in `network.json`.
- `SP1_ONLY` / `SP2_ONLY`: node ids present in one `network.json` but absent from the other.
- `SP1_EDGE_ONLY` / `SP2_EDGE_ONLY`: `"S||T"` strings where that edge exists in one network only.

### Compute and write `parts/scalars.json`

All scalar `{{...}}` token values needed throughout the document:

```json
{
  "TRAIT_DISPLAY_NAME":  "Bud Outgrowth",
  "PHENOTYPE_SLUG":      "Bud_Outgrowth",
  "SP1_COMMON_NAME":     "Mango",
  "SP1_SPECIES_NAME":    "Mangifera indica",
  "SP1_SLUG":            "Bud_Outgrowth_Mango",
  "SP1_N_NODES":         48,
  "SP1_N_EDGES":         75,
  "SP2_COMMON_NAME":     "Macadamia",
  "SP2_SPECIES_NAME":    "Macadamia integrifolia",
  "SP2_SLUG":            "Bud_Outgrowth_Macadamia",
  "SP2_N_NODES":         49,
  "SP2_N_EDGES":         85,
  "N_SHARED_NODES":      46,
  "PALETTE0_SP1":        "#C2600A",
  "PALETTE0_SP1_LTL":    "#FEF3E8",
  "PALETTE0_SP1_LTD":    "#2A1A08",
  "PALETTE0_SP1_DK":     "#7A3605",
  "PALETTE0_SP2":        "#2775B8",
  "PALETTE0_SP2_LTL":    "#EAF3FC",
  "PALETTE0_SP2_LTD":    "#0B1E30",
  "PALETTE0_SP2_DK":     "#1A4F88",
  "GENERATION_DATE":     "YYYY-MM-DD"
}
```

Fill `N_SHARED_NODES` by computing the intersection of both node ID sets.
Colour values come from the palette chosen in §1.

---

## 3 · Task 2 — Shared tests

**Load only:** `data/reconciled_perturbation_dataset.json` × 2

### Compute and write `parts/shared_tests.js`

Match tests across both datasets by `g` field (normalise: lowercase, underscores = spaces).
A test is shared if the same gene/treatment name appears in both species' reconciled datasets.

```js
const SHARED_TESTS = [
  {
    gene:   "GeneName",          // human-readable (spaces, original casing)
    m_tid:  "T001",              // test ID in SP1 reconciled dataset
    c_tid:  "T001",              // test ID in SP2 (may differ)
    m_pred: "increased",         // SP1 model prediction — `m` field
    c_pred: "decreased",         // SP2 model prediction
    exp:    "increased",         // expected direction — `ed` field
    m_ok:   true,                // SP1 correct? (`cb` field, or compute m_pred === exp)
    c_ok:   false,               // SP2 correct?
    pt:     "ko"                 // perturbation type — `pt` field
  },
  ...  // sorted alphabetically by gene
];
```

### Compute and write `parts/unique_tests.html`

Write the inner HTML for both unique-test panels (the `tab-sp1` and `tab-sp2` tab panes).
A test is SP1-unique if its gene does not appear in any SP2 reconciled test, and vice versa.

Format — write exactly this structure (no surrounding `<div>` wrapper):
```html
<!--SP1_UNIQUE-->
<tr><td>GeneName</td><td>ko</td><td class="direction-up">↑</td><td class="direction-up">↑</td><td><span class="badge badge-pass">Pass</span></td></tr>
...
<!--SP2_UNIQUE-->
<tr>...</tr>
...
```

### Compute and write `parts/shared_stats.json`

```json
{
  "N_SHARED_TESTS":     42,
  "N_SAME_PREDICTION":  38,
  "N_DIVERGENT":         4,
  "N_SHARED_FAILURES":   2,
  "N_SP1_UNIQUE_TESTS": 15,
  "N_SP2_UNIQUE_TESTS": 20,
  "HAS_SHARED_FAILURES": true,
  "SP1_N_TESTS":        57,
  "SP2_N_TESTS":        62,
  "CALLOUT_HEADLINE":   "Short bold headline.",
  "CALLOUT_BODY":       "One-sentence narrative interpretation."
}
```

`HAS_SHARED_FAILURES`: set `true` if any test fails in both networks — the assembly task uses
this to decide whether to include the shared-failures box.
`SP1_N_TESTS` / `SP2_N_TESTS`: total tests in each reconciled dataset (shared + unique).

---

## 4 · Task 3 — Accuracy section

**Load only:** `validation/accuracy_metrics.json` × 2, `validation/method_comparison.json` × 2,
`parts/scalars.json` (read-only; already written by Task 1)

### Compute and write `parts/accuracy_section.html`

Write the inner content for the accuracy section using these delimiters so assembly can extract
each piece independently:

```html
<!--SP1_ACCURACY_ROWS-->
<tr><td class="method-col">Algebraic ★</td><td><span class="pct sp1-val">97.5%</span></td><td class="dim">52 / 53</td><td>0.88</td><td>0.87</td></tr>
<tr><td class="method-col">ODE</td><td><span class="pct sp1-val">96.2%</span></td><td class="dim">51 / 53</td><td>0.86</td><td>0.85</td></tr>
<tr><td class="method-col">RWR</td><td><span class="pct sp1-val">94.3%</span></td><td class="dim">50 / 53</td><td>0.82</td><td>0.81</td></tr>
<!--END_SP1_ACCURACY_ROWS-->
<!--SP1_ACCURACY_NOTE-->Brief note on failures.<!--END-->
<!--SP1_BEST_ACC-->97.5%<!--END-->
<!--SP2_ACCURACY_ROWS-->
<tr>...</tr>
<!--END_SP2_ACCURACY_ROWS-->
<!--SP2_ACCURACY_NOTE-->Brief note on failures.<!--END-->
<!--SP2_BEST_ACC-->96.8%<!--END-->
<!--INTRO_PARAGRAPH-->4-6 sentence introduction covering: what trait, what species, pipeline version, how networks were built, shared accuracy, conserved core size, key species-specific differences.<!--END-->
```

Rules:
- Add `★` suffix to the method name with the highest accuracy for that species.
- Use `—` for missing MCC values.
- `INTRO_PARAGRAPH`: write the full intro prose here using accuracy and network-size values
  from `scalars.json` and the accuracy files. Assembly injects this into `{{INTRO_PARAGRAPH}}`.

---

## 5 · Task 4 — Structural differences

**Load only:** `network/network.json` × 2, `network/node_annotations.json` × 2,
`parts/graph_data.js` (read as text to know which node/edge IDs are in SP1_ONLY, SP2_ONLY,
SP1_EDGE_ONLY, SP2_EDGE_ONLY — do NOT re-execute the JS)

### Compute and write `parts/differences_section.html`

Use the node/edge sets from `graph_data.js` to identify what differs, then use the node
annotations and edge lists to write biological descriptions.

Write using these delimiters:

```html
<!--DIFF_INTRO-->Both networks share a conserved core of N nodes. X nodes are SP1-specific; Y are SP2-specific.<!--END-->
<!--N_SHARED_NODES-->46<!--END-->
<!--DIFF_GRID-->
<div class="diff-col sp1-col">
  <div class="diff-col-head">{{SP1_COMMON_NAME}} only</div>
  <div class="diff-item"><div class="dot dot-sp1"></div><div class="dl"><strong>NodeName</strong><span>Description.</span></div></div>
  ...
</div>
<div class="diff-col shared-col">
  <div class="diff-col-head">Conserved core (N nodes)</div>
  <div class="diff-item"><div class="dot dot-shared"></div><div class="dl"><strong>Module</strong><span>Description.</span></div></div>
  ...
</div>
<div class="diff-col sp2-col">
  <div class="diff-col-head">{{SP2_COMMON_NAME}} only</div>
  ...
</div>
<!--END_DIFF_GRID-->
<!--DIFF_CARDS-->
<div class="diff-card sp1-diff">
  <div class="diff-card-head"><div class="diff-card-num">1</div><div class="diff-card-title">Short title</div></div>
  <div class="diff-card-body"><strong>SP1:</strong> <code>A → B (+1)</code>.<br><strong>SP2:</strong> <code>A → C → B</code>.</div>
</div>
...
<!--END_DIFF_CARDS-->
```

`{{SP1_COMMON_NAME}}` / `{{SP2_COMMON_NAME}}` in the diff-grid column heads will be replaced by
assembly — write the literal token strings there.

---

## 6 · Task 5 — Provenance

**Load only:** `data/perturbation_dataset.json` × 2, `parts/scalars.json` (read-only)

Group each species' tests by `sp` (evidence species). For each group write a `<details>` block
explaining why that evidence species is applicable to the target species.

### Compute and write `parts/provenance_section.html`

```html
<!--PROVENANCE_INTRO-->4-6 sentence paragraph explaining cross-species evidence transfers.<!--END-->
<!--EDGE_SOURCE_ROWS-->
<tr>
  <td style="font-size:.78rem"><strong>Module name</strong><br><span style="color:var(--fg2)">Key edges</span></td>
  <td style="font-size:.78rem"><em>Source species</em></td>
  <td class="tc"><span style="color:var(--shared);font-weight:600;font-size:.78rem">Both</span></td>
  <td style="font-size:.78rem">Justification for transfer applicability.</td>
</tr>
...
<!--END_EDGE_SOURCE_ROWS-->
<!--PTAB_SP1-->
<details class="sp-details">
  <summary class="sp-summary">
    <span class="sp-summary-left"><span class="sp-arrow">▶</span><em>Evidence species name</em></span>
    <span class="sp-count">N tests</span>
  </summary>
  <div class="sp-body">
    <p class="sp-rationale">Why these results apply to SP1.</p>
    <div class="pt-legend">
      <div class="pt-legend-title">Perturbation type key</div>
      <span class="pt-chip"><span class="pt-code">ko</span><span class="pt-label">Knockout</span></span>
      <span class="pt-chip"><span class="pt-code">oe</span><span class="pt-label">Overexpression</span></span>
      <span class="pt-chip"><span class="pt-code">trt</span><span class="pt-label">Chemical / hormonal treatment</span></span>
      <span class="pt-chip"><span class="pt-code">dko</span><span class="pt-label">Double knockout</span></span>
      <span class="pt-chip"><span class="pt-code">tko</span><span class="pt-label">Triple knockout</span></span>
      <span class="pt-chip"><span class="pt-code">gof</span><span class="pt-label">Gain-of-function</span></span>
      <span class="pt-chip"><span class="pt-code">cmb</span><span class="pt-label">Combination treatment</span></span>
    </div>
    <div class="table-wrap"><table class="sp-test-table">
      <thead><tr><th>ID</th><th>Gene / Treatment</th><th>Type</th><th>Expected</th><th>Citation</th></tr></thead>
      <tbody>
        <tr>
          <td>T001</td><td>GeneName</td><td>ko</td>
          <td class="direction-up">↑</td>
          <td class="sp-cite">
            <em class="sp-cite-title">Paper title</em>
            <span class="sp-cite-meta">Authors · Year</span>
            <a href="https://doi.org/10.xxxx/xxx" target="_blank" rel="noopener" class="sp-cite-doi">doi:10.xxxx/xxx</a>
          </td>
        </tr>
      </tbody>
    </table></div>
  </div>
</details>
...
<!--END_PTAB_SP1-->
<!--PTAB_SP2-->
...
<!--END_PTAB_SP2-->
```

For the `EDGE_SOURCE_ROWS` block: group the network edges by their evidence source species
(infer from the DOI provenance and biological knowledge of where each pathway was established).
Use `scalars.json` for the SP1/SP2 common names wherever needed.

---

## 7 · Task 6 — Assembly

**Load only:** the 7 parts files (all small):
`graph_data.js`, `scalars.json`, `shared_tests.js`, `unique_tests.html`, `shared_stats.json`,
`accuracy_section.html`, `differences_section.html`, `provenance_section.html`

Do **not** reload any of the original network or perturbation JSON files.

### Assembly procedure

Start from the HTML scaffold in **§9** of this file. Apply these substitutions in order:

**1. Scalar token replacement** — replace every `{{TOKEN}}` using `scalars.json` values.
Also replace `{{SP1_N_TESTS}}` and `{{SP2_N_TESTS}}` from `shared_stats.json`.
Also replace `{{N_SHARED_TESTS}}`, `{{N_SAME_PREDICTION}}`, `{{N_DIVERGENT}}`,
`{{N_SHARED_FAILURES}}`, `{{N_SP1_UNIQUE_TESTS}}`, `{{N_SP2_UNIQUE_TESTS}}`,
`{{CALLOUT_HEADLINE}}`, `{{CALLOUT_BODY}}` from `shared_stats.json`.
Replace `{{SP1_ACCURACY}}` and `{{SP2_ACCURACY}}` with the `SP1_BEST_ACC` / `SP2_BEST_ACC`
values extracted from `accuracy_section.html`.

**2. JS data block** — replace the placeholder comment block:
```
  const SP1_DATA = {
    "nodes": [
    /* FILL IN from SP1 network.json — all nodes */
  ],
  ...
  const SP2_DOIS = {
  /* FILL IN */
};
```
with the full content of `graph_data.js`.

**3. SHARED_TESTS block** — replace:
```
const SHARED_TESTS = [
  /* FILL IN — sorted alphabetically by gene field */
];
```
with the full content of `shared_tests.js`.

**4. Accuracy table bodies** — replace SP1 `<tbody>` comment placeholder with rows between
`<!--SP1_ACCURACY_ROWS-->` and `<!--END_SP1_ACCURACY_ROWS-->` from `accuracy_section.html`.
Replace SP2 `<tbody>` comment placeholder likewise. Replace the two `.acc-note` div contents
with `SP1_ACCURACY_NOTE` / `SP2_ACCURACY_NOTE`. Replace `{{INTRO_PARAGRAPH}}` with
`INTRO_PARAGRAPH` from `accuracy_section.html`.

**5. Structural differences** — replace `{{DIFF_INTRO}}` with `DIFF_INTRO` from
`differences_section.html`. Replace `{{N_SHARED_NODES}}` with `N_SHARED_NODES`.
Replace the diff-grid `<!-- FILL IN: ... -->` comment blocks with `DIFF_GRID` content.
Replace the diff-cards `<!-- FILL IN: ... -->` comment block with `DIFF_CARDS` content.

**6. Provenance** — replace `{{PROVENANCE_INTRO}}` with `PROVENANCE_INTRO`.
Replace the edge-source `<tbody>` comment placeholder with `EDGE_SOURCE_ROWS`.
Replace the `<!-- FILL IN: ... -->` inside `#ptab-sp1` with `PTAB_SP1` content.
Replace the `<!-- FILL IN: ... -->` inside `#ptab-sp2` with `PTAB_SP2` content.

**7. Unique tests** — replace the SP1 unique tbody comment placeholder with rows between
`<!--SP1_UNIQUE-->` and `<!--SP2_UNIQUE-->` in `unique_tests.html`. Replace the SP2 unique
tbody comment placeholder with rows after `<!--SP2_UNIQUE-->`.

**8. Shared failures box** — if `HAS_SHARED_FAILURES` is `false` in `shared_stats.json`,
remove the entire `.fail-box` div. Otherwise fill in the failure rows from the shared tests
where `m_ok === false && c_ok === false`.

**9. Verify** — grep the assembled HTML for any remaining `{{` to catch unreplaced tokens.
Fix any found before writing the file.

**10. Write** the final HTML to `networks/<output_filename>`. Then delete the parts directory.

---

## 8 · The HTML template scaffold

Copy every line below exactly. Replace all `{{...}}` tokens with the real values.
CSS and JavaScript are verbatim from the validated reference implementation — do not alter them
except where explicitly indicated by `/* EDIT: ... */` comments.

```html
<title>FLASH-P · {{TRAIT_DISPLAY_NAME}} Network Comparison</title>
<style>
/* ── Tokens ─────────────────────────────────────── */
:root {
  --bg:        #F4F1EB;
  --bg2:       #FFFFFF;
  --fg:        #1B2A1F;
  --fg2:       #536659;
  --border:    #C8D5CC;
  --sp1:       {{SP1_MAIN_COLOR}};      /* EDIT: SP1 main color, e.g. #C2600A */
  --sp1-lt:    {{SP1_LT_COLOR_LIGHT}};  /* EDIT: SP1 light bg, light mode, e.g. #FEF3E8 */
  --sp1-dk:    {{SP1_DK_COLOR}};        /* EDIT: SP1 dark text, e.g. #7A3605 */
  --sp2:       {{SP2_MAIN_COLOR}};      /* EDIT: SP2 main color, e.g. #2775B8 */
  --sp2-lt:    {{SP2_LT_COLOR_LIGHT}};  /* EDIT: SP2 light bg, light mode, e.g. #EAF3FC */
  --sp2-dk:    {{SP2_DK_COLOR}};        /* EDIT: SP2 dark text, e.g. #1A4F88 */
  --shared:    #2B6E47;
  --fail:      #B01C1C;
  --pass:      #1E7A3F;
  --shadow:    rgba(27,42,31,.08);
  --r:         6px;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0D1910; --bg2: #162219; --fg: #DEE8E1; --fg2: #8FA896;
    --border: #253C2D; --shadow: rgba(0,0,0,.35);
    --sp1-lt: {{SP1_LT_COLOR_DARK}};   /* EDIT: SP1 light bg dark-mode version */
    --sp2-lt: {{SP2_LT_COLOR_DARK}};   /* EDIT: SP2 light bg dark-mode version */
  }
}
:root[data-theme="light"] {
  --bg:#F4F1EB; --bg2:#FFFFFF; --fg:#1B2A1F; --fg2:#536659;
  --border:#C8D5CC; --shadow:rgba(27,42,31,.08);
  --sp1-lt:{{SP1_LT_COLOR_LIGHT}}; --sp2-lt:{{SP2_LT_COLOR_LIGHT}};
}
:root[data-theme="dark"] {
  --bg:#0D1910; --bg2:#162219; --fg:#DEE8E1; --fg2:#8FA896;
  --border:#253C2D; --shadow:rgba(0,0,0,.35);
  --sp1-lt:{{SP1_LT_COLOR_DARK}}; --sp2-lt:{{SP2_LT_COLOR_DARK}};
}

/* ── Reset & base ───────────────────────────────── */
*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
html { scroll-behavior: smooth; }
body {
  font-family: 'Helvetica Neue', Arial, sans-serif;
  font-size: 15px; line-height: 1.6;
  background: var(--bg); color: var(--fg);
  -webkit-font-smoothing: antialiased;
}
h1,h2,h3,h4 { font-family: Georgia, 'Times New Roman', serif; font-weight: normal; text-wrap: balance; }
h1 { font-size: clamp(1.6rem, 3vw, 2.4rem); letter-spacing: -.02em; }
h2 { font-size: 1.3rem; letter-spacing: -.01em; color: var(--fg); margin-bottom: .6em; }
h3 { font-size: 1rem; font-weight: bold; font-family: inherit; }
p  { max-width: 68ch; }
a  { color: var(--shared); }

/* ── Layout ─────────────────────────────────────── */
.page { max-width: 1120px; margin: 0 auto; padding: 0 24px 80px; }
section { margin-top: 52px; padding-top: 36px; border-top: 1px solid var(--border); }
#sec-networks { border-top: none; padding-top: 0; }

/* ── Header ─────────────────────────────────────── */
.header { padding: 44px 0 36px; border-bottom: 1px solid var(--border); }
.header-eyebrow { font-size: .75rem; letter-spacing: .12em; text-transform: uppercase; color: var(--fg2); margin-bottom: .6em; }
.header-subtitle { color: var(--fg2); font-size: .95rem; margin-top: .5em; font-style: italic; font-family: Georgia, serif; }
.species-strip { display: flex; gap: 16px; margin-top: 24px; flex-wrap: wrap; }
.species-card { flex: 1; min-width: 220px; padding: 14px 18px; border-radius: var(--r); border: 1px solid var(--border); }
.species-card.sp1 { background: var(--sp1-lt); border-color: var(--sp1); }
.species-card.sp2 { background: var(--sp2-lt); border-color: var(--sp2); }
.species-card .name { font-family: Georgia, serif; font-size: 1.05rem; font-style: italic; margin-bottom: 6px; }
.species-card.sp1 .name { color: var(--sp1-dk); }
.species-card.sp2 .name { color: var(--sp2-dk); }
.species-card .common { font-size: .8rem; color: var(--fg2); text-transform: uppercase; letter-spacing: .08em; margin-bottom: 10px; }
.stat-row { display: flex; gap: 20px; }
.stat { text-align: center; }
.stat-n { font-size: 1.5rem; font-variant-numeric: tabular-nums; font-weight: bold; line-height: 1; }
.stat-l { font-size: .7rem; color: var(--fg2); text-transform: uppercase; letter-spacing: .06em; margin-top: 2px; }
.species-card.sp1 .stat-n { color: var(--sp1); }
.species-card.sp2 .stat-n { color: var(--sp2); }
.theme-btn {
  position: fixed; top: 14px; right: 20px;
  background: var(--bg2); border: 1px solid var(--border);
  color: var(--fg2); font-size: .8rem; padding: 5px 10px;
  border-radius: 20px; cursor: pointer; z-index: 100; font-family: inherit;
}

/* ── Network canvases ───────────────────────────── */
.network-pair { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
@media (max-width: 700px) { .network-pair { grid-template-columns: 1fr; } }
.net-panel { border: 1px solid var(--border); border-radius: var(--r); background: var(--bg2); overflow: hidden; box-shadow: 0 2px 8px var(--shadow); }
.net-header { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; border-bottom: 1px solid var(--border); font-size: .8rem; font-weight: bold; letter-spacing: .03em; text-transform: uppercase; }
.net-header.sp1 { background: var(--sp1-lt); color: var(--sp1-dk); border-color: var(--sp1); }
.net-header.sp2 { background: var(--sp2-lt); color: var(--sp2-dk); border-color: var(--sp2); }
.net-header .species-label { font-style: italic; font-weight: normal; font-size: .75rem; }
.net-canvas-wrap { position: relative; background: var(--bg2); }
canvas { display: block; width: 100%; cursor: default; }
.zoom-ctrls { position: absolute; top: 8px; right: 8px; display: flex; flex-direction: column; gap: 3px; z-index: 10; }
.zoom-btn { width: 26px; height: 26px; background: var(--bg); border: 1px solid var(--border); border-radius: 4px; cursor: pointer; font-size: .9rem; line-height: 1; color: var(--fg); display: flex; align-items: center; justify-content: center; opacity: .75; transition: opacity .1s; }
.zoom-btn:hover { opacity: 1; background: var(--fg); color: var(--bg); }
.net-canvas-wrap:fullscreen, .net-canvas-wrap:-webkit-full-screen { width: 100vw !important; height: 100vh !important; border-radius: 0 !important; border: none !important; }
.net-canvas-wrap:fullscreen canvas, .net-canvas-wrap:-webkit-full-screen canvas { height: 100vh !important; }
.edge-tip { position: absolute; display: none; z-index: 20; background: var(--bg); border: 1px solid var(--border); border-radius: var(--r); padding: 10px 30px 10px 12px; max-width: 320px; box-shadow: 0 4px 18px rgba(0,0,0,.18); font-size: .78rem; line-height: 1.5; pointer-events: auto; }
.edge-tip.visible { display: block; }
.ett-hdr { font-weight: 600; margin-bottom: 6px; line-height: 1.4; }
.ett-sign.act { color: rgba(44,127,184,1); }
.ett-sign.inh { color: rgba(215,48,31,1); }
.ett-doi-link { color: #4A90E2; word-break: break-all; display: block; }
.ett-ref { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); }
.ett-ref-title { font-style: italic; line-height: 1.4; margin-bottom: 3px; }
.ett-ref-meta { font-size: .72rem; color: var(--fg2); margin-bottom: 3px; }
.ett-doi-link:hover { text-decoration: underline; }
.ett-unique { font-size: .72rem; font-weight: 600; margin-bottom: 6px; }
.ett-unique.sp1 { color: var(--sp1); }
.ett-unique.sp2 { color: var(--sp2); }
.ett-close { position: absolute; top: 6px; right: 6px; background: none; border: none; cursor: pointer; color: var(--fg2); font-size: .72rem; padding: 2px 5px; line-height: 1; }
.canvas-hint { font-size: .7rem; color: var(--fg2); text-align: center; padding: 4px 0; }
.node-tooltip { position: absolute; pointer-events: none; background: var(--bg2); border: 1px solid var(--border); border-radius: var(--r); padding: 9px 13px; font-size: .78rem; max-width: 220px; z-index: 10; box-shadow: 0 4px 14px var(--shadow); opacity: 0; transition: opacity .15s; }
.node-tooltip.visible { opacity: 1; }
.node-tooltip .tt-name { font-weight: bold; margin-bottom: 4px; }
.node-tooltip .tt-badge { display: inline-block; font-size: .68rem; padding: 1px 6px; border-radius: 3px; background: var(--border); text-transform: uppercase; letter-spacing: .05em; margin-bottom: 5px; }
.node-tooltip .tt-fn { color: var(--fg2); line-height: 1.45; }
.node-tooltip .tt-only { font-size: .7rem; font-weight: bold; margin-top: 5px; padding-top: 4px; border-top: 1px solid var(--border); }
.node-tooltip .tt-only.sp1 { color: var(--sp1); }
.node-tooltip .tt-only.sp2 { color: var(--sp2); }
.legend { display: flex; flex-wrap: wrap; gap: 10px 20px; margin-top: 12px; font-size: .75rem; color: var(--fg2); }
.legend-item { display: flex; align-items: center; gap: 6px; }
.legend-shape { width: 14px; height: 14px; flex-shrink: 0; }
.net-caption { font-size: .73rem; color: var(--fg2); margin-top: 8px; text-align: center; }

/* ── Tables ─────────────────────────────────────── */
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: .85rem; font-variant-numeric: tabular-nums; }
th { text-align: left; font-weight: bold; font-size: .73rem; text-transform: uppercase; letter-spacing: .07em; color: var(--fg2); padding: 7px 12px; border-bottom: 2px solid var(--border); white-space: nowrap; }
td { padding: 7px 12px; border-bottom: 1px solid var(--border); vertical-align: middle; }
tr:last-child td { border-bottom: none; }
tr:hover td { background: rgba(43,110,71,.04); }
.badge { display: inline-block; font-size: .68rem; font-weight: bold; padding: 2px 7px; border-radius: 3px; letter-spacing: .03em; white-space: nowrap; }
.badge-pass  { background: #D4F0DF; color: #154E2A; }
.badge-fail  { background: #FDE8E8; color: #7A1010; }
.badge-sp1   { background: var(--sp1-lt); color: var(--sp1-dk); border: 1px solid var(--sp1); }
.badge-sp2   { background: var(--sp2-lt); color: var(--sp2-dk); border: 1px solid var(--sp2); }
.badge-shared{ background: #DFF0E8; color: #1A5430; border: 1px solid #8ECAA8; }
.pct { font-weight: bold; font-size: .95em; }
.sp1-val { color: var(--sp1-dk); }
.sp2-val { color: var(--sp2-dk); }
.dim { color: var(--fg2); font-size: .8em; }
.method-col { font-style: italic; }

/* ── Accuracy ───────────────────────────────────── */
.accuracy-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
@media (max-width: 640px) { .accuracy-grid { grid-template-columns: 1fr; } }
.acc-card { border: 1px solid var(--border); border-radius: var(--r); background: var(--bg2); overflow: hidden; box-shadow: 0 1px 4px var(--shadow); }
.acc-header { padding: 10px 14px; font-weight: bold; font-size: .8rem; text-transform: uppercase; letter-spacing: .05em; border-bottom: 1px solid var(--border); }
.acc-header.sp1 { background: var(--sp1-lt); color: var(--sp1-dk); }
.acc-header.sp2 { background: var(--sp2-lt); color: var(--sp2-dk); }
.acc-card table { font-size: .82rem; }
.acc-card th { font-size: .68rem; }
.acc-note { font-size: .73rem; color: var(--fg2); padding: 8px 12px; border-top: 1px solid var(--border); font-style: italic; }

/* ── Differences ─────────────────────────────────── */
.diff-grid { display: grid; grid-template-columns: 1fr auto 1fr; gap: 0; margin-top: 16px; border: 1px solid var(--border); border-radius: var(--r); overflow: hidden; box-shadow: 0 1px 4px var(--shadow); }
.diff-col { padding: 16px; background: var(--bg2); }
.diff-col.sp1-col { background: var(--sp1-lt); }
.diff-col.sp2-col { background: var(--sp2-lt); }
.diff-col.shared-col { background: var(--bg2); border-left: 1px solid var(--border); border-right: 1px solid var(--border); padding: 16px 20px; }
.diff-col-head { font-size: .72rem; text-transform: uppercase; letter-spacing: .1em; font-weight: bold; margin-bottom: 12px; }
.diff-col.sp1-col    .diff-col-head { color: var(--sp1-dk); }
.diff-col.sp2-col    .diff-col-head { color: var(--sp2-dk); }
.diff-col.shared-col .diff-col-head { color: var(--shared); }
.diff-item { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 10px; font-size: .82rem; }
.diff-item:last-child { margin-bottom: 0; }
.diff-item .dot { width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; margin-top: 5px; }
.dot-sp1    { background: var(--sp1); }
.dot-sp2    { background: var(--sp2); }
.dot-shared { background: var(--shared); }
.diff-item .dl { line-height: 1.4; }
.diff-item .dl strong { display: block; font-size: .8rem; }
.diff-item .dl span { color: var(--fg2); font-size: .75rem; }
.diff-cards { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 20px; }
@media (max-width: 640px) { .diff-cards { grid-template-columns: 1fr; } }
.diff-card { background: var(--bg2); border: 1px solid var(--border); border-radius: var(--r); padding: 14px 16px; box-shadow: 0 1px 4px var(--shadow); }
.diff-card-head { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.diff-card-num { font-family: Georgia, serif; font-size: 1.3rem; color: var(--border); font-weight: bold; line-height: 1; flex-shrink: 0; }
.diff-card-title { font-weight: bold; font-size: .87rem; }
.diff-card-body { font-size: .8rem; color: var(--fg2); line-height: 1.55; }
.diff-card-body code { font-family: 'Courier New', monospace; font-size: .8em; background: var(--bg); padding: 1px 5px; border-radius: 3px; color: var(--fg); }
.diff-card.sp1-diff { border-left: 3px solid var(--sp1); }
.diff-card.sp2-diff { border-left: 3px solid var(--sp2); }

/* ── Perturbation ───────────────────────────────── */
.pert-summary { display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 20px; }
.pert-stat-card { flex: 1; min-width: 140px; background: var(--bg2); border: 1px solid var(--border); border-radius: var(--r); padding: 14px 16px; text-align: center; box-shadow: 0 1px 4px var(--shadow); }
.pert-stat-card .n { font-size: 2rem; font-weight: bold; font-variant-numeric: tabular-nums; line-height: 1; }
.pert-stat-card .l { font-size: .72rem; text-transform: uppercase; letter-spacing: .07em; color: var(--fg2); margin-top: 4px; }
.pert-stat-card.ok .n { color: var(--pass); }
.pert-stat-card.fail .n { color: var(--fail); }
.pert-stat-card.sp1 .n { color: var(--sp1); }
.pert-stat-card.sp2 .n { color: var(--sp2); }
.pert-callout { background: var(--bg2); border: 1px solid var(--border); border-radius: var(--r); padding: 14px 16px; margin-bottom: 16px; border-left: 3px solid var(--shared); font-size: .85rem; }
.pert-callout strong { color: var(--shared); }
.fail-box { background: #FDF4F4; border: 1px solid #E8CACA; border-radius: var(--r); padding: 14px 16px; margin-bottom: 20px; }
:root[data-theme="dark"] .fail-box { background: #200D0D; border-color: #5A1A1A; }
.fail-box-title { font-weight: bold; color: var(--fail); font-size: .85rem; margin-bottom: 8px; }
.fail-row { display: flex; gap: 12px; margin-bottom: 10px; font-size: .82rem; align-items: flex-start; }
.fail-row:last-child { margin-bottom: 0; }
.fail-id { font-weight: bold; color: var(--fail); flex-shrink: 0; }
.tabs { display: flex; gap: 4px; margin-bottom: 12px; flex-wrap: wrap; }
.tab-btn { padding: 6px 14px; border-radius: 4px; cursor: pointer; font-size: .8rem; border: 1px solid var(--border); background: var(--bg2); color: var(--fg2); font-family: inherit; }
.tab-btn.active { background: var(--fg); color: var(--bg); border-color: var(--fg); }
.tab-pane { display: none; }
.tab-pane.active { display: block; }
.pert-table th, .pert-table td { padding: 6px 10px; font-size: .78rem; }
.pt-legend { display: flex; flex-wrap: wrap; gap: 6px 12px; margin-bottom: 12px; font-size: .75rem; }
.pt-legend-title { width: 100%; font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--fg2); margin-bottom: 2px; }
.pt-chip { display: inline-flex; align-items: center; gap: 5px; background: var(--bg); border: 1px solid var(--border); border-radius: 4px; padding: 2px 8px; white-space: nowrap; }
.pt-code { font-family: 'Courier New', monospace; font-size: .75em; font-weight: bold; color: var(--fg); }
.pt-label { color: var(--fg2); }
.direction-up { color: #1A6E38; font-weight: bold; }
.direction-dn { color: #B01C1C; font-weight: bold; }
.direction-nc { color: var(--fg2); }
.match-y { color: var(--pass); }
.match-n { color: var(--fail); font-weight: bold; }
.unique-tests-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-top: 16px; }
@media (max-width: 640px) { .unique-tests-grid { grid-template-columns: 1fr; } }
.unique-panel { border: 1px solid var(--border); border-radius: var(--r); overflow: hidden; background: var(--bg2); }
.unique-panel-head { padding: 9px 13px; font-size: .75rem; font-weight: bold; text-transform: uppercase; letter-spacing: .06em; border-bottom: 1px solid var(--border); }
.unique-panel-head.sp1 { background: var(--sp1-lt); color: var(--sp1-dk); }
.unique-panel-head.sp2 { background: var(--sp2-lt); color: var(--sp2-dk); }

/* ── Evidence provenance ────────────────────────── */
.subsec-head { font-size: 1.05rem; margin: 8px 0 8px; border-left: 3px solid var(--shared); padding-left: 10px; }
.source-table { border-collapse: collapse; font-size: .8rem; width: 100%; }
.source-table th, .source-table td { padding: 8px 10px; border: 1px solid var(--border); vertical-align: top; }
.source-table th { background: var(--bg2); font-weight: 600; text-transform: uppercase; font-size: .72rem; letter-spacing: .06em; white-space: nowrap; }
.source-table .tc { text-align: center; }
.sp-details { border: 1px solid var(--border); border-radius: var(--r); margin-bottom: 8px; overflow: hidden; }
.sp-summary { display: flex; justify-content: space-between; align-items: center; padding: 10px 14px; cursor: pointer; background: var(--bg2); font-size: .85rem; list-style: none; user-select: none; gap: 8px; }
.sp-summary::-webkit-details-marker { display: none; }
.sp-summary-left { display: flex; align-items: center; gap: 6px; }
.sp-arrow { font-size: .65em; color: var(--fg2); transition: transform .15s; display: inline-block; }
details[open] .sp-arrow { transform: rotate(90deg); }
.sp-count { background: var(--fg); color: var(--bg); border-radius: 12px; padding: 1px 9px; font-size: .72rem; font-variant-numeric: tabular-nums; flex-shrink: 0; }
.sp-body { padding: 12px 14px; }
.sp-rationale { font-size: .82rem; line-height: 1.65; margin: 0 0 12px; color: var(--fg2); }
.sp-test-table { border-collapse: collapse; font-size: .78rem; width: 100%; }
.sp-test-table th, .sp-test-table td { padding: 5px 9px; border: 1px solid var(--border); }
.sp-cite { min-width: 220px; max-width: 320px; vertical-align: top; }
.sp-cite-title { display: block; font-style: italic; line-height: 1.4; margin-bottom: 3px; color: var(--fg); }
.sp-cite-meta { display: block; font-size: .72rem; color: var(--fg2); margin-bottom: 3px; }
.sp-cite-doi { display: block; font-size: .68rem; color: #4A90E2; word-break: break-all; }
.sp-cite-doi:hover { text-decoration: underline; }
.sp-test-table th { background: var(--bg2); font-size: .72rem; text-transform: uppercase; letter-spacing: .05em; white-space: nowrap; }

/* ── Floating TOC sidebar ──────────────────────── */
.toc-sidebar { position: fixed; left: 0; top: 24px; z-index: 200; display: flex; flex-direction: row; align-items: flex-start; }
.toc-tab { background: var(--bg2); border: 1px solid var(--border); border-left: none; border-radius: 0 var(--r) var(--r) 0; writing-mode: vertical-lr; font-size: .65rem; font-weight: bold; letter-spacing: .12em; text-transform: uppercase; color: var(--fg2); display: flex; align-items: center; justify-content: center; padding: 16px 7px; box-shadow: 2px 0 8px var(--shadow); user-select: none; flex-shrink: 0; cursor: default; }
.toc-panel { max-width: 0; overflow: hidden; opacity: 0; transition: max-width .22s ease, opacity .18s ease; background: var(--bg2); border: 1px solid var(--border); border-left: none; border-radius: 0 var(--r) var(--r) 0; box-shadow: 4px 0 14px var(--shadow); }
.toc-sidebar:hover .toc-panel { max-width: 300px; opacity: 1; }
.toc-panel-inner { padding: 16px 20px; white-space: nowrap; }
.toc-title { font-size: .7rem; text-transform: uppercase; letter-spacing: .12em; color: var(--fg2); margin-bottom: 10px; font-weight: bold; }
.toc-sidebar ol { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 6px; }
.toc-sidebar li { font-size: .85rem; }
.toc-sidebar a { color: var(--fg); text-decoration: none; }
.toc-sidebar a:hover { color: var(--shared); text-decoration: underline; }
.toc-palette-section { margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }
.toc-sidebar .toc-sub { margin-top: 4px; padding-left: 14px; display: flex; flex-direction: column; gap: 3px; list-style: none; }
.toc-sub li { font-size: .78rem; }
.toc-sub a { color: var(--fg2); }
.toc-sub a:hover { color: var(--shared); text-decoration: underline; }
.toc-palette-label { font-size: .62rem; text-transform: uppercase; letter-spacing: .1em; color: var(--fg2); margin-bottom: 6px; }
.toc-palette-opts { display: flex; flex-direction: column; gap: 4px; }
.toc-palette-btn { display: flex; align-items: center; gap: 8px; background: none; border: 1px solid transparent; border-radius: 4px; padding: 4px 6px; cursor: pointer; font-family: inherit; font-size: .78rem; color: var(--fg); width: 100%; text-align: left; transition: background .12s; }
.toc-palette-btn:hover { background: var(--bg); }
.toc-palette-btn.active { border-color: var(--border); background: var(--bg); }
.toc-swatches { display: flex; gap: 3px; flex-shrink: 0; }
.toc-swatch { width: 11px; height: 11px; border-radius: 50%; border: 1px solid rgba(0,0,0,0.15); flex-shrink: 0; }
.intro-section { margin-top: 28px; }
.intro-section p { font-size: .9rem; line-height: 1.75; max-width: 100%; }
.footer { margin-top: 60px; padding-top: 20px; border-top: 1px solid var(--border); font-size: .73rem; color: var(--fg2); }
</style>

<button class="theme-btn" onclick="toggleTheme()">◑ Theme</button>

<div class="page">

<!-- ── Floating sidebar TOC ──────────────────────────── -->
<nav class="toc-sidebar" aria-label="Table of contents">
  <div class="toc-tab">☰</div>
  <div class="toc-panel">
    <div class="toc-panel-inner">
      <div class="toc-palette-section">
        <div class="toc-palette-label">Colour Scheme</div>
        <div class="toc-palette-opts">
          <!-- EDIT: update swatch hex values to match the 3 palettes defined in the JS PALETTES array -->
          <button class="toc-palette-btn active" onclick="applyPalette(0)">
            <span class="toc-swatches">
              <span class="toc-swatch" style="background:{{PALETTE0_SP1}}"></span>
              <span class="toc-swatch" style="background:{{PALETTE0_SP2}}"></span>
            </span>
            Default
          </button>
          <button class="toc-palette-btn" onclick="applyPalette(1)">
            <span class="toc-swatches">
              <span class="toc-swatch" style="background:#8B3A9B"></span>
              <span class="toc-swatch" style="background:#0E9B8A"></span>
            </span>
            Purple &amp; Teal
          </button>
          <button class="toc-palette-btn" onclick="applyPalette(2)">
            <span class="toc-swatches">
              <span class="toc-swatch" style="background:#C0284B"></span>
              <span class="toc-swatch" style="background:#4E7D56"></span>
            </span>
            Rose &amp; Sage
          </button>
        </div>
      </div>
      <div class="toc-title">Contents</div>
      <ol>
        <li><a href="#sec-networks">Signalling Network Diagrams</a></li>
        <li><a href="#sec-accuracy">Validation Accuracy</a></li>
        <li>
          <a href="#sec-differences">Structural Differences</a>
          <ol class="toc-sub">
            <li><a href="#sub-rewiring">Key rewiring events</a></li>
          </ol>
        </li>
        <li>
          <a href="#sec-provenance">Evidence Provenance &amp; Applicability</a>
          <ol class="toc-sub">
            <li><a href="#sub-edge-sources">Network edge sources</a></li>
            <li><a href="#sub-pert-sources">Perturbation test sources</a></li>
          </ol>
        </li>
        <li><a href="#sec-perturbations">Shared Perturbation Tests &amp; Outcomes</a></li>
      </ol>
    </div>
  </div>
</nav>

<!-- ══ HEADER ══════════════════════════════════════════ -->
<header class="header">
  <div class="header-eyebrow">FLASH-P Light v1.0-debiasing · Comparative Analysis</div>
  <h1>{{TRAIT_DISPLAY_NAME}} Signalling Networks</h1>
  <p class="header-subtitle">A structural and predictive comparison across two species</p>
  <div class="intro-section">
    <p>
      {{INTRO_PARAGRAPH}}
      <!-- Write 4-6 sentences covering: what trait, what species, what pipeline version,
           how both networks were built (literature curation → signed network → validation),
           what the shared accuracy is, what the conserved core is, and what species-specific
           differences exist. -->
    </p>
  </div>

  <div class="species-strip">
    <div class="species-card sp1">
      <div class="common">{{SP1_COMMON_NAME}}</div>
      <div class="name">{{SP1_SPECIES_NAME}}</div>
      <div class="stat-row">
        <div class="stat"><div class="stat-n">{{SP1_N_NODES}}</div><div class="stat-l">Nodes</div></div>
        <div class="stat"><div class="stat-n">{{SP1_N_EDGES}}</div><div class="stat-l">Edges</div></div>
        <div class="stat"><div class="stat-n">{{SP1_N_TESTS}}</div><div class="stat-l">Tests</div></div>
        <div class="stat"><div class="stat-n">{{SP1_ACCURACY}}</div><div class="stat-l">Accuracy</div></div>
      </div>
    </div>
    <div class="species-card sp2">
      <div class="common">{{SP2_COMMON_NAME}}</div>
      <div class="name">{{SP2_SPECIES_NAME}}</div>
      <div class="stat-row">
        <div class="stat"><div class="stat-n">{{SP2_N_NODES}}</div><div class="stat-l">Nodes</div></div>
        <div class="stat"><div class="stat-n">{{SP2_N_EDGES}}</div><div class="stat-l">Edges</div></div>
        <div class="stat"><div class="stat-n">{{SP2_N_TESTS}}</div><div class="stat-l">Tests</div></div>
        <div class="stat"><div class="stat-n">{{SP2_ACCURACY}}</div><div class="stat-l">Accuracy</div></div>
      </div>
    </div>
  </div>
</header>

<!-- ══ NETWORKS ══════════════════════════════════════════ -->
<section id="sec-networks" class="network-section">
  <h2>Signalling Network Diagrams</h2>
  <p style="color:var(--fg2);font-size:.82rem;margin-bottom:14px">
    Nodes shaded by type. Species-specific nodes and edges are larger and thicker (with darker
    colouring). Coloured borders mark species-specific nodes:
    <span style="color:var(--sp1);font-weight:bold">■ {{SP1_COMMON_NAME}}-only</span>&ensp;
    <span style="color:var(--sp2);font-weight:bold">■ {{SP2_COMMON_NAME}}-only</span>.
    Hover a node for its annotation. Blue arrows = activation; red flat-end = inhibition.
  </p>
  <div class="network-pair">
    <div class="net-panel">
      <div class="net-header sp1">
        <span>{{SP1_SPECIES_NAME}}</span>
        <span class="species-label">{{SP1_N_NODES}} nodes · {{SP1_N_EDGES}} edges</span>
      </div>
      <div class="net-canvas-wrap" id="wrap-sp1">
        <canvas id="canvas-sp1" height="480"></canvas>
        <div class="node-tooltip" id="tt-sp1"></div>
        <div class="edge-tip" id="ett-sp1"></div>
        <div class="zoom-ctrls">
          <button class="zoom-btn" title="Zoom in"  onclick="g1.zoomBy(1.25)">+</button>
          <button class="zoom-btn" title="Zoom out" onclick="g1.zoomBy(0.8)">−</button>
          <button class="zoom-btn" title="Reset view" onclick="g1.resetView()" style="font-size:.65rem">⊡</button>
          <button class="zoom-btn fs-btn" id="fs-btn-sp1" title="Full screen" onclick="g1.toggleFS()" style="font-size:.65rem">⛶</button>
        </div>
      </div>
      <p class="canvas-hint">Scroll to zoom · drag to pan · click an edge to see its citation</p>
    </div>
    <div class="net-panel">
      <div class="net-header sp2">
        <span>{{SP2_SPECIES_NAME}}</span>
        <span class="species-label">{{SP2_N_NODES}} nodes · {{SP2_N_EDGES}} edges</span>
      </div>
      <div class="net-canvas-wrap" id="wrap-sp2">
        <canvas id="canvas-sp2" height="480"></canvas>
        <div class="node-tooltip" id="tt-sp2"></div>
        <div class="edge-tip" id="ett-sp2"></div>
        <div class="zoom-ctrls">
          <button class="zoom-btn" title="Zoom in"  onclick="g2.zoomBy(1.25)">+</button>
          <button class="zoom-btn" title="Zoom out" onclick="g2.zoomBy(0.8)">−</button>
          <button class="zoom-btn" title="Reset view" onclick="g2.resetView()" style="font-size:.65rem">⊡</button>
          <button class="zoom-btn fs-btn" id="fs-btn-sp2" title="Full screen" onclick="g2.toggleFS()" style="font-size:.65rem">⛶</button>
        </div>
      </div>
      <p class="canvas-hint">Scroll to zoom · drag to pan · click an edge to see its citation</p>
    </div>
  </div>
  <div class="legend">
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><circle cx="7" cy="7" r="6" fill="#D8D8D8" stroke="#888" stroke-width="1.5"/></svg>Gene</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><polygon points="7,1 13,7 7,13 1,7" fill="#80CDC1" stroke="#666" stroke-width="1.5"/></svg>Hormone</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><polygon points="7,1 13,13 1,13" fill="#CCCC00" stroke="#888" stroke-width="1.5"/></svg>Environment</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><polygon points="7,1 13,7 7,13 1,7" fill="#C6E5E7" stroke="#666" stroke-width="1.5"/></svg>Metabolite</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><rect x="1" y="3" width="12" height="8" rx="2" fill="#FDCC9C" stroke="#888" stroke-width="1.5"/></svg>Process</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><rect x="1" y="3" width="12" height="8" rx="2" fill="#EC7014" stroke="#888" stroke-width="1.5"/></svg>Phenotype</div>
    <div class="legend-item"><svg class="legend-shape" viewBox="0 0 14 14"><polygon points="7,1 13,13 1,13" fill="#9999DD" stroke="#555" stroke-width="1.5"/></svg>Regulatory RNA</div>
  </div>
  <p class="net-caption">Force-directed layout computed in-browser on page load.</p>
</section>

<!-- ══ VALIDATION ACCURACY ══════════════════════════════ -->
<section id="sec-accuracy">
  <h2>Validation Accuracy</h2>
  <p style="color:var(--fg2);font-size:.82rem;margin-bottom:16px">
    Three independent computational methods were applied.
    <!-- Add any notes about which species used post-refinement results. -->
    κ = Cohen's kappa; MCC = Matthews Correlation Coefficient.
  </p>
  <div class="accuracy-grid">
    <div class="acc-card">
      <div class="acc-header sp1">{{SP1_SPECIES_NAME}} — {{SP1_COMMON_NAME}}</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Method</th><th>Accuracy</th><th>Correct / n</th><th>κ</th><th>MCC</th></tr></thead>
          <tbody>
            <!-- FILL IN: one row per method from validation JSON files. -->
            <!-- Format: <tr><td class="method-col">Algebraic</td><td><span class="pct sp1-val">{{PCT}}</span></td><td class="dim">{{CORRECT}} / {{N}}</td><td>{{KAPPA}}</td><td>{{MCC}}</td></tr> -->
            <!-- Use — for missing MCC. Add ★ suffix to method name if it is the best method. -->
          </tbody>
        </table>
      </div>
      <div class="acc-note"><!-- Brief note on which tests failed and why. --></div>
    </div>
    <div class="acc-card">
      <div class="acc-header sp2">{{SP2_SPECIES_NAME}} — {{SP2_COMMON_NAME}}</div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Method</th><th>Accuracy</th><th>Correct / n</th><th>κ</th><th>MCC</th></tr></thead>
          <tbody>
            <!-- Same format as SP1 above. -->
          </tbody>
        </table>
      </div>
      <div class="acc-note"><!-- Brief note on failures and any method-specific results. --></div>
    </div>
  </div>
</section>

<!-- ══ STRUCTURAL DIFFERENCES ══════════════════════════ -->
<section id="sec-differences">
  <h2>Structural Differences</h2>
  <p style="color:var(--fg2);font-size:.82rem;margin-bottom:16px">
    {{DIFF_INTRO}}
    <!-- e.g. "Both networks share a conserved core of N nodes. X nodes are SP1-specific; Y are SP2-specific." -->
  </p>

  <!-- 3-column diff grid -->
  <div class="diff-grid">
    <div class="diff-col sp1-col">
      <div class="diff-col-head">{{SP1_COMMON_NAME}} only</div>
      <!-- FILL IN: one .diff-item per SP1-specific node, module, or edge group -->
      <!-- Pattern:
      <div class="diff-item">
        <div class="dot dot-sp1"></div>
        <div class="dl"><strong>NodeName</strong><span>Brief description of what it does and its role</span></div>
      </div>
      -->
    </div>

    <div class="diff-col shared-col">
      <div class="diff-col-head">Conserved core ({{N_SHARED_NODES}} nodes)</div>
      <!-- FILL IN: one .diff-item per major conserved pathway module -->
      <!-- Pattern:
      <div class="diff-item">
        <div class="dot dot-shared"></div>
        <div class="dl"><strong>Module name</strong><span>Conserved mechanism description</span></div>
      </div>
      -->
    </div>

    <div class="diff-col sp2-col">
      <div class="diff-col-head">{{SP2_COMMON_NAME}} only</div>
      <!-- FILL IN: one .diff-item per SP2-specific node, module, or edge group -->
    </div>
  </div>

  <!-- Rewiring cards: same nodes, different connectivity -->
  <h3 id="sub-rewiring" style="margin-top:24px;margin-bottom:2px">Key rewiring events</h3>
  <p style="color:var(--fg2);font-size:.8rem;margin-bottom:14px">Same nodes, different connectivity — these edge-level differences matter for prediction.</p>
  <div class="diff-cards">
    <!-- FILL IN: one .diff-card per rewiring event. Alternate sp1-diff / sp2-diff border colour. -->
    <!-- Pattern:
    <div class="diff-card sp1-diff">
      <div class="diff-card-head">
        <div class="diff-card-num">1</div>
        <div class="diff-card-title">Short title of the rewiring</div>
      </div>
      <div class="diff-card-body">
        <strong>{{SP1_COMMON_NAME}}:</strong> Description with <code>Edge → notation (sign)</code>.<br>
        <strong>{{SP2_COMMON_NAME}}:</strong> Description with <code>Edge → notation (sign)</code>.
      </div>
    </div>
    -->
  </div>
</section>

<!-- ══ EVIDENCE PROVENANCE ═══════════════════════════════ -->
<section id="sec-provenance">
  <h2>Evidence Provenance &amp; Applicability</h2>
  <p style="max-width:74ch;line-height:1.65;margin-bottom:24px;font-size:.9rem">
    {{PROVENANCE_INTRO}}
    <!-- Explain cross-species evidence transfers: which modules are deeply conserved across
         angiosperms (transferable from Arabidopsis/model systems) vs. which draw on
         species-native or close-relative evidence. Note final accuracy validating transfers. -->
  </p>

  <!-- ── 1. Network edge sources ─────────────────────── -->
  <h3 id="sub-edge-sources" class="subsec-head">Network edge sources</h3>
  <p style="max-width:74ch;margin-bottom:14px;font-size:.85rem;color:var(--fg2)">
    Each row is a biological interaction module. The source species column shows which experimental
    systems provided evidence; applicability explains why that evidence transfers to each target species.
  </p>
  <div class="table-wrap">
    <table class="source-table">
      <thead>
        <tr>
          <th>Key interactions / Pathway module</th>
          <th>Evidence source species</th>
          <th class="tc">Applies to</th>
          <th>Basis for applicability</th>
        </tr>
      </thead>
      <tbody>
        <!-- FILL IN: one row per pathway module. -->
        <!-- For "Applies to" cell use one of:
             <span style="color:var(--shared);font-weight:600;font-size:.78rem">Both</span>
             <span style="color:var(--sp1-dk);font-weight:600;font-size:.78rem">{{SP1_COMMON_NAME}} only</span>
             <span style="color:var(--sp2-dk);font-weight:600;font-size:.78rem">{{SP2_COMMON_NAME}} only</span>
        -->
        <!-- Pattern:
        <tr>
          <td style="font-size:.78rem"><strong>Module name</strong><br>
            <span style="color:var(--fg2)">Key edges in this module</span></td>
          <td style="font-size:.78rem"><em>Source species</em></td>
          <td class="tc"><!-- applies-to span here --></td>
          <td style="font-size:.78rem">Justification for transfer applicability.</td>
        </tr>
        -->
      </tbody>
    </table>
  </div>

  <!-- ── 2. Perturbation test sources ──────────────────── -->
  <h3 id="sub-pert-sources" class="subsec-head" style="margin-top:32px">Perturbation test sources</h3>
  <p style="max-width:74ch;margin-bottom:14px;font-size:.85rem;color:var(--fg2)">
    Each perturbation test was conducted in the species shown. Select a network to see why each
    species' experimental outcomes apply to the target. Click a row to expand its test list.
  </p>

  <div class="tab-group">
    <div class="tabs">
      <button class="tab-btn active" onclick="switchTab(event,'ptab-sp1')">{{SP1_COMMON_NAME}} ({{SP1_N_TESTS}} tests)</button>
      <button class="tab-btn" onclick="switchTab(event,'ptab-sp2')">{{SP2_COMMON_NAME}} ({{SP2_N_TESTS}} tests)</button>
    </div>

    <div class="tab-pane active" id="ptab-sp1">
      <!-- FILL IN: one <details> block per evidence-species group in SP1's perturbation_dataset.json -->
      <!-- Group tests by sp (evidence species). Within each group: write rationale + test table. -->
      <!--
      <details class="sp-details">
        <summary class="sp-summary">
          <span class="sp-summary-left"><span class="sp-arrow">▶</span><em>Evidence species name</em></span>
          <span class="sp-count">N tests</span>
        </summary>
        <div class="sp-body">
          <p class="sp-rationale">Why these experiments from this species are applicable to {{SP1_COMMON_NAME}}.</p>
          <div class="pt-legend">
            <div class="pt-legend-title">Perturbation type key</div>
            <span class="pt-chip"><span class="pt-code">ko</span><span class="pt-label">Knockout</span></span>
            <span class="pt-chip"><span class="pt-code">oe</span><span class="pt-label">Overexpression</span></span>
            <span class="pt-chip"><span class="pt-code">trt</span><span class="pt-label">Chemical / hormonal treatment</span></span>
            <span class="pt-chip"><span class="pt-code">dko</span><span class="pt-label">Double knockout</span></span>
            <span class="pt-chip"><span class="pt-code">tko</span><span class="pt-label">Triple knockout</span></span>
            <span class="pt-chip"><span class="pt-code">gof</span><span class="pt-label">Gain-of-function</span></span>
            <span class="pt-chip"><span class="pt-code">cmb</span><span class="pt-label">Combination treatment</span></span>
          </div>
          <div class="table-wrap"><table class="sp-test-table">
            <thead><tr><th>ID</th><th>Gene / Treatment</th><th>Type</th><th>Expected</th><th>Citation</th></tr></thead>
            <tbody>
              <tr>
                <td>T001</td>
                <td>GeneName</td>
                <td>ko</td>
                <td class="direction-up">↑</td>   <!-- or direction-dn ↓ or direction-nc — no change -->
                <td class="sp-cite">
                  <em class="sp-cite-title">Paper title</em>
                  <span class="sp-cite-meta">Authors · Year</span>
                  <a href="https://doi.org/{{DOI}}" target="_blank" rel="noopener" class="sp-cite-doi">doi:{{DOI}}</a>
                </td>
              </tr>
            </tbody>
          </table></div>
        </div>
      </details>
      -->
    </div><!-- /ptab-sp1 -->

    <div class="tab-pane" id="ptab-sp2">
      <!-- Same pattern as ptab-sp1 but for SP2's perturbation tests, grouped by evidence species. -->
    </div><!-- /ptab-sp2 -->
  </div><!-- /tab-group (provenance) -->
</section>

<!-- ══ PERTURBATION COMPARISON ══════════════════════════ -->
<section id="sec-perturbations">
  <h2>Shared Perturbation Tests &amp; Outcomes</h2>

  <div class="pert-summary">
    <div class="pert-stat-card ok">
      <div class="n">{{N_SHARED_TESTS}}</div><div class="l">Shared tests</div>
    </div>
    <div class="pert-stat-card ok">
      <div class="n">{{N_SAME_PREDICTION}}</div><div class="l">Same prediction</div>
    </div>
    <div class="pert-stat-card ok">
      <div class="n">{{N_DIVERGENT}}</div><div class="l">Divergent outcomes</div>
    </div>
    <div class="pert-stat-card fail">
      <div class="n">{{N_SHARED_FAILURES}}</div><div class="l">Shared failures</div>
    </div>
    <div class="pert-stat-card sp1">
      <div class="n">{{N_SP1_UNIQUE_TESTS}}</div><div class="l">{{SP1_COMMON_NAME}}-unique tests</div>
    </div>
    <div class="pert-stat-card sp2">
      <div class="n">{{N_SP2_UNIQUE_TESTS}}</div><div class="l">{{SP2_COMMON_NAME}}-unique tests</div>
    </div>
  </div>

  <div class="pert-callout">
    <!-- FILL IN: narrative interpretation of the shared test comparison results. -->
    <!-- e.g. "No shared perturbation produced a different prediction between the two networks." or
              "N tests diverged between species, reflecting different wiring of the X module." -->
    <strong>{{CALLOUT_HEADLINE}}</strong> {{CALLOUT_BODY}}
  </div>

  <!-- Shared failures — only if any tests fail in BOTH networks -->
  <!-- If there are no shared failures, remove this block entirely. -->
  <div class="fail-box">
    <div class="fail-box-title">Shared framework limitations — both networks fail these tests</div>
    <!-- FILL IN: one .fail-row per shared failing test -->
    <!--
    <div class="fail-row">
      <div class="fail-id">T007</div>
      <div>
        <strong>GeneName perturbation type</strong> — Expected: ↑.  Both networks predict ↓.<br>
        <span style="color:var(--fg2);font-size:.78rem">Root cause: explanation of why both fail.</span>
      </div>
    </div>
    -->
  </div>

  <!-- Perturbation type legend -->
  <div class="pt-legend">
    <div class="pt-legend-title">Perturbation type key</div>
    <span class="pt-chip"><span class="pt-code">ko</span><span class="pt-label">Knockout</span></span>
    <span class="pt-chip"><span class="pt-code">oe</span><span class="pt-label">Overexpression</span></span>
    <span class="pt-chip"><span class="pt-code">trt</span><span class="pt-label">Chemical / hormonal treatment</span></span>
    <span class="pt-chip"><span class="pt-code">dko</span><span class="pt-label">Double knockout</span></span>
    <span class="pt-chip"><span class="pt-code">tko</span><span class="pt-label">Triple knockout</span></span>
    <span class="pt-chip"><span class="pt-code">gof</span><span class="pt-label">Gain-of-function</span></span>
    <span class="pt-chip"><span class="pt-code">cmb</span><span class="pt-label">Combination treatment</span></span>
  </div>

  <!-- Tabs: shared / sp1-unique / sp2-unique -->
  <div class="tab-group">
    <div class="tabs">
      <button class="tab-btn active" onclick="switchTab(event,'tab-shared')">Shared tests ({{N_SHARED_TESTS}})</button>
      <button class="tab-btn" onclick="switchTab(event,'tab-sp1')">{{SP1_COMMON_NAME}}-unique ({{N_SP1_UNIQUE_TESTS}})</button>
      <button class="tab-btn" onclick="switchTab(event,'tab-sp2')">{{SP2_COMMON_NAME}}-unique ({{N_SP2_UNIQUE_TESTS}})</button>
    </div>

    <div class="tab-pane active" id="tab-shared">
      <div class="table-wrap">
        <table class="pert-table" id="shared-table">
          <thead><tr>
            <th>Gene / Treatment</th>
            <th>Type</th>
            <th>Expected</th>
            <th>{{SP1_COMMON_NAME}} pred.</th>
            <th>{{SP2_COMMON_NAME}} pred.</th>
            <th>{{SP1_COMMON_NAME}} ✓/✗</th>
            <th>{{SP2_COMMON_NAME}} ✓/✗</th>
          </tr></thead>
          <tbody id="shared-tbody"></tbody>
        </table>
      </div>
    </div>

    <div class="tab-pane" id="tab-sp1">
      <div class="unique-tests-grid">
        <div class="unique-panel">
          <div class="unique-panel-head sp1">{{SP1_COMMON_NAME}}-unique perturbations</div>
          <div class="table-wrap">
            <table class="pert-table">
              <thead><tr><th>Gene / Treatment</th><th>Type</th><th>Expected</th><th>Predicted</th><th>Result</th></tr></thead>
              <tbody>
                <!-- FILL IN: unique tests for SP1 that cannot be evaluated in SP2 (nodes absent) -->
                <!--
                <tr>
                  <td>GeneName</td><td>ko</td>
                  <td class="direction-up">↑</td><td class="direction-up">↑</td>
                  <td><span class="badge badge-pass">Pass</span></td>
                </tr>
                -->
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <p style="font-size:.78rem;color:var(--fg2);margin-top:10px">
        <!-- Brief note explaining why these tests are SP1-specific (e.g. nodes absent from SP2 network). -->
      </p>
    </div>

    <div class="tab-pane" id="tab-sp2">
      <div class="unique-tests-grid">
        <div class="unique-panel">
          <div class="unique-panel-head sp2">{{SP2_COMMON_NAME}}-unique perturbations</div>
          <div class="table-wrap">
            <table class="pert-table">
              <thead><tr><th>Gene / Treatment</th><th>Type</th><th>Expected</th><th>Predicted</th><th>Result</th></tr></thead>
              <tbody>
                <!-- FILL IN: unique tests for SP2 that cannot be evaluated in SP1 -->
              </tbody>
            </table>
          </div>
        </div>
      </div>
      <p style="font-size:.78rem;color:var(--fg2);margin-top:10px">
        <!-- Brief note explaining why these tests are SP2-specific. -->
      </p>
    </div>
  </div><!-- /tab-group -->
</section>

<footer class="footer">
  <p>FLASH-P Light v1.0-debiasing · Generated {{GENERATION_DATE}} ·
  Networks: <em>{{SP1_SPECIES_NAME}}</em> ({{SP1_N_TESTS}} tests, {{SP1_ACCURACY}} accuracy) and
  <em>{{SP2_SPECIES_NAME}}</em> ({{SP2_N_TESTS}} tests, {{SP2_ACCURACY}} accuracy).
  Validation: ODE Hill function (K=0.5, n=1).</p>
</footer>
</div>

<!-- ══ SCRIPTS ══════════════════════════════════════════ -->
<script>
if('scrollRestoration' in history) history.scrollRestoration='manual';

/* ── Palette definitions ──────────────────────────────── */
/* EDIT: update these to match the three palette entries. Palette 0 is the default.
   Each palette defines SP1 (first species) and SP2 (second species) colors.
   LtL = light-mode light background; LtD = dark-mode light background.           */
const PALETTES = [
  { sp1:'{{PALETTE0_SP1}}',   sp1LtL:'{{PALETTE0_SP1_LTL}}', sp1LtD:'{{PALETTE0_SP1_LTD}}', sp1Dk:'{{PALETTE0_SP1_DK}}',
    sp2:'{{PALETTE0_SP2}}',   sp2LtL:'{{PALETTE0_SP2_LTL}}', sp2LtD:'{{PALETTE0_SP2_LTD}}', sp2Dk:'{{PALETTE0_SP2_DK}}' },
  { sp1:'#8B3A9B', sp1LtL:'#F5ECF7', sp1LtD:'#200B27', sp1Dk:'#5B1F6B',
    sp2:'#0E9B8A', sp2LtL:'#E4F7F5', sp2LtD:'#082E2A', sp2Dk:'#096B5E' },
  { sp1:'#C0284B', sp1LtL:'#FDEEF2', sp1LtD:'#280D15', sp1Dk:'#821A32',
    sp2:'#4E7D56', sp2LtL:'#EAF3EB', sp2LtD:'#152918', sp2Dk:'#2D5235' },
];
let currentPaletteIdx = 0;

function isDarkNow(){
  const t = document.documentElement.getAttribute('data-theme');
  return t==='dark' || (!t && window.matchMedia('(prefers-color-scheme:dark)').matches);
}

function applyPaletteVars(){
  const p=PALETTES[currentPaletteIdx], dark=isDarkNow(), r=document.documentElement;
  r.style.setProperty('--sp1',    p.sp1);
  r.style.setProperty('--sp1-lt', dark ? p.sp1LtD : p.sp1LtL);
  r.style.setProperty('--sp1-dk', p.sp1Dk);
  r.style.setProperty('--sp2',    p.sp2);
  r.style.setProperty('--sp2-lt', dark ? p.sp2LtD : p.sp2LtL);
  r.style.setProperty('--sp2-dk', p.sp2Dk);
}

function applyPalette(idx){
  currentPaletteIdx = idx;
  applyPaletteVars();
  if(typeof g1!=='undefined'&&g1){ g1.accent=PALETTES[idx].sp1; g1.draw(); }
  if(typeof g2!=='undefined'&&g2){ g2.accent=PALETTES[idx].sp2; g2.draw(); }
  document.querySelectorAll('.toc-palette-btn').forEach((b,i)=>b.classList.toggle('active',i===idx));
}

function toggleTheme(){
  const r=document.documentElement,c=r.getAttribute('data-theme');
  r.setAttribute('data-theme',c==='dark'?'light':'dark');
  applyPaletteVars();
}

function switchTab(e,id){
  const grp=e.target.closest('.tab-group');
  const scope=grp||document;
  scope.querySelectorAll('.tab-btn').forEach(b=>b.classList.remove('active'));
  scope.querySelectorAll('.tab-pane').forEach(p=>p.classList.remove('active'));
  e.target.classList.add('active');
  document.getElementById(id).classList.add('active');
}

/* ── Graph data ───────────────────────────────────────── */
/* EDIT: Replace the objects below with real network data.
   nodes: array of {id, ty, fn, src}  — NO x/y needed; simulation positions them.
   edges: array of {s, t, x, id}      — NO bp needed; edges drawn as straight lines.
   meta:  {slug, phenotype, species, flash_p_version, n_nodes, n_edges}           */

const SP1_DATA = {
  "nodes": [
    /* FILL IN from SP1 network.json — all nodes */
  ],
  "edges": [
    /* FILL IN from SP1 network.json — all edges (omit bp field entirely) */
  ],
  "meta": { "slug": "{{SP1_SLUG}}", "phenotype": "{{PHENOTYPE_SLUG}}", "species": "{{SP1_SPECIES_NAME}}", "flash_p_version": "light-1.0-debiasing", "n_nodes": {{SP1_N_NODES}}, "n_edges": {{SP1_N_EDGES}} }
};

const SP2_DATA = {
  "nodes": [
    /* FILL IN from SP2 network.json — all nodes */
  ],
  "edges": [
    /* FILL IN from SP2 network.json — all edges (omit bp field entirely) */
  ],
  "meta": { "slug": "{{SP2_SLUG}}", "phenotype": "{{PHENOTYPE_SLUG}}", "species": "{{SP2_SPECIES_NAME}}", "flash_p_version": "light-1.0-debiasing", "n_nodes": {{SP2_N_NODES}}, "n_edges": {{SP2_N_EDGES}} }
};

/* EDIT: Species-specific node sets — IDs present in one network but not the other. */
const SP1_ONLY = new Set([/* FILL IN: node ids present only in SP1 */]);
const SP2_ONLY = new Set([/* FILL IN: node ids present only in SP2 */]);

/* EDIT: Species-specific edge sets — "Source||Target" strings for edges in one network only. */
const SP1_EDGE_ONLY = new Set([/* FILL IN: "S||T" strings for edges only in SP1 */]);
const SP2_EDGE_ONLY = new Set([/* FILL IN: "S||T" strings for edges only in SP2 */]);

/* EDIT: DOI maps — "Source||Target" → array of DOI strings. Build from network.json edges d field. */
const SP1_DOIS = {
  /* FILL IN: "SourceNode||TargetNode": ["10.xxxx/xxx"] */
};
const SP2_DOIS = {
  /* FILL IN */
};

/* EDIT: Shared tests — cross-reference both reconciled_perturbation_dataset.json files.
   gene:   normalised label (underscores, no spaces)
   m_tid:  test id in SP1 reconciled dataset
   c_tid:  test id in SP2 reconciled dataset
   m_pred: SP1 model prediction  ("increased"|"decreased"|"unchanged")
   c_pred: SP2 model prediction
   exp:    expected direction (from ed field, convert: "increased"|"decreased"|"unchanged")
   m_ok:   SP1 correct?
   c_ok:   SP2 correct?
   pt:     perturbation type (from pt field of test)
*/
const SHARED_TESTS = [
  /* FILL IN — sorted alphabetically by gene field */
];

/* ── Populate shared test table ───────────────────────── */
(function(){
  const tbody = document.getElementById('shared-tbody');
  function dirClass(d){ return d==='increased'?'direction-up':d==='decreased'?'direction-dn':'direction-nc'; }
  function dirSymbol(d){ return d==='increased'?'↑':d==='decreased'?'↓':'—'; }
  SHARED_TESTS.forEach(r=>{
    const fail = !r.m_ok || !r.c_ok;
    const tr = document.createElement('tr');
    if(fail) tr.style.background = 'rgba(176,28,28,0.04)';
    tr.innerHTML = `
      <td style="font-weight:${fail?'bold':'normal'}">${r.gene.replace(/_/g,' ')}</td>
      <td><code style="font-family:'Courier New',monospace;font-size:.8em">${r.pt}</code></td>
      <td class="${dirClass(r.exp)}">${dirSymbol(r.exp)}</td>
      <td class="${dirClass(r.m_pred)}">${dirSymbol(r.m_pred)}</td>
      <td class="${dirClass(r.c_pred)}">${dirSymbol(r.c_pred)}</td>
      <td class="${r.m_ok?'match-y':'match-n'}">${r.m_ok?'✓':'✗'}</td>
      <td class="${r.c_ok?'match-y':'match-n'}">${r.c_ok?'✓':'✗'}</td>
    `;
    tbody.appendChild(tr);
  });
})();

/* ── Node colors ──────────────────────────────────────── */
const NODE_COLORS = {
  PHENOTYPE:'#EC7014', HORMONE:'#80CDC1', ENVIRONMENT:'#CCCC00',
  METABOLITE:'#C6E5E7', PROCESS:'#FDCC9C', REGULATORY_RNA:'#9999DD'
};

/* ── Citation metadata cache ──────────────────────────── */
const DOI_META    = {};
const DOI_PENDING = new Set();

function fetchDoiMeta(doi, onDone){
  if(doi in DOI_META || DOI_PENDING.has(doi)) return;
  DOI_PENDING.add(doi);
  fetch(`https://api.crossref.org/works/${encodeURIComponent(doi)}?mailto=n.fortuna@uq.edu.au`,
        {headers:{Accept:'application/json'}})
    .then(r=>r.ok?r.json():Promise.reject())
    .then(data=>{
      const msg=data.message;
      const title=(msg.title||[])[0]||'';
      const rawAu=msg.author||[];
      const fmtAu=a=>[a.family,a.given?a.given[0]+'.':null].filter(Boolean).join(' ');
      const auStr=rawAu.length===0?''
        :rawAu.length<=3?rawAu.map(fmtAu).join(', ')
        :rawAu.slice(0,3).map(fmtAu).join(', ')+' et al.';
      const yr=((msg.published||msg['published-print']||msg['published-online']||{})['date-parts']||[['']])[0][0]||'';
      DOI_META[doi]={ti:title,au:auStr,yr:String(yr)};
    })
    .catch(()=>{ DOI_META[doi]=false; })
    .finally(()=>{ DOI_PENDING.delete(doi); onDone && onDone(); });
}

/* ── ForceGraph class — copy verbatim; DO NOT EDIT ──────── */
function shiftDark(hex){
  return hex.replace(/[0-9a-f]{2}/gi,h=>Math.max(0,parseInt(h,16)-30).toString(16).padStart(2,'0'));
}

class ForceGraph {
  constructor(canvasId, data, accentColor, uniqueSet, tooltipId, doiMap, edgeOnlySet){
    this.canvas = document.getElementById(canvasId);
    this.ctx = this.canvas.getContext('2d');
    this.data = data;
    this.accent = accentColor;
    this.uniqueSet = uniqueSet;
    this.edgeOnlySet = edgeOnlySet || new Set();
    this.tooltipEl = document.getElementById(tooltipId);
    this.edgeTipEl = document.getElementById(canvasId.replace('canvas-','ett-'));
    this.doiMap = doiMap || {};
    this.nodes = data.nodes.map(n=>({...n, x: n.x ?? 0, y: n.y ?? 0, vx:0, vy:0}));
    this.nodeMap = Object.fromEntries(this.nodes.map(n=>[n.id,n]));
    this.dpr = Math.min(window.devicePixelRatio||1,2);
    this.W = 0; this.H = 0;
    this.hoveredNode = null;
    this.hoveredEdge = null;
    this.selectedEdge = null;
    this.scale = 1; this.panX = 0; this.panY = 0;
    this._drag = false; this._dragMoved = false;
    this._lx = 0; this._ly = 0; this._sx = 0; this._sy = 0;
    this.resize();
    window.addEventListener('resize', ()=>this.resize());
    this.canvas.addEventListener('wheel',     e=>this.onWheel(e), {passive:false});
    this.canvas.addEventListener('mousedown', e=>this.onDown(e));
    this.canvas.addEventListener('mousemove', e=>this.onMove(e));
    this.canvas.addEventListener('mouseup',   e=>this.onUp(e));
    this.canvas.addEventListener('mouseleave',  ()=>this.onLeave());
    document.addEventListener('fullscreenchange', ()=>this._onFS());
    document.addEventListener('webkitfullscreenchange', ()=>this._onFS());
  }

  _onFS(){
    const isFS = document.fullscreenElement===this.canvas.parentElement
               || document.webkitFullscreenElement===this.canvas.parentElement;
    const btn = this.canvas.parentElement.querySelector('.fs-btn');
    if(btn) btn.textContent = isFS ? '⊠' : '⛶';
    this.resize();
    if(isFS){
      const xs=this.nodes.map(n=>n.x), ys=this.nodes.map(n=>n.y);
      const rangeX=Math.max(...xs)-Math.min(...xs)||1;
      const rangeY=Math.max(...ys)-Math.min(...ys)||1;
      const sc=Math.min((this.W-100)/rangeX,(this.H-100)/rangeY);
      this.fitView(Math.max(0.5,Math.min(sc,4)));
    } else { this.resetView(); }
  }

  fitView(targetScale){
    if(!this.nodes||!this.nodes.length) return;
    const xs=this.nodes.map(n=>n.x), ys=this.nodes.map(n=>n.y);
    const cx=(Math.min(...xs)+Math.max(...xs))/2;
    const cy=(Math.min(...ys)+Math.max(...ys))/2;
    this.scale=targetScale;
    this.panX=this.W/2 - cx*this.scale;
    this.panY=this.H/2 - cy*this.scale;
    this.draw();
  }

  toggleFS(){
    if(document.fullscreenElement===this.canvas.parentElement
       || document.webkitFullscreenElement===this.canvas.parentElement){
      (document.exitFullscreen||document.webkitExitFullscreen).call(document);
    } else {
      const el=this.canvas.parentElement;
      (el.requestFullscreen||el.webkitRequestFullscreen).call(el);
    }
  }

  resize(){
    const wrap = this.canvas.parentElement;
    const isFS = document.fullscreenElement===wrap || document.webkitFullscreenElement===wrap;
    this.W = isFS ? window.innerWidth  : wrap.getBoundingClientRect().width;
    this.H = isFS ? window.innerHeight : 560;
    this.canvas.width  = this.W * this.dpr;
    this.canvas.height = this.H * this.dpr;
    this.canvas.style.width  = this.W + 'px';
    this.canvas.style.height = this.H + 'px';
    if(this.nodes && this.nodes.length) this.draw();
  }

  screenToWorld(sx, sy){ return {x:(sx-this.panX)/this.scale, y:(sy-this.panY)/this.scale}; }

  onWheel(e){
    e.preventDefault();
    const rect=this.canvas.getBoundingClientRect();
    const mx=e.clientX-rect.left, my=e.clientY-rect.top;
    const f=e.deltaY<0?1.15:1/1.15;
    this.panX=mx-(mx-this.panX)*f;
    this.panY=my-(my-this.panY)*f;
    this.scale=Math.max(0.25,Math.min(8,this.scale*f));
    this.draw();
  }

  zoomBy(f){
    const cx=this.W/2, cy=this.H/2;
    this.panX=cx-(cx-this.panX)*f;
    this.panY=cy-(cy-this.panY)*f;
    this.scale=Math.max(0.25,Math.min(8,this.scale*f));
    this.draw();
  }

  resetView(){
    this.selectedEdge=null;
    this.edgeTipEl.classList.remove('visible');
    this.fitView(1);
  }

  onDown(e){
    this._drag=true; this._dragMoved=false;
    this._sx=this._lx=e.clientX; this._sy=this._ly=e.clientY;
    this.canvas.style.cursor='grabbing';
  }

  onMove(e){
    const rect=this.canvas.getBoundingClientRect();
    const sx=e.clientX-rect.left, sy=e.clientY-rect.top;
    if(this._drag){
      if(Math.abs(e.clientX-this._sx)>3||Math.abs(e.clientY-this._sy)>3) this._dragMoved=true;
      this.panX+=e.clientX-this._lx; this.panY+=e.clientY-this._ly;
      this._lx=e.clientX; this._ly=e.clientY;
      this.draw(); return;
    }
    const {x,y}=this.screenToWorld(sx,sy);
    const prevN=this.hoveredNode, prevE=this.hoveredEdge;
    this.hoveredNode=this.nodeAt(x,y);
    this.hoveredEdge=this.hoveredNode?null:this.edgeAt(x,y);
    if(this.hoveredNode!==prevN||this.hoveredEdge!==prevE) this.draw();
    this.canvas.style.cursor=(this.hoveredNode||this.hoveredEdge)?'pointer':'default';
    if(this.hoveredNode){ this.showNodeTip(this.hoveredNode,sx,sy); }
    else { this.tooltipEl.classList.remove('visible'); }
  }

  onUp(e){
    const wasDrag=this._dragMoved;
    this._drag=false; this._dragMoved=false;
    this.canvas.style.cursor='default';
    if(!wasDrag){
      const rect=this.canvas.getBoundingClientRect();
      const sx=e.clientX-rect.left, sy=e.clientY-rect.top;
      const {x,y}=this.screenToWorld(sx,sy);
      if(!this.nodeAt(x,y)){
        const edge=this.edgeAt(x,y);
        if(edge){ this.selectedEdge=edge; this.showEdgeTip(edge,sx,sy); }
        else { this.selectedEdge=null; this.edgeTipEl.classList.remove('visible'); }
        this.draw();
      }
    }
  }

  onLeave(){
    this._drag=false; this._dragMoved=false;
    this.hoveredNode=null; this.hoveredEdge=null;
    this.tooltipEl.classList.remove('visible');
    this.canvas.style.cursor='default';
    this.draw();
  }

  nodeAt(wx,wy){
    return this.nodes.find(n=>{
      const isUniq=this.uniqueSet.has(n.id);
      const base=isUniq?12:10;
      const R=n.ty==='PHENOTYPE'?base+4:base;
      return Math.hypot(n.x-wx,n.y-wy)<R+3;
    })||null;
  }

  edgeAt(wx,wy){
    const THRESH=7/this.scale;
    for(const e of this.data.edges){
      const a=this.nodeMap[e.s], b=this.nodeMap[e.t];
      if(!a||!b) continue;
      const pts=e.bp&&e.bp.length>=2?e.bp:[[a.x,a.y],[b.x,b.y]];
      for(let i=0;i<pts.length-1;i++){
        const [x1,y1]=pts[i],[x2,y2]=pts[i+1];
        const dx=x2-x1,dy=y2-y1,len2=dx*dx+dy*dy;
        if(len2<0.01) continue;
        const t=Math.max(0,Math.min(1,((wx-x1)*dx+(wy-y1)*dy)/len2));
        if(Math.hypot(wx-(x1+t*dx),wy-(y1+t*dy))<THRESH) return e;
      }
    }
    return null;
  }

  showNodeTip(n,sx,sy){
    const tt=this.tooltipEl;
    const isSp1Only=SP1_ONLY.has(n.id), isSp2Only=SP2_ONLY.has(n.id);
    tt.innerHTML=`<div class="tt-name">${n.id.replace(/_/g,' ')}</div>
      <div class="tt-badge">${n.ty.replace(/_/g,' ')}</div>
      <div class="tt-fn">${n.fn||''}</div>
      ${isSp1Only?`<div class="tt-only sp1">${SP1_LABEL}-specific node</div>`:''}
      ${isSp2Only?`<div class="tt-only sp2">${SP2_LABEL}-specific node</div>`:''}
      ${n.src?'<div class="tt-only" style="color:var(--fg2)">Source node (exogenous input)</div>':''}`;
    const wrap=this.canvas.parentElement.getBoundingClientRect();
    let tx=sx+14,ty=sy-10;
    if(tx+230>wrap.width) tx=sx-230-4;
    if(ty+120>this.H) ty=sy-110;
    tt.style.left=tx+'px'; tt.style.top=ty+'px';
    tt.classList.add('visible');
  }

  showEdgeTip(e,sx,sy){
    const key=`${e.s}||${e.t}`;
    const dois=this.doiMap[key]||[];
    const sign=e.x>0?'→ activates':'⊣ inhibits';
    const sc=e.x>0?'act':'inh';
    const isSp1Edge=SP1_EDGE_ONLY.has(key);
    const isSp2Edge=SP2_EDGE_ONLY.has(key);
    const uniqBadge=isSp1Edge
      ? `<div class="ett-unique sp1">★ ${SP1_LABEL}-specific edge</div>`
      : isSp2Edge
      ? `<div class="ett-unique sp2">★ ${SP2_LABEL}-specific edge</div>`
      : '';

    const renderRef=doi=>{
      const m=DOI_META[doi];
      if(m){
        return `<div class="ett-ref">
          <div class="ett-ref-title">${m.ti}</div>
          <div class="ett-ref-meta">${m.au}${m.au&&m.yr?' · ':''}${m.yr}</div>
          <a href="https://doi.org/${doi}" target="_blank" rel="noopener" class="ett-doi-link">doi:${doi}</a>
        </div>`;
      }
      if(m===false){
        return `<div class="ett-ref"><a href="https://doi.org/${doi}" target="_blank" rel="noopener" class="ett-doi-link">doi:${doi}</a></div>`;
      }
      return `<div class="ett-ref">
        <span style="color:var(--fg2);font-size:.72rem;font-style:italic">Fetching citation…</span>
        <a href="https://doi.org/${doi}" target="_blank" rel="noopener" class="ett-doi-link" style="display:block;margin-top:3px">doi:${doi}</a>
      </div>`;
    };

    const render=()=>{
      const refHtml=dois.length
        ? dois.map(renderRef).join('')
        : '<em style="color:var(--fg2)">No citation recorded</em>';
      this.edgeTipEl.innerHTML=`
        <button class="ett-close" onclick="this.parentElement.classList.remove('visible')">✕</button>
        <div class="ett-hdr">${e.s.replace(/_/g,' ')} <span class="ett-sign ${sc}">${sign}</span> ${e.t.replace(/_/g,' ')}</div>
        ${uniqBadge}
        ${refHtml}`;
    };

    render();
    const wrap=this.canvas.parentElement.getBoundingClientRect();
    let tx=sx+14;
    if(tx+290>wrap.width) tx=Math.max(4,sx-294);
    this.edgeTipEl.style.left=tx+'px';
    this.edgeTipEl.style.top=Math.max(4,sy-20)+'px';
    this.edgeTipEl.classList.add('visible');

    dois.forEach(doi=>{
      if(!(doi in DOI_META) && !DOI_PENDING.has(doi)){
        fetchDoiMeta(doi, ()=>{ if(this.selectedEdge===e && this.edgeTipEl.classList.contains('visible')) render(); });
      }
    });
  }

  init(){
    const W=this.W, H=this.H;
    this.nodes.forEach(n=>{
      if(n.ty==='PHENOTYPE'){ n.x=W/2; n.y=H*0.88; }
      else if(n.ty==='ENVIRONMENT'||n.src){ n.x=W*0.1+Math.random()*W*0.8; n.y=H*0.05+Math.random()*H*0.1; }
      else { n.x=W*0.08+Math.random()*W*0.84; n.y=H*0.12+Math.random()*H*0.72; }
      n.vx=0; n.vy=0;
    });
  }

  simulate(steps){
    const W=this.W, H=this.H, N=this.nodes.length;
    const k = Math.sqrt(W*H/N)*0.82;
    const PAD = 28;
    for(let iter=0;iter<steps;iter++){
      const alpha = 1 - iter/steps*0.88;
      for(let i=0;i<N;i++){
        const a=this.nodes[i];
        for(let j=i+1;j<N;j++){
          const b=this.nodes[j];
          let dx=a.x-b.x, dy=a.y-b.y;
          const d=Math.max(Math.hypot(dx,dy),0.5);
          const f=k*k/d*alpha;
          const ux=dx/d, uy=dy/d;
          a.vx+=ux*f; a.vy+=uy*f;
          b.vx-=ux*f; b.vy-=uy*f;
        }
      }
      this.data.edges.forEach(e=>{
        const a=this.nodeMap[e.s], b=this.nodeMap[e.t];
        if(!a||!b)return;
        let dx=b.x-a.x, dy=b.y-a.y;
        const d=Math.max(Math.hypot(dx,dy),0.5);
        const f=d*d/k*alpha*0.55;
        const ux=dx/d, uy=dy/d;
        a.vx+=ux*f; a.vy+=uy*f;
        b.vx-=ux*f; b.vy-=uy*f;
      });
      this.nodes.forEach(n=>{
        n.vx+=(W/2-n.x)*0.003*alpha;
        n.vy+=(H*0.55-n.y)*0.003*alpha;
      });
      const maxStep = 8;
      this.nodes.forEach(n=>{
        n.x=Math.max(PAD,Math.min(W-PAD, n.x+Math.sign(n.vx)*Math.min(Math.abs(n.vx),maxStep)));
        n.y=Math.max(PAD,Math.min(H-PAD, n.y+Math.sign(n.vy)*Math.min(Math.abs(n.vy),maxStep)));
        n.vx*=0.6; n.vy*=0.6;
      });
    }
  }

  draw(){
    const ctx=this.ctx, dpr=this.dpr;
    const isDark = document.documentElement.getAttribute('data-theme')==='dark'
      || (window.matchMedia('(prefers-color-scheme:dark)').matches && !document.documentElement.getAttribute('data-theme'));

    ctx.setTransform(1,0,0,1,0,0);
    ctx.clearRect(0,0,this.canvas.width,this.canvas.height);
    ctx.fillStyle = isDark ? '#162219' : '#FFFFFF';
    ctx.fillRect(0,0,this.canvas.width,this.canvas.height);

    ctx.setTransform(this.scale*dpr, 0, 0, this.scale*dpr, this.panX*dpr, this.panY*dpr);

    const R=10;
    this.data.edges.forEach(e=>{
      const a=this.nodeMap[e.s], b=this.nodeMap[e.t];
      if(!a||!b) return;
      const pts=e.bp&&e.bp.length>=2?e.bp:[[a.x,a.y],[b.x,b.y]];
      const hi = this.hoveredEdge===e||this.selectedEdge===e;
      const ekey=`${e.s}||${e.t}`;
      const uniqEdge = SP1_EDGE_ONLY.has(ekey)||SP2_EDGE_ONLY.has(ekey);
      ctx.beginPath();
      ctx.moveTo(pts[0][0],pts[0][1]);
      for(let i=1;i<pts.length;i++) ctx.lineTo(pts[i][0],pts[i][1]);
      ctx.strokeStyle = uniqEdge
        ? (e.x>0 ? `rgba(35,102,147,${hi?.9:.55})` : `rgba(172,38,25,${hi?.9:.55})`)
        : (e.x>0 ? `rgba(44,127,184,${hi?.9:.45})` : `rgba(215,48,31,${hi?.9:.45})`);
      ctx.lineWidth = hi ? (uniqEdge?4:2) : (uniqEdge?2.4:1.2);
      ctx.stroke();
      const n=pts.length;
      const [ex,ey]=pts[n-1], [px,py]=pts[n-2];
      const angle=Math.atan2(ey-py,ex-px);
      if(e.x>0){
        const al=8;
        ctx.beginPath();
        ctx.moveTo(ex,ey);
        ctx.lineTo(ex-al*Math.cos(angle-0.4),ey-al*Math.sin(angle-0.4));
        ctx.lineTo(ex-al*Math.cos(angle+0.4),ey-al*Math.sin(angle+0.4));
        ctx.closePath();
        ctx.fillStyle=uniqEdge?`rgba(35,102,147,${hi?.95:.7})`:`rgba(44,127,184,${hi?.95:.7})`;
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.moveTo(ex-5*Math.sin(angle),ey+5*Math.cos(angle));
        ctx.lineTo(ex+5*Math.sin(angle),ey-5*Math.cos(angle));
        ctx.strokeStyle=uniqEdge?`rgba(172,38,25,${hi?1:.8})`:`rgba(215,48,31,${hi?1:.8})`;
        ctx.lineWidth=hi?2.5:2;
        ctx.stroke();
      }
    });

    this.nodes.forEach(n=>{
      const isHov=this.hoveredNode===n;
      const isUniq=this.uniqueSet.has(n.id);
      const fc=NODE_COLORS[n.ty]||'#DDD';
      const baseR=isUniq?R*1.2:R;
      const r=n.ty==='PHENOTYPE'?baseR+4:baseR;
      ctx.save();
      if(isHov){ ctx.shadowColor='rgba(0,0,0,0.3)'; ctx.shadowBlur=8; }
      ctx.beginPath();
      if(n.ty==='PHENOTYPE'){
        const rr=6;
        ctx.moveTo(n.x-r+rr,n.y-r+2); ctx.arcTo(n.x+r,n.y-r+2,n.x+r,n.y+r-2,rr);
        ctx.arcTo(n.x+r,n.y+r-2,n.x-r+rr,n.y+r-2,rr);
        ctx.arcTo(n.x-r,n.y+r-2,n.x-r,n.y-r+2,rr);
        ctx.arcTo(n.x-r,n.y-r+2,n.x+r,n.y-r+2,rr);
        ctx.closePath();
      } else if(n.ty==='HORMONE'||n.ty==='METABOLITE'){
        ctx.moveTo(n.x,n.y-r); ctx.lineTo(n.x+r,n.y);
        ctx.lineTo(n.x,n.y+r); ctx.lineTo(n.x-r,n.y); ctx.closePath();
      } else if(n.ty==='ENVIRONMENT'){
        ctx.moveTo(n.x,n.y-r); ctx.lineTo(n.x+r,n.y+r); ctx.lineTo(n.x-r,n.y+r); ctx.closePath();
      } else if(n.ty==='REGULATORY_RNA'){
        const s=r*0.85;
        ctx.moveTo(n.x,n.y-s); ctx.lineTo(n.x+s,n.y+s); ctx.lineTo(n.x-s,n.y+s); ctx.closePath();
      } else if(n.ty==='PROCESS'){
        const rr=4;
        ctx.moveTo(n.x-r+rr,n.y-r+1); ctx.arcTo(n.x+r,n.y-r+1,n.x+r,n.y+r-1,rr);
        ctx.arcTo(n.x+r,n.y+r-1,n.x-r+rr,n.y+r-1,rr);
        ctx.arcTo(n.x-r,n.y+r-1,n.x-r,n.y-r+1,rr);
        ctx.arcTo(n.x-r,n.y-r+1,n.x+r,n.y-r+1,rr);
        ctx.closePath();
      } else {
        ctx.arc(n.x,n.y,r,0,Math.PI*2);
      }
      ctx.fillStyle=isHov?'#fff':(isDark?shiftDark(fc):fc);
      ctx.fill();
      const borderCol=isUniq?this.accent:(isDark?'#4A6A52':'#888888');
      ctx.strokeStyle=borderCol;
      ctx.lineWidth=isUniq?2.5:1.2;
      ctx.stroke();
      ctx.restore();
      const label=n.id.length>12?n.id.replace(/_/,' '):n.id;
      ctx.fillStyle=isDark?'#E0EBE3':'#1B2A1F';
      ctx.font=`bold ${n.ty==='PHENOTYPE'?7.5:6.5}px Helvetica,Arial,sans-serif`;
      ctx.textAlign='center'; ctx.textBaseline='middle';
      const lines=label.split(' ');
      if(lines.length===1||n.id.length<=12){ ctx.fillText(n.id.replace(/_/g,' '),n.x,n.y); }
      else { ctx.fillText(lines[0],n.x,n.y-4); ctx.fillText(lines.slice(1).join(' '),n.x,n.y+4); }
    });
  }
}

/* EDIT: set these to the common names used in tooltip "X-specific node" labels */
const SP1_LABEL = '{{SP1_COMMON_NAME}}';
const SP2_LABEL = '{{SP2_COMMON_NAME}}';

let g1, g2;

window.addEventListener('load',()=>{
  g1 = new ForceGraph('canvas-sp1', SP1_DATA, PALETTES[0].sp1, SP1_ONLY, 'tt-sp1', SP1_DOIS, SP1_EDGE_ONLY);
  g2 = new ForceGraph('canvas-sp2', SP2_DATA, PALETTES[0].sp2, SP2_ONLY, 'tt-sp2', SP2_DOIS, SP2_EDGE_ONLY);

  /* Run force simulation to position nodes */
  g1.init(); g1.simulate(350); g1.fitView(1);
  g2.init(); g2.simulate(350); g2.fitView(1);

  document.querySelector('.theme-btn').addEventListener('click',()=>{
    setTimeout(()=>{ g1.draw(); g2.draw(); },50);
  });
  window.matchMedia('(prefers-color-scheme:dark)').addEventListener('change',()=>{
    g1.draw(); g2.draw();
  });
});
</script>
```

---

## 9 · Checklist before saving the HTML file

**Task 1 — Graph data**
- [ ] `parts/graph_data.js` written; contains all 8 const declarations
- [ ] SP1_DATA and SP2_DATA contain ALL nodes and edges from the respective `network.json` (no `bp`, no `x`/`y`)
- [ ] SP1_ONLY / SP2_ONLY identify nodes absent from the other network
- [ ] SP1_EDGE_ONLY / SP2_EDGE_ONLY identify edges absent from the other network
- [ ] SP1_DOIS / SP2_DOIS populated from edge `d` fields; edges with no DOI omitted
- [ ] `parts/scalars.json` written; `N_SHARED_NODES` computed from node ID intersection
- [ ] SP1/SP2 colour tokens in `scalars.json` consistent with palette chosen in §1

**Task 2 — Shared tests**
- [ ] `parts/shared_tests.js` written; SHARED_TESTS sorted alphabetically by `gene`
- [ ] `m_ok` / `c_ok` computed correctly (use `cb` field if present, else compare `m` to `ed`)
- [ ] `parts/unique_tests.html` written; SP1-unique and SP2-unique rows use correct `<!--` delimiters
- [ ] `parts/shared_stats.json` written; `HAS_SHARED_FAILURES` set correctly

**Task 3 — Accuracy**
- [ ] `parts/accuracy_section.html` written with all 8 delimited blocks
- [ ] Method marked with `★` is the one with highest accuracy for that species
- [ ] `INTRO_PARAGRAPH` is 4–6 sentences and references both species' accuracy

**Task 4 — Structural differences**
- [ ] `parts/differences_section.html` written with all 5 delimited blocks
- [ ] `DIFF_GRID` covers every SP1-only and SP2-only node (not just the most notable)
- [ ] `DIFF_CARDS` contains at least one rewiring card per meaningful connectivity difference
- [ ] `{{SP1_COMMON_NAME}}` / `{{SP2_COMMON_NAME}}` left as literal tokens (assembly replaces them)

**Task 5 — Provenance**
- [ ] `parts/provenance_section.html` written with all 5 delimited blocks
- [ ] All evidence species groups present for both SP1 and SP2 perturbation datasets
- [ ] `EDGE_SOURCE_ROWS` covers the major pathway modules with justification

**Task 6 — Assembly**
- [ ] All `{{...}}` tokens replaced — grep assembled HTML for `{{` before writing
- [ ] Shared failures box removed entirely if `HAS_SHARED_FAILURES` is `false`
- [ ] Footer date matches today's date (YYYY-MM-DD)
- [ ] Parts directory deleted after successful write
- [ ] File saved as `networks/{{PHENOTYPE_SLUG}}_comparison_{{SP1_SLUG}}_{{SP2_SLUG}}.html`
  (e.g. `networks/Bud_Outgrowth_comparison_Mango_Macadamia.html`)
