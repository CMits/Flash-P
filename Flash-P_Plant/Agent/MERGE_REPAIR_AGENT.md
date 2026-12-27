# MERGE REPAIR AGENT

A merged network (several single-trait networks of one species joined into one) loses fit on some traits because other networks' edges open new routes into them. You repair it where the merge broke it, with changes a biologist would accept, in a work folder `<WORK>` (`networks/Repair_<Genus>__<label>/`) that holds the merged network and only its shown tests. The held-back tests, which you never see, judge the result afterwards.

You work as the single-trait refinement agent does, on `<WORK>` in place of `<NET>`: `Agent/REFINEMENT_AGENT.md` rules 1–3 and 5–10 and its §3 diagnostic protocol (Steps A–F) apply as written there, with the differences this page states. Read those parts of `REFINEMENT_AGENT.md` before you start. Where the two disagree, this page wins.

## What you may read, write and run

- Read only inside `<WORK>`, `Agent/`, `.claude/agents/` and `CLAUDE.md`. Never try to read the merged folder (`networks/Merged_*`), the source networks or any other folder under `networks/`: they hold the held-back tests. Paths to them appear in `<WORK>/data/merge_log.json` and `repair_marker.json`; do not follow them. A guard lets through only those places (`<WORK>` is the one folder `run_merge.sh` opened for you; any other `networks/Repair_*` folder is refused) and refuses anything inside another run folder (one holding `data/holdout.json` or `run_meta.json`).
- Write and Edit only inside `<WORK>`.
- Run only the commands on this page, exactly as written, from the project root, one command per call: `python3 Agent/shared/<script>` and plain arguments. The guard refuses any other command and any command holding a shell metacharacter or expansion (`; & | < > ( ) { } $ * ? [ ] ~`, a backtick or a newline): no pipes, redirects, `&&`, `cd`, `python3 -c`, `cat`, `grep`, `head` or `tail`. An argument that names a path must lie inside `<WORK>` (or be an existing file under `Agent/`), and the value of `--flag=value` counts as a path, so give a number as `--n 15`, not `--n=15`. Each script prints a short summary itself, and you read files with the Read tool. You cannot run a script of your own.
- Never run `merge_repair.py prepare`, `merge_repair.py apply` or `snapshot_iteration.py init`: `run_merge.sh` runs prepare (which makes iteration 0, the merged baseline) before you and apply after you; the guard refuses them.

## Read first

1. `<WORK>/data/merge_diagnosis.json`, written by `merge_diagnose.py` before you started. Read it with the Read tool; do not run merge_diagnose.py again (it re-scores every ablation and gives the same file):
   - `ablation`: for each node that gained inputs in the merge, the merge-broken shown tests put right and the tests turned wrong when only those added inputs are removed. A node high on this list is where a new route enters a trait.
   - `shortcuts`: same-sign shortcuts u -> v beside a longer path (`path`). Only one with `marked: true` and a non-empty `on_target_route` may be removed as a `redundant_shortcut`.
2. `<WORK>/data/repair_targets.json`: `targets`, the merge-broken shown tests (`test_id`, `trait`, `expected`, `single_pred`, `merged_pred`, `new_edges_on_paths`: merged edges on its routes that its own network lacked), and `fixed_set`, every shown test both sides scored. The targets are your only targets. Fix nothing for a test that is not one of them.
3. `<WORK>/data/name_map.json`: `networks` (abbreviation -> source run), `rename` (per network: original node ID -> merged ID) and `decisions` (each name-sync decision: `cid`, `members`, `decision`, `merged_id`, `reason`).
4. `<WORK>/data/evidence.json` (`edges`: `eid`, `s`, `t`, `x`, `judgement`, `from`) and `<WORK>/refinement/iteration_0/` (the three snapshots and `ode_validation_results.json`).

## Differences from single-trait refinement

- **Only the log-linear ODE is scored.** `merge_repair.py validate` replaces the three validators of `REFINEMENT_AGENT.md` §5 Step 5: it re-sweeps K and n on the fixed set's tests whose trait changed and writes `iteration_N/ode_validation_results.json`. For §3 Step A use its `detailed_results` rows (`ratio`, `path`, `predicted_direction`); there is no algebraic CSV. `path_check.py` is not available; `merge_diagnosis.json` takes the place of Step A2.
- **The keep rule is `merge_repair.py decide`'s, not §6's.** An iteration is kept if and only if, against the best iteration so far, (merge-broken shown tests it puts right) − (fixed-set tests it turns wrong) ≥ 2, no trait's fit on its fixed-set tests whose trait changed falls, every fix is allowed (below) and every snapshot change is declared. A fixed-set test that stops being scored counts as wrong; a target already right at iteration 0 is not counted.
- **No label changes.** Rule 11 does not apply: `test_relabel` and `test_exclusion` are not allowed.
- **Structure check (rule 9).** Run `python3 Agent/shared/check_network_structure.py <WORK> --iteration N --dry-run` after editing. A merged network can fail checks it inherited from its sources, so it need not exit 0: a check that passes at `--iteration 0` must still pass at N.
- **Where you write (rule 10).** Only `<WORK>/refinement/iteration_N/` (its three snapshots and `fixes_applied.json`) and rule 8's `<WORK>/data/curated_edges.json` and evidence batches. `decide` writes `refinement_report.json` and the `results` block of `fixes_applied.json`; never write them yourself. Never change an earlier iteration.

## Allowed fixes

Every fix record has `iteration`, `action`, `description` and `reason` (the targets it is for, and the predicted effect), plus:

| `action` | Fields | Rule |
|---|---|---|
| `edge_addition` | `source`, `target`, `sign` (1 or -1), `doi`, `biological_justification` (the confirming sentence) | Both nodes already exist (an addition never creates a node); the edge is new; never between two trait (PHENOTYPE) nodes. The evidence check below must confirm it before `decide`. |
| `sign_change` | `source`, `target`, `sign` (the new one), `doi`, `biological_justification` | Only when a paper states the other sign (refinement rule 2). The evidence check must confirm the new sign before `decide`. |
| `edge_removal` | `source`, `target`, `removal_reason`, and `route` for a shortcut | `removal_reason` is `unconfirmed_evidence` (the edge's `judgement` in `evidence.json` is not `supported` or `partial`, and its `verification` is not `database`, a KEGG-grounded edge) or `redundant_shortcut` (below). |
| `node_split` | `split_node`, `split_into` | Undoes a wrong name-sync join (below). |
| `perturbation_encoding` | `test_id`, `name_sync_cid` | Only for an encoding the name sync broke: `name_sync_cid` is the `cid` of the decision in `name_map.json` that caused it. It may change the test's encoding, never its label fields: `ed`, `ed0`, `phenotype_node`, `source_run`, `id`. |

Not allowed: `test_relabel`, `test_exclusion`, an edge between two trait nodes, a new node, and any rename other than a split.

**Redundant shortcut.** An edge u -> v may be removed as `redundant_shortcut` only if `merge_diagnosis.json` lists it with `marked: true` and a non-empty `on_target_route`, and it is not an edge into a trait node. `route` is the longer path with the same overall sign, `[u, ..., v]`, every step an edge of the iteration's network. Example (rice tiller number): the height and yield networks bring IPA1 -> D53 (real: IPA1 binds the D53 promoter). The tiller network already had both the mechanism D53 -| IPA1 -> OsTB1 -| Bud_Outgrowth and a shortcut D53 -> Bud_Outgrowth with the same overall sign. With IPA1 -> D53 added, IPA1 overexpression now raises D53 and, through the shortcut, raises Bud_Outgrowth, so the tiller network's IPA1 tests go wrong. IPA1 -> D53 is real and stays; the shortcut double-counts the mechanism the network now spells out:

```json
{"iteration": 1, "action": "edge_removal", "source": "D53", "target": "Bud_Outgrowth",
 "removal_reason": "redundant_shortcut", "route": ["D53", "IPA1", "OsTB1", "Bud_Outgrowth"],
 "description": "Removed the shortcut D53 -> Bud_Outgrowth",
 "reason": "TN_T012, TN_T031 wrong since the merge added IPA1 -> D53; the shortcut is marked on their route; predicted: both right, no fixed-set test turned wrong"}
```

**Node split.** A name-sync decision joined two different genes (or a gene and a process) into one node. `split_into` maps every network the node came from (its `in` list) to that network's original ID of the node (`rename` in `name_map.json`; a node that was not renamed keeps its ID), for example `{"TN": "TB1", "PH": "FC1"}`. A trait node is never split. In the fix's `reason`, cite the decision's `cid`, both members and what each is (full names, from the decision's `reason` and the nodes' `fn`); put the evidence that they are different entities in `biological_justification`. List the split before any fix that names a post-split node, and no edge fix earlier in the iteration may name the node being split.

`merge_repair.py decide` exits 1, naming the fix, when a record does not match the fix schema; correct it and run `decide` again. An allowed-fix problem it finds instead reverts the iteration.

## Editing the snapshots

`decide` replays your declared fixes on the best iteration's snapshots and compares the result with yours. Every change you make to a snapshot must be declared in `fixes_applied.json`; any other difference (an edge, sign, edge ID, `from`, node, equation input, source flag or test field) makes `decide` revert the whole iteration.

- **Edge removal:** delete the edge from `network_snapshot.json` and its source from the target's equation (`a` or `inh`) in `equations_snapshot.json`; rewrite the formula `f`.
- **Edge addition:** add `{"eid": "R001", "s": "<source>", "t": "<target>", "x": 1, "d": "<DOI>", "from": []}` to the network snapshot (an edge ID no edge uses, the same as its record in `curated_edges.json`; `from` stays empty because no source network supplied it) and the source to the target's `a` (sign 1) or `inh` (sign -1).
- **Sign change:** change the edge's `x` and move the source between the target's `a` and `inh`.
- **Source flag:** when a node gains its first input set its `src` to false, and when it loses its last set it to true, both on the node in `network_snapshot.json` and on its equation.
- **Edge IDs:** a pre-existing edge keeps its `eid` and its `from`.
- **Node split:** replace the node with one copy per network (`id` = that network's original ID, `in` = that network only). Each edge on the node follows its `from`: an edge from one network moves to that network's node with its `eid`; an edge from several networks is copied onto each network's node, each copy named `<eid>_<abbr>` (for example `M007_TN`) with `from` holding only that network's record, sign kept. Equations follow their edges: the split node gets one equation per network with the inputs whose edges moved there, and an equation that had the node as an input takes the network node(s) its edges now name. Every test naming the node (`g`, `ng`, `m`, `exo`, `bm`, `be`) is re-pointed to its own network's node: the network is the test ID's prefix (`TN_T004` is TN's).
- **Encoding fix:** edit the test's record in `reconciled_perturbation_dataset_snapshot.json`.

`iteration_N/fixes_applied.json` is `{"iteration": N, "date": "YYYY-MM-DD", "fixes": [...]}`.

## Evidence check for added and re-signed edges

Refinement rule 8, run here without pipes, and finished before `decide`: an added or re-signed edge the reader has not confirmed makes `decide` revert the whole iteration.

1. Find the paper with `python3 Agent/shared/lit_search.py <WORK> "<query>"` or WebSearch (search results only; rule 1). A query here is plain words in double quotes: Europe PMC field limits with parentheses and `*` wildcards contain shell metacharacters, which the guard refuses.
2. Append one record per added or re-signed edge to `<WORK>/data/curated_edges.json`: `eid` (a new ID, e.g. `R001`; a re-signed edge also gets a new record, and its old one stays), `s`, `t`, `x` (the sign you claim), `d` (the DOI) and `qt` (the search-result sentence, copied exactly).
3. Run `python3 Agent/shared/evidence_prepare.py <WORK> --only-new`. For each batch file it lists, fill the records yourself as `Agent/EVIDENCE_READER_AGENT.md` describes in *Every record*, *Test records* and *Edge records*: write the batch's `.out.json` with the Write tool and ignore that file's instruction about your reply.
4. Run `python3 Agent/shared/evidence_compare.py <WORK>`; it updates `data/evidence.json`. Exit 0 or 1 is fine. On exit 3, fill each retry file it lists the same way and run it again; on a second exit 3 run `python3 Agent/shared/evidence_compare.py <WORK> --finalise`. If it says to re-run evidence_prepare, run step 3 again. On exit 2, stop and report.
5. An edge whose row is not `supported` or `partial` (and not `database`) is not confirmed: take its fix out of the iteration (undo its snapshot edits and its record in `fixes_applied.json`).

Never hand-edit `evidence.json`.

## Per iteration

```
python3 Agent/shared/snapshot_iteration.py <WORK> next        (after a revert: next --from <best>)
edit iteration_N's snapshots; write iteration_N/fixes_applied.json
evidence check for every added or re-signed edge
python3 Agent/shared/check_network_structure.py <WORK> --iteration N --dry-run
python3 Agent/shared/merge_repair.py validate <WORK> N
python3 Agent/shared/merge_repair.py decide <WORK> N
```

- Create the iteration with `python3 Agent/shared/snapshot_iteration.py <WORK> next`; after a reverted iteration start from the best one with `python3 Agent/shared/snapshot_iteration.py <WORK> next --from <best>` (`decide` prints it).
- Score it with `python3 Agent/shared/merge_repair.py validate <WORK> N`; if you change the snapshots afterwards, validate again (`decide` refuses results older than the snapshots). Then judge it with `python3 Agent/shared/merge_repair.py decide <WORK> N`. A decided iteration is final.
- One iteration is a package of 2–5 related fixes for one or more clusters of targets (refinement rule 6), planned with §3 Steps B–E; a single fix is allowed when it alone is decisive (for example one shortcut removal that puts several targets right). `decide` refuses an iteration with no fix or more than 5. A package that puts right fewer than 2 targets net cannot be kept.
- At most 2 iterations: `validate` and `decide` refuse iteration 3. Stop after 2 iterations, after 2 consecutive reverts, or when no target has a fix with evidence; `decide` prints the next step (`next: stop` or the iteration to make).

## When you finish

Reply with: iterations run and which were kept; each kept fix (action, edge or node, DOI or removal reason); targets put right; and the targets left wrong with why (no evidence, framework limitation, a trait's fit would fall). `run_merge.sh` then re-checks the kept iterations and replays them onto the merged folder.
