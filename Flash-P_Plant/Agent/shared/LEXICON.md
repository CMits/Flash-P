# FLASH-P Light — Abbreviation Lexicon

The one home for the short keys and enum codes in the pipeline's data files. Files are written as
short-key JSON (`light_io.dump_slim`); schemas accept both the short and the long form on input
(`populate_by_name=True` for keys, `LexEnum._missing_` for enum values), and TOON files from the
original pipeline are still read. `metadata` and `parameters` blocks keep readable keys.

## Field keys (record-level)

| short | full | used in |
|---|---|---|
| `id` | test_id (network nodes: the node name) | perturbation, reconciled, results, network nodes |
| `g` | gene | perturbation, reconciled, results |
| `pt` | perturbation_type | perturbation, reconciled, results |
| `ed` | expected_direction | perturbation, reconciled, results — the direction of `phenotype_node` (`CLAUDE.md` → *Phenotype orientation*) |
| `pd` | predicted_direction | results |
| `ng` | network_gene | reconciled — always a list |
| `m` | gene_modifiers | reconciled — always a dict, node → modifier |
| `exo` | exogenous_supply | reconciled — always a flat dict, node → supply |
| `cb` | comparison_baseline | reconciled, results — values below; default `WT` |
| `be` | baseline_exogenous | reconciled — node → supply the comparison baseline shares: a supplied condition both sides are under, when the test also supplies a treatment (`cb: condition` or `mutant`; `PIPELINE_REFERENCE.md` → *Comparison baselines*). Absent: a condition baseline takes all of `exo`, a mutant baseline none. |
| `bm` | baseline_modifiers | reconciled — always a dict, node → modifier applied to the comparison baseline (used with `cb: epistasis`). Omitted when empty. |
| `rt` | reconciliation_type | reconciled |
| `ed0` | original_expected_direction | reconciled (refinement snapshots) — the label before a quote-gated `test_relabel`. Absent = never relabelled. |
| `fl` | flags | reconciled — flags from `encoding_checklist.py` and PERTURBATION (values below). Information only: flagged tests stay in and are scored, except `duplicate_of:` and `self_baseline` tests. Omitted when empty. |
| `inv` | inverse_measure | perturbation, reconciled — `true` when the paper reported the inverse measure of the phenotype node and Step 1 reversed `ed`. Omitted when false. |
| `d` | doi | curated_edges, network, perturbation, reconciled — the single provenance field |
| `qt` | quote | curated_edges, perturbation — the WebSearch snippet sentence Step 1 or 1.5 confirmed the sign/direction from, copied verbatim; Step 1.6 looks it up in the cited paper. Absent = none recorded. |
| `v` | verification | curated_edges, perturbation — written by Step 1.6 **only** when the claim is ungrounded (`"q"`). Absent = not flagged (grounded; `evidence.json` gives the judgement). Never hand-edited. |
| `gap` | gap | curated_edges — `true` = unconfirmed edge kept to close a known mechanistic gap; it has no DOI and no `qt` and cannot enter `network.json`. Absent = false. |
| `qn` | declared_names | curated_edges — `{node: name}`: the words an ungrounded edge's `qt` uses for an endpoint whose node name Step 1.6 could not match (written by the retired Step 1.7 name check; still read by `verify_evidence.py`). Absent = none. |
| `sp` | species | perturbation, reconciled — the organism the experiment was done in, never inherited from the network species |
| `eid` | edge_id | curated_edges, network |
| `s` | source | curated_edges, network |
| `t` | target | curated_edges, network |
| `x` | sign | curated_edges, network — `1` activation, `-1` inhibition |
| `n` | node | equations, annotations |
| `ty` | type | network nodes, equations, annotations |
| `fn` | full_name | network nodes, annotations; curated_edges — top-level `{node: full name}` map written by Step 1 for the evidence reader (`full_names` in its items); for an ENVIRONMENT node, what it measures and which way is higher. Omitted when empty. |
| `src` | is_source | network nodes, equations, annotations |
| `mb` | members | network nodes — the members of a composite or family node, at least two (`PIPELINE_REFERENCE.md` → *Composite nodes*). Omitted when empty. |
| `al` | aliases | network nodes — curated nodes that are this same gene (an ortholog named for another species, another name of the locus, a homoeolog); a test on one is a test on the node (`PIPELINE_REFERENCE.md` → *Aliases*). Omitted when empty. |
| `wt` | wild_type | ENVIRONMENT nodes — the conditions, named as the tests name them in `g`, that the node's wild-type level (1.0) stands for; a test under one carries the node at 1.0 in `m` (`PIPELINE_REFERENCE.md` → *Comparison baselines*). Omitted when empty. |
| `desc` | description | annotations |
| `a` | activators | equations |
| `inh` | inhibitors | equations |
| `f` | formula | equations |
| `gid` | gate_id | network `gates` — `G001`… |
| `e` | env | network `gates` — the ENVIRONMENT node whose state opens or closes the gate |
| `on` | on | network `gates` — the condition, named as the tests name it in `g` (or the node's `wt` name), under which the gated gene or edge acts; levels are read from the evidence tests' encoding (`Agent/shared/gates.py`) |
| `ev` | evidence | network `gates` — `pair` (two same-paper tests: a change under one condition, none under the other) or `sentence` (`qt` names the route) |
| `tests` | tests | network `gates` — the two evidence test IDs of a `pair` gate |

Top-level keys (`metadata`, `nodes`, `edges`, `gates`, `papers`, `perturbations`, `parameters`,
`annotations`, `equations`) stay readable. Metadata fields for the phenotype:
`phenotype_node` and `phenotype_up` in `perturbation_dataset.json` and `curated_edges.json`
(Step 1), `phenotype_node` in `reconciled_perturbation_dataset.json`.

## Enum values

**node type (`ty`, and the `nodes` map values)**

| short | full |
|---|---|
| `G` | GENE |
| `H` | HORMONE |
| `M` | METABOLITE |
| `E` | ENVIRONMENT |
| `PC` | PROTEIN_COMPLEX |
| `R` | REGULATORY_RNA |
| `P` | PHENOTYPE |
| `PR` | PROCESS |

**expected_direction / predicted_direction / original_expected_direction (`ed`/`pd`/`ed0`)**

| short | full |
|---|---|
| `up` | increased |
| `dn` | decreased |
| `nc` | unchanged |

**comparison_baseline (`cb`)** — written in full; read case-insensitively

| value | baseline the validators simulate |
|---|---|
| `WT` | wild type (default; `wt`, `wild_type`, `wild-type` are read as `WT`) |
| `mutant` | the same gene modifiers without the treatment — the mutant alone, for rescue tests (other values such as `mutant_alone` are read the same way) |
| `epistasis` | the modifiers in `bm` |
| `condition` | wild type under the test's own `exo` and its `m` on ENVIRONMENT nodes — mutant vs wild type, both under a shared condition or deficiency (`cmb`) |

**reconciliation_type (`rt`)**

| short | full |
|---|---|
| `em` | exact_match |
| `ci` | case_insensitive |
| `fm` | family_member |
| `cc` | composite_collapse |
| `cm` | composite_member |
| `oa` | ortholog_alias |
| `ta` | treatment_analog |
| `mm` | mechanism_mapping |
| `nin` | not_in_network |
| `ctl` | control |

**perturbation_type (`pt`)** — free string; preferred short codes:

| short | full |
|---|---|
| `ko` | knockout |
| `kd` | knockdown |
| `oe` | overexpression |
| `dko` | double_knockout |
| `tko` | triple_knockout |
| `gof` | gain_of_function |
| `lof` | loss_of_function |
| `rsc` | rescue |
| `trt` | treatment |
| `dm` | double_mutant |
| `cmb` | combined |
| `ep` | epistasis |

**flags (`fl`)** — meanings in `PIPELINE_REFERENCE.md` → *Encoding flags*

| value | written by |
|---|---|
| `opposite_class`, `twin:<id>`, `duplicate_of:<id>`, `n_papers:<k>`, `baseline_suspect`, `inv`, `reference_line`, `self_baseline`, `condition_unencoded`, `shape_wording`, `environment_zero` | `encoding_checklist.py` (recomputed on every run; Step 1.6's older spelling `opposite_class_cue` in `fl` is replaced by `opposite_class`) |
| `polarity_suspect`, `paralog_suspect`, `out_of_scope:<reason>`, `reference_checked` | PERTURBATION |

**refinement fix action (`action` in `refinement/iteration_N/fixes_applied.json`)** — written in full

| value | what the fix changes |
|---|---|
| `edge_removal`, `edge_addition`, `sign_change` | an edge of the iteration's network snapshot |
| `perturbation_encoding` | how a test is encoded (`m`, `exo`, `cb`, `bm`, `ng`) |
| `test_relabel` | a test's `ed`; needs `test_id`, `doi` and a verbatim `quote`, and the old label goes to `ed0` |
| `test_exclusion` | removes a test from the iteration's tests snapshot; needs `test_id` and a `reason` |

## Evidence judgements and statuses (`data/evidence.json`)

Step 1.6 gives every edge and test one `judgement` (rules: `Agent/shared/provenance/judge.py`):

| judgement | meaning | grounded |
|---|---|---|
| `supported` | the cited sentence reports this experiment or relationship, as the paper's own result, in the claimed direction or sign | yes |
| `partial` | right direction or sign, but a related trait, a result cited from other work, an unsigned interaction, or a correlation or natural variant against an engineered perturbation | yes |
| `contradicted` | the sentence reports the opposite direction or sign | no |
| `unsupported` | the sentence does not name an entity, reports a different perturbation or trait, or no effect | no |
| `quote_absent` / `quote_unverifiable` | the quote is not in the paper's open full text / not in the abstract and no open full text exists (settled by script) | no |
| `no_quote` / `paper_not_found` / `not_read` | no `qt`; the paper could not be retrieved; no usable reader record (settled by script) | no |

and, from it, one status (`verification`), which every older reader of `evidence.json` uses:

| status | meaning | legacy name (still read) |
|---|---|---|
| `co-mentioned` | grounded (judgement supported or partial); before 2026-10: the cited paper has a sentence naming both entities | `verified` |
| `substituted` | written only by the old check (`verify_evidence.py`): a different paper naming both entities is recorded (`doi`, with the cited DOI as `previous_doi`) | `repaired` |
| `ungrounded` | nothing found; the data file carries `"v": "q"` | `quarantine` |
| `database` | written only by `kegg_ground.py`: an ungrounded edge that follows the trait species' KEGG reactions (record in `kegg`; node names are resolved by the Haiku `flashp-kegg-resolver` from script-built candidates, `resolver`; a species without a KEGG genome uses a same-genus or same-family relative's, `borrowed_genome`; a compound end may be a KEGG class compound, `compound_route` `pick_class`, and a compound-content trait node is read as its compound, `trait_as_compound`); grounded | none (atlas exports it as `verified`) |

Writers emit the new names; every reader maps the legacy ones. Other per-claim fields:
`evidence` (verbatim supporting sentence), `source_locator` (`abstract` or `full_text:<Section>`),
`tried` (lookup trail), `quote_check` — `found` / `absent` / `unverifiable` — information only,
`direction_ok` (the supporting sentence's direction agrees with the claim; information only) and
`flags` (`opposite_class_cue` on a test; `encoding_checklist.py` turns it into the `opposite_class`
flag). The metadata records `perturbation_dataset_sha256` (structure check 7).

## Derived (not stored)

| field | how it's recovered |
|---|---|
| `effect` | from `sign` (`1`→activation, `-1`→inhibition) |
| `in_model` (curated edge) | edge appears in `network.json` (match source/target/sign) |
| node degrees (in/out/total, n_activators/n_inhibitors) | recomputed from edges |
| `phenotype_node` (per test) | from `metadata.phenotype_node` |
| bibliography (title/authors/year/journal) | not in the data files, which keep the `doi` only; `evidence.json` → `papers` holds it |
