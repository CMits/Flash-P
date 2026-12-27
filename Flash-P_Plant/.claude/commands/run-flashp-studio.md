---
description: Build the FLASH-P Studio — a self-contained HTML app to browse, view (DOIs), export (PNG/SVG), perturbate and WATCH the propagation animate across ALL your built networks. No server, no install.
argument-hint: <networks dir>  e.g. "networks" (the folder that contains your trait networks)
model: claude-sonnet-4-6
---

# FLASH-P Studio

Target networks directory: **$ARGUMENTS** — the folder that **contains** the trait networks (e.g.
`networks`), not a single trait folder. Defaults to `networks` if no argument is given.

The work lives in `Agent/shared/network_to_studio.py`; your job is to run it and relay the result.
Pipe script output through `tail`, read only what you need to report.

## What the Studio is
One self-contained, offline file, `<networks_dir>/Flash-P_Studio.html`, embedding every built
network, the Cytoscape libraries, the solver engine and the charts. Each run folder contributes its
best model: the best refinement iteration if refinement ran, else `network/network.json`. In it the
user can browse networks, view each graph (click a node for its function and edge DOIs), open each
test's flags, direction check and any relabel, export the view as PNG or SVG, perturbate (KO/KD/OE
and treatments) with the ODE (log-linear, reported), ODE (Hill), Algebraic and RWR solvers, set growing
conditions in the Conditions box (presets taken from the network's tests), see, switch off or add environment
gates ("acts only under a condition"; gates the user adds stay in that browser and are never exported), and replay a run step by step in the Visual
Propagation view. Data are embedded at build time because a `file://` page cannot read other files;
re-run after building or refining networks.

## Execution plan

1. **Resolve the directory.** If no argument, use `networks`. Confirm it exists and contains at least
   one `*/network/network.json`. If not, tell the user there are no built networks there and stop.

2. **Run the script:**
   ```
   python Agent/shared/network_to_studio.py <networks_dir>
   ```
   It builds the file **and auto-opens it in the default browser**. Add `--no-open` if the user only
   wants the file regenerated without a browser window (e.g. headless or scripted runs).

3. **Relay the output** concisely: the output path (`<networks_dir>/Flash-P_Studio.html`, reopen or
   share by double-click), whether it opened, how many networks were embedded, and any that were
   skipped with the one-line reason.

## Guard rails
- Read-only with respect to the networks — the script only writes `Flash-P_Studio.html` at the
  directory root; it never modifies `network/`, `data/`, equations, or any pipeline files.
- Do not invent or modify node styles or solver parameters: `Agent/shared/visual/assets/flashp_style.json`
  is the single source of truth for colours and shapes, and each network's best parameters come from
  its best model's validation results (`ode_validation_results.json` → `parameters`,
  `rwr_validation_results.json` → `best_alpha`).
