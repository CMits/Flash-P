# FLASH-P Pipeline Reference

Reference detail that agents read when a step needs it. This is the one home for each topic below;
other files point to these headings and do not restate them. Short keys and enum codes:
`LEXICON.md`.

## Equation formulas
Fixed math, the same for every node type. The ODE (log-linear) is the reported model; the algebraic rules and RWR are run for comparison (`CLAUDE.md` → *Reported method*).
```
Algebraic rules (comparison):
Node        = Activation * Inhibition * Gene_Modifier + Exogenous_Supply
Activation  = (product(max(activators, 0.01)))^(1/n_activators)    # geometric mean
Inhibition  = min(1/max(product(inhibitors), 0.1), 10.0)           # bounded inverse
Source node = Gene_Modifier + Exogenous_Supply

Gene_Modifier:    KO=0.0, KD=0.5, WT=1.0 (default), OE=2.0
Exogenous_Supply: default=0.0, treatment=1.0

Algebraic: epsilon=0.1, K=10.0, activator_floor=0.01, damping=0.7,
           direction_threshold=0.01, max_iterations=100, convergence_tolerance=0.0001
ODE:       log-linear response around wild type (the reported model), solved exactly:
           ln Node = a * sum(ln activators) - b * sum(ln inhibitors)
                     + ln(Gene_Modifier) + ln(1 + Exogenous_Supply)
           a = n * K^n / (K^n + 1)    b = n / (K^n + 1)    a knockout is simulated at 0.01
           and no longer responds to its regulators (its own inputs are cut)
           direction_threshold=0.01, K=1.0 and n=2 by default (a = b = 1)
           --sensitivity sweeps K in {0.1, 0.5, 1.0, 2.0, 5.0, 10.0} x n in {1, 2, 3, 4};
           a K, n at which a positive loop has gain >= 1 is never chosen while any grid point
           is solvable (loop_gain.py; if none is, the best is used and loop_fallback recorded)
           The Hill ODE it is derived from (dx/dt = production - x with normalised Hill terms)
           runs with --propagation hill, for comparison only.
RWR:       signed propagation, restart alpha=0.85; --sensitivity sweeps alpha in
           {0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.99}; signal threshold fixed at 0.00001
```
- These are the validators' built-in values (`flashp_validator.py`, `ode_validator.py`, `rwr_validator.py`). A `parameters` block written into the equation files is a record, not an input.
- Direction: ratio = perturbed / baseline phenotype; above 1.01 is increased, below 0.99 decreased, otherwise unchanged. The 0.01 is `DIRECTION_THRESHOLD` in `validation_common.py`, shared by the algebraic engine, the ODE engine and the Studio.
- The gene modifier applies to every node (GENE, HORMONE, METABOLITE, …), so every node can be perturbed.
- The WT baseline is 1.0 for every node (guaranteed when all inputs are 1.0).

## Equation dynamics
The ODE is the reported model (`CLAUDE.md` → *Reported method*); the algebraic rules below it are reported for comparison.

**ODE: changes add up.** Every edge passes a fixed share of its source's fold change: `a` for an activator, `−b` for an inhibitor (a = b = 1 at K = 1, n = 2; a = 0.67, b = 0.33 at K = 2, n = 1). The changes of one test add up in log space, so nothing masks, gates or switches off anything, with one exception: a knocked-out node (gene modifier 0) is fixed at 0.01 and no longer responds to its regulators. A change that reaches the trait only through a knocked-out node has no effect, so a null mutant is epistatic to the changes acting through it, and a receptor knockout blocks a supplied ligand whose every route runs through the receptor. Otherwise the difference between a test's two arms is exactly the effect of what differs between them. A knockout (ln 0.01) is a large change, but its targets still take their other inputs' shares, and a crowded node does not dilute. A knockdown, partial or dominant allele (any modifier other than 0) is not clamped.

**ODE: what it cannot reproduce.** A result where one change hides another other than through a knocked-out node: a co-receptor, knockdown or dominant-allele mutant that does not respond to supplied ligand (Trap 3), a downstream knockdown or dominant allele that is epistatic to an upstream change, and a single knockout with no phenotype because another input compensates. A null mutant that the plant shows to be epistatic but the network does not has a route around it in the network: that is a network question, not a framework limitation. These are framework limitations of the reported model; report them, don't rewire the network to force them. Where an activating and an inhibiting route compete, the larger total wins: each route contributes the product of its edges' shares (a per activation, −b per inhibition), summed over routes; at K = 1, n = 2 equal and opposite routes cancel exactly, and at large K the inhibitory share b = n / (K^n + 1) is small.

**Algebraic: geometric-mean activation dilutes.** `(a1 * a2)^(1/2)` is less than `a1` if `a2 < 1`. A node with 5 activators is harder to move than one with 1 activator, though downstream cascade amplification often compensates.

**Algebraic: bounded-inverse inhibition pushes hard.** When an inhibitor is knocked out, the inverse hits K = 10.0, a strong upward push: adding an inhibitor to a node means its KO strongly raises that node.

**Cascades.** In the ODE a route passes the product of its edges' shares: it damps where a < 1 (n = 1, or K ≤ 0.5), is length-neutral at K = 1, n = 2 (a = b = 1), and amplifies where a > 1 (the other grid points with n ≥ 2; up to ×4 per edge at K = 10, n = 4). In the algebraic rules a cascade of single-activator steps passes a change on unchanged; dilution comes from extra activators.

**Feedback loops** can oscillate (damping = 0.7 stabilises them) or fail to converge in the algebraic rules. In the ODE only a positive loop (an even number of inhibitions, mutual inhibition included; Trap 1) is a risk. Its gain is the product of its edges' shares — exactly 1 for every loop at K = 1, n = 2 (a = b = 1). At gain 1 the solve is singular and predictions through the loop are noise; above 1 the solution is the unstable state and every effect through the loop has its sign reversed; below 1 the loop amplifies what enters it by 1 / (1 − gain). The ODE sweep never chooses a K, n at which this happens while any grid point is solvable (`loop_gain.py`; the grid point is marked `loop_invalid`; if none is, the best is used and `loop_fallback` is recorded), so a positive loop also constrains the K and n of the whole network. A negative loop is always solvable: a large gain only makes the dynamics oscillate, and the steady state the model reports keeps its sign. The log-linear model has one steady state, so it cannot represent a bistable switch (`BUILDER_AGENT.md` Motif 7).

## Signal propagation traps
**Trap 1 — Positive feedback loop.** A loop with an even number of inhibitions: two nodes that activate each other (e.g. a signal and the protein that supplies or transports it, such as auxin and PIN1), two that inhibit each other (a mutual-inhibition switch), or a longer loop through intermediates. It amplifies any change that enters it, and at gain 1 or more the ODE cannot solve it (*Equation dynamics*). Fix: break the loop at its return edge — the edge pointing back upstream — so the loop's nodes are regulated but not fed back; the edge stays in `curated_edges.json`. The structure check lists every positive loop (advisory). Negative feedback stabilises and should be kept; only positive loops run away.

**Trap 2 — Single KO in a redundant family.** When a redundant family (e.g. SMXL6/7/8) is one composite node, a single-member KO must barely move that node: encoded as 0.0, the ODE fixes the composite at 0.01 and cuts its inputs (the algebraic rules floor it at 0.01), and the drop cascades into a wrong "decreased" where "unchanged" is expected. Value: *Paralog and redundancy modifiers*.

**Trap 3 — Rescue of a perception mutant.** Exogenous supply raises the ligand node whether or not the protein that perceives it works, so a receptor or signalling mutant plus ligand is predicted as rescued unless every downstream effect flows through the receptor. Mitigation: *Ligand gating*, which blocks a receptor knockout in the ODE (the reported model: the knocked-out receptor no longer responds to the ligand) and in the algebraic rules; RWR adds signals and blocks nothing. Misfits that remain are framework limitations (*Ligand gating* rule 5).

**Trap 4 — Dead-end nodes give false "unchanged" predictions.** A node with no path to the phenotype predicts "unchanged" for any perturbation. Every node must reach the phenotype (structure check 1).

**Trap 5 — `is_source`.** Nodes with no activators and no inhibitors must have `is_source: true` (environment nodes, constitutive genes, unregulated hormones). The validators do not read the flag, but structure check 4 fails when it is wrong; `--fix` repairs it.

Modelling motifs: `BUILDER_AGENT.md`.

## Ligand gating
A ligand — hormone, peptide, metabolite or ion — acts through the protein that perceives or moves it. By default the ligand's only outgoing edge goes to that receptor, sensor or transporter, and every downstream effect flows through the gated node, so knocking out the receptor blocks the response whatever amount of ligand is supplied. Use the form the literature describes:

- **Derepression** — the receptor and its co-receptor are co-inhibitors of a repressor they target for degradation: strigolactone (D14 and MAX2 ⊣ SMXL6/7/8 ⊣ BRC1), gibberellin (GID1 ⊣ DELLA), auxin (TIR1/AFB ⊣ Aux/IAA), jasmonate (COI1 ⊣ JAZ).
- **Obligate activation** — the receptor complex activates the next kinase or transcription factor: brassinosteroid (BRI1 and BAK1 → BSK1 ⊣ BIN2), flg22 (FLS2 and BAK1 → BIK1), cytokinin (AHK → AHP → type-B ARR).

**What the gate blocks.** The receptor lies on the ligand's path and the co-receptor does not: the co-receptor is a second input to the gated node, so with the co-receptor knocked out the receptor still passes the ligand's signal. A mutant plus supplied ligand is blocked as follows (minimal-network probe over the stored K, n and alpha values):

| Mutant plus supplied ligand | ODE (reported) | Algebraic | RWR |
|---|---|---|---|
| receptor knockout, either form | blocked (the knocked-out receptor is clamped) | blocked | not blocked |
| co-receptor knockout, derepression | not blocked | blocked (the bounded inverse saturates at 10) | not blocked |
| co-receptor knockout, obligate activation | not blocked | not blocked (the geometric mean still moves with the receptor) | not blocked |
| repressor or receptor raised (a stabilised or dominant allele encoded as a modifier above 1) | not blocked | not blocked | not blocked |

The ODE (log-linear) blocks a receptor knockout because a knocked-out node no longer responds to its regulators, so the gate matters in the reported model: a ligand whose effects all leave from the gated node does nothing in a receptor null. It blocks nothing else: a co-receptor knockout, a knockdown (modifier between 0 and 1) and a raised allele add their changes to the ligand's. RWR adds signals and blocks nothing. A curated direct ligand → target edge (rule 3) bypasses the receptor and lets the ligand act in every mutant in every method.

Rules:
1. One gate per receptor family — a family of redundant receptors is one node (see *Composite nodes*), not one gate per paralog.
2. Metabolites and ions enter through a transporter or sensor node (Na⁺ through HKT1;5 — node `HKT1_5`, sucrose through SWEET/SUT, nitrate through NRT1.1), never straight into a transcription factor.
3. A curated direct ligand → target edge (its own record and DOI in `curated_edges.json`) is allowed next to the gate; BUILDER lists each one in its summary, because it lets supplied ligand act in a receptor mutant. Such an edge is optional: leave it out when a test of the ligand supplied to its own receptor or signalling mutant expects no change and the edge makes that test a misfit (the misfit goes when the edge is left out), unless another test needs the edge. List each edge left out this way with its `eid` and the test.
4. Use the gated form only when the gated edge is itself curated; never invent a receptor → repressor edge that no curated record supports.
5. A mutant plus supplied ligand that the gate does not block (*What the gate blocks* above) is a framework limitation (Trap 3): a receptor or signalling mutant that is not a null (a knockdown or partial allele) still predicted as rescued after gating, a co-receptor mutant, and a stabilised or dominant allele that still responds. Report it, don't distort the network to fix it. A misfit that a direct ligand edge causes is not a framework limitation: rule 3 leaves the edge out. In particular, don't rewire the co-receptor as a step after the receptor (`Receptor → Co_receptor ⊣ Repressor`) to make it block: the co-receptor is not regulated by the receptor, its level does not follow the ligand, and a co-receptor shared by several receptors (BAK1) cannot be a step after each. Rule 4 comes first: when the receptor → co-receptor edge is curated and no repressor or transducer edge for the gate is, keep the curated chain rather than invent the gate.

## Paralog and redundancy modifiers
A knockout of a single member of a redundant gene family that the network models as one composite node uses gene modifier **0.997** (not 0.0 and not 0.667). Even 0.9 can cascade into a wrong 'decreased'. In the ODE a route multiplies the composite's change by the product of its shares, so where a > 1 even 0.997 can cross the 1% threshold (a two-edge route already does at K = 1, n = 4, at K = 2, n ≥ 3 and at K ≥ 5, n ≥ 2); such a prediction is a limit of the modifier, not of the network. Knockouts of all members use 0.0. The members come from the node's `mb` (*Composite nodes*). The modifier assumes the members are redundant; a test where such a knockout changed the phenotype shows they are not, and the remedy is the network, not the modifier: the member leaves the composite (`BUILDER_AGENT.md` §9.2). `path_check.py` marks these tests (`builder_tests.py` at Step 2, the script at Step 5), with tests that have no path in the observed direction.

## Inhibitors and agonists
- A chemical inhibitor is a knockdown of its target protein: gene modifier 0.1 on the target node in `m`, never an `exo` of 0 on a process node.
- An agonist or applied compound is exogenous supply of the node it mimics or provides, in `exo` (value 1.0).
- A deficiency or reduced supply (low nitrogen, low phosphate, calcium deficiency) is a modifier below 1.0 on the supply node in `m` (0.5), never `exo`: `exo` adds to the node's level, so `exo: 0.5` is more supply, not less.
- An ENVIRONMENT node is never encoded at 0, even for a condition's absence (darkness, no cold acclimation, no rhizobia, no vernalization): the validators simulate 0 as 0.01, a hundredfold drop that inflates every size the model reports for that condition (wild type's response to it, the Studio, the size of an interaction). The absence or lower level of a condition is 0.5; when the tests also put the same node at 0.5 for a partial reduction (low light beside darkness), the absence is 0.25, so the two stay in order. The level mostly changes sizes; it can change a direction when a test knocks out a node the condition feeds (at 0 the absence already holds that node at the knockout level). `encoding_checklist.py` flags a 0 (`environment_zero`).
- If the target protein or ligand node is not in the network, the test is not testable: Step 3 drops it.
- A test on one paralog takes its direction from the paper that tested that paralog; never copy a sibling's result. A single member of a redundant family: *Paralog and redundancy modifiers*.

| Intervention | Kind | Encoding |
|---|---|---|
| NPA (auxin efflux) | inhibitor | `m: {"PIN1": 0.1}` |
| Fluridone (phytoene desaturase) | inhibitor | `m: {"PDS": 0.1}` |
| CPTA (lycopene β-cyclase) | inhibitor | `m: {"LCYB": 0.1}` |
| Paclobutrazol (ent-kaurene oxidase, gibberellin synthesis) | inhibitor | `m: {"CYP701A": 0.1}` |
| GR24 (strigolactone analogue) | agonist | `exo: {"Strigolactone": 1.0}` |
| flg22 peptide | ligand supply | `exo: {"Flg22": 1.0}` |
| NaCl treatment | ion supply | `exo: {"Na": 1.0}` (enters through its transporter — *Ligand gating* rule 2) |
| Exogenous ABA | hormone supply | `exo: {"ABA": 1.0}` |
| Low nitrogen | deficiency | `m: {"Nitrogen": 0.5}` |
| Darkness (wild type in light); non-acclimated plants (wild type acclimated) | absent condition | `m: {"Light": 0.5}`; `m: {"Cold_Acclimation": 0.5}` — never 0 |

## Source-node share
Counted over untested source nodes: a source that a shown test perturbs (a gene with its own test, or a treatment or condition node a test names) has a test behind it and is not counted. Target 30–50% untested sources; above 50%, BUILDER pulls in curated upstream regulators or records the missing ones as residual gaps; above 60% is rejected. A tested gene is never left out to lower the share, and when the share must fall, what leaves is chosen by the evidence, never by the fit it is expected to give. The share is counted from the edges; the structure check reports the total, tested and untested shares as an advisory line, so the ceiling is applied by BUILDER and JUDGE, not by a script.

## Schema field rules
Every output file must conform to the Pydantic schemas in `Agent/shared/schemas/`; check with
`python Agent/shared/validate_schema.py --network <NET>` (all runs: `--all networks`). Common violations:

| Field | Correct | Wrong |
|-------|---------|-------|
| `ng` (network_gene) | `["PHYB"]` — always a list | `"PHYB"` (bare string) |
| `m` (gene_modifiers) | `{"PHYB": 0.0}` — always a dict | `0.0` (scalar) |
| `bm` (baseline_modifiers) | `{"MAX2": 0.0}` — always a dict | `0.0` (scalar) |
| `exo` (exogenous_supply) | `{"ABI5": 1.0}` — flat dict | `{"node": "ABI5", "value": 1.0}` (nested) |
| `exo`, none | `{}` | `null` or omitted |
| `mb` (members) | `["SMXL6", "SMXL7", "SMXL8"]` — at least two, none equal to the node itself | one member, or the node's own id |
| `al` (aliases) | `["MAX4", "ZmCCD8"]` on `RMS1` — curated nodes, none equal to the node itself or in its `mb` | the node's own id, a name not in `curated_edges.json` |
| `id` (test_id) | `"T001"` — sequential | `"phyB_ko"` (descriptive) |
| `x` (sign) | `1` or `-1` (int) | `"positive"`, `0` |
| Evidence | one DOI string (`d`) | any nested evidence object |
| Keys and enums | short form per `LEXICON.md` (`gene_modifiers`→`m`, `knockout`→`ko`) | — (long form accepted, not written) |

## Comparison baselines
| Perturbation | Compare with | `cb` |
|--------------|--------------|------|
| Single-gene KO/KD/OE | WT | `WT` |
| WT + treatment | WT without treatment | `WT` |
| Mutant + treatment (rescue) | **the mutant alone** | `mutant` |
| Double mutant | WT | `WT` |
| Mutant compared with another mutant | that mutant, encoded in `bm` | `epistasis` |
| Mutant rescued by a second mutation or a transgene, no treatment ("pep rescues flk") | the rescued mutant, encoded in `bm`; both changes in `m` | `epistasis` |
| The same mutant under two conditions ("int-c under shade vs int-c") | the mutant in the standard condition, encoded in `bm`; the mutant and the condition in `m` | `epistasis` |
| Treatment vs no treatment under a condition held in `m` (GA3 under low chilling) | WT under the condition: the condition in `m`, the treatment in `exo` (the validators drop the treatment from the baseline) | `condition` |
| Mutant vs WT, both under a condition or treatment (`cmb`) | WT under the same condition | `condition` |
| Treatment vs no treatment, both under a supplied condition (GABA under NaCl) | WT under the condition: the condition in `exo` and in `be` | `condition` |
| Rescue under a supplied condition (mutant + GR24, both under NaCl) | the mutant under the condition: the condition in `exo` and in `be` | `mutant` |

The paper's comparison, not the label, picks the row: a double mutant the paper compares with the single mutant is `epistasis` (the single mutant in `bm`), even when Step 1 labelled it a double mutant. When the paper reports both comparisons, against the single mutant or line and against wild type, use the mutant or line. `encoding_checklist.py` flags a multi-gene test written against wild type whose comparison names a mutant or line (`reference_line`).

Wild type is simulated with every ENVIRONMENT node at 1.0, so it stands for one growth condition: the conditions listed in the node's `wt` (BUILDER). Step 1 names every condition a test was run under in `g`; a condition in `wt` is encoded as its node at 1.0 in `m`, with the `cb` the test has without it (at 1.0 the node is at its wild-type level), and any other condition of that input as a change of the node (its absence at 0.5, never 0: *Inhibitors and agonists*).

A rescue applies the treatment to the mutant and asks whether it restores the phenotype: compare
with the mutant alone (`mutant`). A shared condition applies to both genotypes and the paper
compares them under it (e.g. "in the dark, jaz7 yellowed faster than wild type"): compare with
wild type under the condition (`condition`; the genes in `m`, the condition in `exo`, or in `m` on
its ENVIRONMENT node when it is a deficiency — the validators keep ENVIRONMENT-node modifiers in
the baseline, so `m: {"CCD7": 0.0, "Nitrogen": 0.5}` is compared with wild type under low
nitrogen). Every part of `g` is encoded; a test whose treatment or condition has no node is not testable. The
validators set `mutant` themselves when a test has both a treatment and a gene modifier other
than 1.0, or when its `pt` contains "rescue", unless `cb` is `condition` or `epistasis`.

## Rescue direction
A test compared with another mutant or a background line (`pt: epistasis`, `cb: epistasis`) is scored against that line, so `ed` is its direction relative to that line, never relative to wild type: `ft det1` flowers later than `det1` → `up`; a double mutant that resembles the single mutant → `nc`.

A rescue test (mutant + treatment, `cb: mutant`) is scored against the mutant alone, so `ed` is the direction of mutant + treatment relative to the mutant, never relative to wild type. If the treatment restores the wild-type phenotype, `ed` is the opposite of the mutant's own direction versus wild type (a mutant with more branches than wild type, rescued → `dn`; a mutant with fewer, rescued → `up`). If the mutant cannot perceive the treatment (a receptor or signalling mutant), expect `nc`. These rules only say which comparison the direction refers to: record what the paper reports, including partial or no rescue of a biosynthesis mutant.

## Node naming
| Type | Style | Examples |
|------|-------|----------|
| GENE | ALL_CAPS, or the crop's standard symbol | BRC1, PSY1, PHYB, OsMADS51, Rht-B1 |
| HORMONE | Title_Case | Strigolactone, Auxin, Gibberellin, ABA |
| METABOLITE | Title_Case | Sucrose, Lycopene, T6P |
| ENVIRONMENT | Title_Case; Step 1's `fn` says what a quantity measures and which way is higher | Light, Nitrogen, Photoperiod, Decapitation |
| PROCESS | Title_Case, the process as papers name it | Cell_Proliferation, Bud_Outgrowth, Grain_Filling |
| PHENOTYPE | Title_Case, oriented (`CLAUDE.md` → *Phenotype orientation*) | Plant_Height, Stay_Green, Days_To_Heading |
| PROTEIN_COMPLEX | CAPS_underscore | SMXL678, DELLA |
| REGULATORY_RNA | lowercase_prefix | miR156 |

Write GENE names in ALL_CAPS: `PHYB`, not `phyB`. Crop gene nomenclature is allowed where it is the community standard (e.g. `Sb`-prefixed or `Os`-prefixed symbols, `Rht-B1`); structure check 3's gene pattern accepts it. Apply `BUILDER_AGENT.md` §9.1 focal-species scope before placing foreign loci in the model. Prefer the requested species' supported mechanism and native name; a justified node supported only by foreign evidence keeps that species' name or carries an `ortholog_of` note in `node_annotations.json`; never give it the target species' prefix. One gene is one node: supported functionally equivalent orthologs, homoeologs and names of the same locus share the focal node and its `al` list (*Aliases*).

Structure check 3 tests names per type (gene and complex names: a letter, then letters, digits,
`_`, `.` or `-`, so `HKT1;5` is written `HKT1_5`) and flags one symbol written in two casings; it
is not auto-fixed.

## Composite nodes
A composite node stands for a redundant gene family (e.g. `SMXL678` for SMXL6, SMXL7 and SMXL8) or a gene family the network models as one node (e.g. `CKX`). It lists its members in `mb` (at least two), and every member must appear in `curated_edges.json`. Structure check 6 finds a composite edge's evidence through its members: `SMXL678 → BRC1` is grounded when any member's curated edge to BRC1 with the same sign is co-mentioned. A composite whose members are not curated fails check 6. A family or compound-class node curated in Step 1 whose members are not curated enters the network as an ordinary node with no `mb`. Step 3 maps a single-member test to the composite with the paralog modifier (`rt: cm`) and an all-member test to it with 0.0 (`rt: cc`), reading the members from `mb`. A test that knocks out some but not all members (e.g. a double mutant of a three-member family) is encoded like a single-member test — the paralog modifier (*Paralog and redundancy modifiers*), `rt: cm` — and PERTURBATION adds the judgement flag `paralog_suspect` (*Encoding flags*).

## Aliases
A node's `al` lists curated nodes that are the same gene under another name: its ortholog named for another species (`RMS1` with `al: ["MAX4", "ZmCCD8"]`), another name of the locus, or a homoeolog. Unlike a composite's members (paralogs), an alias is the node itself: Step 3 maps a test on an alias to the node with the modifier its `pt` gives (`rt: oa`; a knockout is 0.0, not the paralog modifier), and `builder_tests.py` does the same. Structure check 6 grounds the node's edges through its aliases' curated edges, as it grounds a composite through its members, and fails when an alias is not in `curated_edges.json`. Never an alias: a paralog, an ortholog whose function differs or reverses between the species, a splice isoform or engineered allele whose action differs (`BUILDER_AGENT.md` §9.1).

## Structure check
`python Agent/shared/check_network_structure.py <NET> --dry-run` runs 9 checks on the reported model — the best refinement iteration if refinement ran, else `network/network.json` (`--iteration N` audits one iteration, `--baseline` the baseline) — and must exit 0: (1) every node reaches the phenotype; (2) every edge has a well-formed DOI; (3) node names follow *Node naming*; (4) `is_source` is true exactly for nodes with no incoming edge; (5) exactly one phenotype node, matching the metadata and Step 1's `phenotype_node`, and not a negated or directional name; (6) evidence — co-mentioned and `database` (KEGG reactions, Step 1.6) edges count as grounded; fails only for an ungrounded edge whose two endpoints are both concrete (GENE, PROTEIN_COMPLEX, HORMONE, METABOLITE, REGULATORY_RNA), an edge with no evidence record, or a composite member missing from `curated_edges.json`; composite edges are matched through their members (*Composite nodes*); substituted edges, ungrounded edges touching a PROCESS, ENVIRONMENT or PHENOTYPE node, and all test statuses are reported only; (7) `data/perturbation_dataset.json` still matches the checksum Step 1.6 recorded (skipped when none was recorded); (8) every relabelled test has a `test_relabel` fix with a DOI and a verbatim quote, every exclusion has a reason, and no test disappears from an iteration without a `test_exclusion` fix (skipped when refinement did not run; `--check-quotes` also looks each quote up in its paper, information only); on every audit, the baseline too, a `duplicate_of:` flag the encoding checklist would not set blocks (unverified duplicate flags); (9) a molecular node (the concrete types above) with an edge straight into the phenotype that also reaches it through other nodes with the same net sign — the direct edge must go (`BUILDER_AGENT.md`); it blocks on the baseline and is reported only on a refinement iteration, and a direct edge whose other routes all have the opposite sign is kept and reported; for each PROCESS node it also reports, never blocking, a molecular node's direct edge into it whose other routes into it all have the opposite sign (a wiring conflict, `BUILDER_AGENT.md` §9.4). Advisory lines, never blocking: phenotype activators above 5 (guidance), positive feedback loops (Trap 1), source nodes above 60%, encoding-flag counts, and baseline network files, reconciled tests or their `iteration_0` snapshots changed after refinement started. `--fix` repairs checks 1 and 4 on `network/network.json` only; the equation files must then be regenerated. Exit 2 means the audited network file is missing, or `--fix` was asked of a refinement snapshot (pass `--baseline`).

The check is not a `settings.json` hook (the only hook is the non-blocking schema check on write);
the BUILDER runs it as its post-build self-check.

## Encoding flags
`python Agent/shared/encoding_checklist.py <NET>` runs after Step 3 writes the reconciled tests (and with `--iteration N` after REFINEMENT changes an encoding). It adds flags to `fl` and never adds, removes, renumbers or re-encodes a test:

| Flag | Meaning |
|---|---|
| `opposite_class` | Step 1.6 found only a perturbation cue of the opposite class (loss vs gain of function) near the gene in the cited text |
| `twin:<id>` | same paper and genes, opposite perturbation, opposite direction — check that one was not derived from the other |
| `duplicate_of:<id>` | identical encoding and direction to an earlier test; scored once (the validators skip the duplicate and list it). Only honoured when it matches an earlier test's encoding; any other `duplicate_of:` is ignored and blocks structure check 8 |
| `n_papers:<k>` | on the test that is kept: k distinct papers report this identical result (replication is recorded, not scored twice) |
| `baseline_suspect` | a treatment on a mutant written with `cb: WT`; the validators score it against the mutant, so `ed` must be relative to the mutant |
| `self_baseline` | the test's baseline, as the validators build it, is its own perturbed state (`validation_common.self_baseline`): "no change" under any network, so the validators do not score it. Step 3 re-encodes it (*Comparison baselines*) or drops it |
| `inv` | Step 1 reversed the direction because the paper reports the inverse measure |
| `reference_line` | a multi-gene test (two or more changed nodes that are not ENVIRONMENT nodes) written against wild type or a condition (`cb: WT` or `condition`) whose comparison names a mutant or line: the Step 1.6 reader's comparison names something other than wild type or a control, or, when the reader recorded none, `pt` is `epistasis` or the sentence compares it with one of its own genes. Step 3 re-encodes it (`cb: epistasis`, the line in `bm`, `ed` against that line) or keeps wild type and adds `reference_checked` (*Comparison baselines*). A warning until resolved |
| `reference_checked` | Step 3 read a `reference_line` test's sentence and found the paper compared it with wild type; the script no longer flags it. Information only |
| `condition_unencoded` | a combined, rescue or treatment test whose `g` names a part (gene, treatment or condition) that `m` and `exo` do not encode — usually a dropped condition; Step 3 encodes it (`cb: condition`, *Comparison baselines*) or drops the test |
| `environment_zero` | an ENVIRONMENT node at 0 in `m` or `bm`: a condition's absence written as 0, which the validators simulate as 0.01. Step 3 re-encodes it at 0.5, or 0.25 when the tests also put that node at 0.5 (*Inhibitors and agonists*). Information for the fit (the level mostly changes sizes, *Inhibitors and agonists*) |
| `shape_wording` | a composite trait (`phenotype_components` in the Step 1 metadata) whose cited sentence describes a shape — slender, round, oval or pear-shaped, a shape index such as a length-to-width ratio, or dimensions moving in opposite directions — and says nothing of the whole (size, weight, volume, small, large, heavy). The direction should come from the measure of the whole (`LITERATURE_REVIEW_AGENT.md` → *Direction of a test*); a warning, so the test drops out of the fit excluding flagged tests |

PERTURBATION adds three judgement flags: `polarity_suspect` (the cited sentence describes the inverse measure and `inv` is absent), `paralog_suspect` (`g` names one gene but the cited experiment used a multiple mutant, or the test knocks out some but not all members of a composite, or a member's test is mapped onto a family node that has no `mb`) and `out_of_scope:<reason>` (the experiment depends on a mechanism the fixed equations cannot represent: `condition_switch`, a gene whose effect reverses with a condition; `tissue_roles`, a gene with opposite effects in different tissues and one node; set from cited sentences before any prediction exists). Flagged tests stay in and are scored (except duplicates); export reports fit with and without them, and fit without the `out_of_scope` tests alone (`fit_in_scope`, `tests_out_of_scope`) beside the reported fit, which still counts them.

**Conflicting tests.** Tests whose simulations are identical — the same baseline and perturbed modifiers and supplies (`validation_common.simulation_key`) — but whose observed directions differ (two papers disagree, or the encoding cannot express what separates the experiments: tissue, timing, a condition at its wild-type level) get the same prediction from any network, so at least one misfits. The validators leave each such set out of scoring and list it in `metrics.conflicting_tests`; export counts them (`conflicting_tests_skipped`). The set is decided from the tests alone, before simulation.

**Tests compared with themselves.** A test whose baseline, as the validators build it, is its own perturbed state (`validation_common.self_baseline`) is "no change" under any network: a rescue by a second mutation written `cb: mutant` without a treatment (the validators also turn any test whose `pt` says rescue into a mutant comparison), the same mutant under two conditions written `cb: mutant`, an `epistasis` test without `bm`, a test with nothing encoded. The validators leave such tests out of scoring and list them in `metrics.self_baseline_tests`; export counts them (`self_baseline_tests_skipped`); `encoding_checklist.py` flags them `self_baseline`, and Step 3 re-encodes them (*Comparison baselines*). One kind has a single reading and is re-encoded when the tests are loaded: a treatment compared with no treatment under a condition held in `m` (`cb: condition`, no gene perturbed, no `be`) keeps the condition and drops the treatment from its baseline.

## Fit metrics
All values come from the validators' `metrics` block in the best model's results — `validation/*_results.json`, or
`refinement/iteration_N/*_results.json` when refinement ran (computed by `validation_common.py` and
`rigor_score.py`); copy them, never recompute or convert them.

- **Fit** — `metrics.changed_fit`: percent of the scored tests whose phenotype changed (expected increased or decreased) that the model predicts in that direction, at threshold 0.01. This is the reported fit: decisions, rankings, the K, n and alpha sweeps and the headline use it. Tests whose phenotype did not change are scored apart (`metrics.unchanged_fit`): whether a measured effect counts as unchanged depends on a threshold, and the model predicts some change for any gene with a path to the phenotype. `metrics.overall_accuracy` is the fit on all scored tests. Skipped, duplicate, conflicting and self-baseline tests are not scored and are listed (`skipped_tests`, `duplicate_tests`, `conflicting_tests`, `self_baseline_tests`: *Encoding flags*). Report three lines — fit (tests whose phenotype changed, `metrics.changed_fit`), fit on tests with no change (`metrics.unchanged_fit`) and fit on all tests (`metrics.overall_accuracy`) — wherever fit is reported. `fit_at_reference_threshold` and `direction_only_fit` stay in the result files. Prose and headings say "fit"; JSON field and file names (`overall_accuracy`, `accuracy_metrics.json`) are unchanged.
- **Agreement** — Cohen's κ (`cohens_kappa`) with a 95% CI (Fleiss–Cohen–Everitt; `kappa_ci_lower`, `kappa_ci_upper`) and its Landis & Koch band (`kappa_band`: below 0 below-chance, < 0.20 slight, < 0.40 fair, < 0.60 moderate, < 0.80 substantial, otherwise almost perfect); multiclass MCC (`mcc`, Gorodkin R_K).
- **Scope** (`tier2_scope`) — N nodes, E edges, T tests, T_eff = Σ complexity score, mean path length to the phenotype. Complexity score of a test = gene modifiers other than 1.0 + treatments (minimum 1).
- **FRS** (`rigor_score`, `rigor_band`) = κ × log₂(T × (N + E)). **DARS** (`dars`, `dars_band`) = κ × log₂(T_eff × (N + E)). Bands for both: < 0 below-random, 0–3 weak, 3–6 small-scale solid, 6–9 medium-scale solid, 9–12 large-scale strong, 12+ exceptional.
- **Strata** (`stratified`) — easy (complexity 1), medium (2), hard (3+): per stratum n, correct, `accuracy_pct` and κ. κ is null, with a note, when the stratum has fewer than 5 tests or all its tests share one expected or one predicted label.

Every score here is fit to the curated tests: agreement between the model and the experiments
collected in Step 1, which REFINEMENT also used to choose its fixes and the best iteration. It is
not an estimate of how the model would predict new experiments. FRS and DARS weight κ by the
number of tests and the network size, so they describe how much biology the fit covers.

Export adds, per network (Table S8 and `supplementary/Fig_Data/network_summary.csv`): fit before
and after refinement, fixed-parameter algebraic fit, best-of-three fit, tests relabelled, removed
and excluded, fit on original labels, fit excluding tests with a warning flag (`inv`, `n_papers:`,
`duplicate_of:`, `reference_checked` and `environment_zero` are information and never drop a test;
any other flag counts as a warning), the counts of duplicate tests skipped and
of replicated tests (`n_papers:`), the target-species test share and fit on target-species tests. Table S9 gives the per-stratum values.

Fan-in and the held-back check (same file): `phenotype_direct_inputs` = nodes with an edge
straight into the PHENOTYPE node in the reported network; `tests_on_direct_edge` = scored tests
whose gene is one edge from it (`path_length` 1); `fit_mediated` = fit on the scored tests two or
more edges from it. A gene wired straight to the phenotype predicts its own tests almost
trivially, so `fit_mediated` is the fairer comparison between networks. `fit_heldout_baseline` is
the baseline fit on the held-back fifth leaving out `heldout_leaked` tests: held-back tests whose
gene has an edge straight into the phenotype, in the baseline network, citing the test's own
paper (`builder_tests.leaked_held_out`); the BUILDER in effect saw those.

## Run folder layout
```
networks/<Trait>_<Sp>__<mode>_<YYYYMMDD-HHMM>/   <- <NET>, one per run (Agent/shared/run_folder.py)
  data/
    curated_edges.json                    <- every edge found {nodes:{NAME:TYPE}, edges:[{eid,s,t,x,d,qt}]}; refinement may append
    perturbation_dataset.json             <- every test found {perturbations:[{id,g,pt,ed,sp,d,qt,inv}]}
    reconciled_perturbation_dataset.json  <- testable tests mapped to nodes, with flags (Step 3)
    step1_report.json                     <- Step 1 test discovery: draft counts, discovery searches, new genes
    lit_search_log.jsonl                  <- every lit_search.py query (Steps 1, 1.5, 5): time, query, source, DOIs
    holdout.json                          <- Step 2: the fifth of the tests builder_tests.py holds back from the BUILDER (the JUDGE sees no tests)
    results_text/                         <- Step 1 Results reading: Results + figure legends per open-access paper, _index.json
    results_candidates/                   <- Step 1 Results reading: each reader's candidate tests, _table.json
    literature_judge_report.json          <- Step 1.5 gap report
    _step1_snapshot/                      <- Step 1 output before the Step 1.5 append
    evidence.json                         <- Step 1.6: judgement, status, reader record, quote check, papers
    evidence_batches/                     <- Step 1.6: reader batches, their .out.json records, retry files
    fulltext/<doi_slug>.txt               <- open-access full texts (Step 1.6)
  network/
    network.json                          <- nodes and edges used in the model (subset of curated_edges)
    algebraic_equations.json              <- formula field mandatory
    ode_equations.json
    node_annotations.json
    judge_review_iteration_1.json         <- Step 2.5 {verdict, suggestions[]}
    cytoscape/                            <- GraphML, SIF, attributes of the best model (Step 6)
    visual/                               <- HTML, SVG and PNG views of the best model (Step 6)
  validation/
    script_validation_results.json | ode_validation_results.json | rwr_validation_results.json
    ode_sensitivity_results.json | rwr_sensitivity_results.json
    accuracy_metrics.json | failure_analysis.json | method_comparison.json
    *.csv | *steady_state_dump.json
  refinement/                             <- Step 5 only (rules: CLAUDE.md, Pipeline, Step 5)
    refinement_report.json                <- metadata.best_iteration names the best model
    iteration_0/                          <- the baseline, copied by snapshot_iteration.py init
      network_snapshot.json | equations_snapshot.json | reconciled_perturbation_dataset_snapshot.json
      algebraic_validation_results.json | ode_validation_results.json | rwr_validation_results.json
      baseline_checksums.json             <- checksums of the baseline files (structure check advisory)
    iteration_N/                          <- the same files and fixes_applied.json, no checksums
  supplementary/
    Table_S1..S5, S7a..c, S8, S9 *.csv | master_test_level.csv | Fig_Data/
  pipeline_manifest.json                  <- provenance manifest
networks/Flash-P_Studio.html              <- Step 7, all networks in one file
```
The rules for `refinement/` (what is read-only after Step 4, how iterations are made and
validated, how the best model is named) are in `CLAUDE.md` → *Pipeline*, Step 5. Networks built by the original
pipeline may use older snapshot names; `best_model.py` still reads them.

Supplementary tables: S1 and S2 are everything found (edges, tests); S3–S5 and S7a–c are what the reported
model used and tested; S8 and S9 are the metrics.
