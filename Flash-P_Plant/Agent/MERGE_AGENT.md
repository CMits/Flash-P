# MERGE AGENT

Merging finished single-trait networks of one species into one multi-trait network is done by scripts, with one agent step for gene names. No step of `/run-flashp` runs it; run it by hand:

```
./run_merge.sh <label> <NET> <NET> [<NET> ...] [--budget USD] [--skip-agent] [--root DIR]
              [--no-repair] [--repair-budget USD]
```

It makes `networks/Merged_<Genus>__<label>/` and runs, in order:

1. `python3 Agent/shared/merge_names.py candidates --out <MERGED_DIR> <NET> <NET> ...` lists node pairs that may be one entity under two names (`data/name_candidates.json`, `data/node_table.json`); it refuses runs of different species or a run passed twice before the agent is paid.
2. The name-sync agent (`Agent/NAME_SYNC_AGENT.md`, Sonnet) judges the pairs and writes `data/name_decisions.json`.
3. `python3 Agent/shared/merge_names.py map <MERGED_DIR>` checks the decisions against the hard rules (two traits never merge; environment nodes with different wild type never merge) and writes `data/name_map.json`.
4. `python3 Agent/shared/merge_networks.py <MERGED_DIR> <NET> <NET> ...` writes the merged run folder, with every source's tests kept and `data/merge_log.json` recording sign conflicts and new loops.
5. `python3 Agent/shared/merge_score.py <MERGED_DIR>` scores the merged network on each source's tests (`validation/merge_scores.csv`, `validation/merge_summary.json`).
6. The repair, unless `--no-repair`, and only when the merged folder is under `networks/` beside `run_merge.sh` (the default `--root`):
   - `python3 Agent/shared/merge_repair.py prepare <MERGED_DIR>` writes the work folder `networks/Repair_<Genus>__<label>/`: the merged network with the held-back tests removed, and its targets, the merge-broken shown tests (right on the single network, wrong on the merged one; `data/repair_targets.json`). With no target the repair stops here and `data/repair_log.json` says so (a run told not to repair leaves none).
   - `python3 Agent/shared/merge_diagnose.py <WORK>` writes `data/merge_diagnosis.json` (added-input ablation, redundant shortcuts).
   - The repair agent (`Agent/MERGE_REPAIR_AGENT.md`, Sonnet, `.claude/repair_settings.json`, at most `--repair-budget` USD, default 5) runs up to 2 iterations of evidence-backed fixes in the work folder; `merge_repair.py decide` keeps or reverts each. Its settings allow reading only the work folder, `Agent/` and `.claude/agents/`, and a PreToolUse hook (`Agent/shared/repair_guard.py`) lets through only the allowed scripts with plain arguments and refuses any path under `networks/` outside the work folder, or inside another run folder, in the file tools and in commands.
   - `python3 Agent/shared/merge_repair.py apply <WORK>` re-checks every kept iteration and replays its fixes onto the merged folder as `refinement/iteration_1` (held-back tests included); `data/repair_log.json` records what was kept.
   - `merge_score.py` runs again: `merge_summary.json` gives each trait's fit on its single network, on the merged network and after the repair.

`--skip-agent` reuses an existing `data/name_decisions.json`, for reruns, and applies an existing work folder's iterations without the repair agent (no work folder: no repair). A merged folder the repair has already been applied to (`refinement/` exists) is refused; merge again under a new label. The scripts' module docstrings give the file formats. The schema check and the validators work on the merged folder. Export and the Studio are not supported and untested on it: it has several PHENOTYPE nodes and no `network/node_annotations.json`. `check_network_structure.py` accepts several PHENOTYPE nodes; a merged network can fail checks it inherited from its sources.
