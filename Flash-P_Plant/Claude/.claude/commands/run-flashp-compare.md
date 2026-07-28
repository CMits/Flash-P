# /run-flashp-compare

Generate a cross-species comparison HTML report for two FLASH-P networks that track the same trait.

## Usage

```
/run-flashp-compare <NET1> <NET2>
```

**Example:**
```
/run-flashp-compare networks/Bud_Outgrowth_Mango networks/Bud_Outgrowth_Macadamia
```

If `<NET1>` and `<NET2>` are not provided as arguments, ask the user for them before proceeding.

---

## Orchestrator instructions

Read `Agent/COMPARISON_AGENT.md` before starting. That file contains the full phase
structure, data schemas, normalization rules, layout rules, and section-by-section
fill instructions. Follow it exactly.

### Setup

1. Ask the user for `<NET1>` and `<NET2>` if not provided.
2. Create the scratch directory:
   ```bash
   mkdir -p networks/_comparison_work
   ```
3. Confirm that the required input files exist in each network folder:
   - `network/network.json`
   - `network/node_annotations.json` (optional — skip gracefully if absent)
   - `validation/accuracy_metrics.json`
   - `data/reconciled_perturbation_dataset.json`
   - `data/curated_edges.json`

Then follow the phases in `Agent/COMPARISON_AGENT.md` (Phase 1 → Phase 2 → Phase 3 → Assembly).

---

### Assembly (Phase 4)

After all Phase 3 agents complete, run:

```bash
python Agent/shared/build_comparison.py <NET1> <NET2>
```

The script reads `networks/comparison_template.html`, fills all slots, and writes the
output file. It prints the output path on success.

---

### Crash recovery

If Phase 3 is interrupted, completed section files remain in `networks/_comparison_work/`.
Run the assembly script at any time to produce a partial HTML with `PENDING` placeholders:

```bash
python Agent/shared/build_comparison.py <NET1> <NET2>
```

To resume, re-run only the agents whose section files are missing from `_comparison_work/`.
