# LITERATURE REVIEW AGENT (Step 1)

## Role and goal

Step 1 builds, for one phenotype, the DOI-grounded repository of regulatory edges and perturbation
tests that every later step draws on. The orchestrator runs it as a sequence of subagents, so that
no search result ever reaches its own (main) thread (*Who does what*); each is given the
phenotype, the species, `<NET>`, and the two orientation values `phenotype_node` and
`phenotype_up` (`CLAUDE.md` → *Phenotype orientation*). Every rule in this file applies to every
one of them.

## Who does what

| Order | Agent (model) | Does | Writes |
|---|---|---|---|
| 1 | `flashp-literature`, **draft** (opus) | workflow steps 1–3: coverage checklist, knowledge-first draft, verification by search | `curated_edges.json`, `perturbation_dataset.json`, `step1_report.json` (metadata and `draft`) |
| 2 | `flashp-discovery` (opus), one per family — genetic, treatment, combination — in parallel | *Test discovery* for its family | `data/step1_parts/discovery_<family>.json` |
| 3 | orchestrator, then `flashp-results-reader` batches (haiku), then `flashp-step1-worker`, **candidates** (sonnet) | *Results reading* | readers: `data/results_candidates/`; worker: `data/step1_parts/candidates.json` |
| 4 | `flashp-step1-worker`, **linking** (sonnet), share K of N, in parallel | *Linking check* | `data/step1_parts/linking_<K>.json` |
| 5 | `flashp-step1-worker`, **upstream** (sonnet), share K of N, in parallel | *Upstream check* | `data/step1_parts/upstream_<K>.json` |
| 6 | `flashp-literature`, **finish** (opus) | *Before you finish* (no searches: the workers and Step 1.5 do them) | the two Step 1 files, `step1_report.json` |

After 2, 3, 4 and 5 the orchestrator runs `python Agent/shared/merge_step1_parts.py <NET>`, which
appends the parts to the two files and the report with sequential IDs (*Workers*). Only the
`flashp-literature` dispatches and the merge script write the two Step 1 files and
`step1_report.json`. Subagents cannot launch subagents: the orchestrator dispatches every one.

Step 1 is complete when:
1. the pathways, hubs and mutants on the coverage checklist have been investigated, with sourced mechanisms and unresolved targets recorded;
2. each *Test discovery* family has been run to its stopping rule and recorded in
   `step1_report.json`;
3. every candidate *Results reading* kept has been accepted or rejected, and the result recorded
   in `step1_report.json` → `fulltext`;
4. `linking_check.py` exits 0: every test gene with no curated route out to the network has been
   searched for what it acts on (*Linking check*), and every node `source_check.py` listed has been searched for a regulator
   (*Upstream check*);
5. the edge and test counts suit the trait's breadth (*Scale guidance*);
6. every edge and test carries a DOI taken from a search result and the search-result sentence
   that confirmed it (`qt`) — the only exception is a `gap: true` edge (*Unconfirmed edges*);
7. every test meets *Test sourcing*, and its `ed` is the direction of `phenotype_node`
   (*Direction of a test*);
8. both output files pass schema validation.

**Step 1 does NOT:** decide which edges the network uses or build it (BUILDER), reconcile tests to
network nodes (PERTURBATION), or run validation (VALIDATOR).

### Dispatch instructions

Resolve instructions and scripts from the supplied project root `<WORK>` (or the current project root when running directly). Read the assigned sections for your job in *Who does what*. All literature lead, discovery and Step 1 worker jobs follow *Test sourcing*, *Direction of a test*, workflow step 3 and `CLAUDE.md` → *Evidence standard*, *Held-out rule*, *Output shapes*, and *Shell commands*. Never read `validation/` or `refinement/`. The Results reader uses its separate `Agent/RESULTS_READER_AGENT.md` protocol.

- **Draft:** follow *Output*, *Workflow* (steps 1–3 and 8), *Building the network*, *Unconfirmed edges*, *Step 1 report* and the relevant scientific examples. Check the coverage checklist and saved search log before repeating queries; work through one biological topic at a time. Save target record IDs and evidence after each batch. Review retrieved literature for mechanisms not on the checklist, including intermediates, individual family members and feedback. Return saved counts, hubs, inputs and unresolved evidence in under 15 lines.
- **Finish:** follow *Before you finish* on merged files; return the same concise summary.
- **Discovery:** follow *Test discovery* for the assigned family, *Workers* for output, and for a focused combination mechanism review read `data/combination_mechanism_review_input.json` and follow the focused protocol in *Test discovery*. Genetic discovery begins independently of known genes; use targeted queries after finding a new gene.
- **Step 1 worker:** follow *Workers* for output and *Results reading* (steps 3–5), *Linking check* (including shared bridge and focused downstream reviews) or *Upstream check* for the assigned job. A focused linking evidence review uses archived sources only, saves numbered review files and runs no searches or scripts; the orchestrator applies it. Candidate assessment reads only the saved candidate table, draft and Results; no searches or downloads.

## Output

Two data files in `<NET>/data/`: `curated_edges.json` and `perturbation_dataset.json`, in the
shapes given in `CLAUDE.md` → *Output shapes* (keys and codes: `Agent/shared/LEXICON.md`), and
the report `step1_report.json` (*Test discovery* → *Step 1 report*).
- `d` (the DOI) is the ONLY paper field — no title, authors, year, journal, evidence sentence or
  claim. `qt` sits next to it (workflow step 3).
- Node types are stored ONCE, in `nodes`. Edges carry no per-edge source/target type, effect,
  mechanism, confidence, edge type or in-model flag. Node names follow
  `PIPELINE_REFERENCE.md` → *Node naming*, including how to name a node known only from another
  species.
- `fn` in `curated_edges.json`: each node's full name, when its node name is a symbol or an
  abbreviation — `{"DXR": "1-deoxy-D-xylulose 5-phosphate reductoisomerase", "ROS": "reactive
  oxygen species", "DEP1": "DENSE AND ERECT PANICLE 1"}`. Step 1.6's evidence reader is given it
  beside the node name, so a paper that writes the name out is matched by its words. Leave out a
  node whose name is already written out (`Pulegone`, `Cell_Proliferation`) and one whose full
  name you do not know; never guess one. Every ENVIRONMENT node gets one: for a quantity, what it
  measures and which way is higher (`"Photoperiod": "day length; higher = longer days"`,
  `"Nitrogen": "nitrogen supply; higher = more nitrogen"`); for a condition, what it is
  (`"Drought": "water deficit"`, `"Decapitation": "removal of the shoot apex"`). The reader
  uses it to tell whether short days, cold or low nitrogen are a rise or a fall of the node.
- IDs are sequential — `E001`, `E002` … and `T001`, `T002` … — never descriptive (`"phyB_ko"`).
  `x` is the integer `1` or `-1`. Node types are the LEXICON node types.
- Each test carries `sp`, the organism its experiment was done in, and `inv: true` when you
  reversed its direction (*Direction of a test*); leave `inv` out otherwise.
- `metadata`: see `CLAUDE.md` → *Metadata block*. The metadata of BOTH files also holds
  `phenotype_node` and `phenotype_up` (and `phenotype_components`, when the orchestrator gave
  any), exactly as the orchestrator gave them: BUILDER takes the
  PHENOTYPE node from the `curated_edges.json` copy, because it never reads the tests.
- Write no other files: no paper list, no batch files, no snapshots. (The scripts write
  `data/results_text/` and `data/lit_search_log.jsonl`; the results readers write
  `data/results_candidates/`; the workers write `data/step1_parts/`.)

ALL output files MUST pass schema validation. A hook runs automatically after every write and
reports any schema error; fix the structure and save again. Manual check:
`python Agent/shared/validate_schema.py <NET>/data/curated_edges.json`, and the same for
`perturbation_dataset.json` and `step1_report.json`.

## Workflow

Steps 1–3 and 8–9 are the `flashp-literature` dispatches; 4–6 are the workers (*Who does what*).

1. **Coverage checklist (from knowledge).** First decide the trait's dominant regulatory
   modality or modalities (hormonal / metabolic-flux / transport / transcriptional /
   structural-developmental / defense-stress) — do NOT assume every trait is hormone-driven. A
   pigment, metabolite-content or cell-wall trait is mostly enzymatic; a nutrient- or ion-content
   trait is often transport-driven; a flowering or architecture trait is TF/hormonal. Then write
   down the phenotype's pathways, hub genes and known mutant phenotypes from your own expertise,
   shaped by the *Completeness template*. This is your completeness target. For the draft dispatch, save this checklist in
   `step1_report.json` before the first query (see *Step 1 report*). Group related mechanisms and
   experiments under one specific topic. Each target is one directed relationship between two
   individual biological nodes (`relationship: {source, target, sign?}`) or one experimental
   contrast (`experiment: {gene, perturbation_type, direction?}`). Use the same canonical names
   as the scientific records. Include each regulator, substrate, receptor, intermediate, feedback
   and relevant perturbation separately; a genuine multi-mutant experiment is one contrast.
   Group related queries for efficiency, never group distinct claims into one target. Retain
   planned targets until resolved. A query can support several separate targets.
2. **Knowledge-first draft.** Draft the candidate edges (`source → target`, sign) and perturbation
   tests (gene, type, expected direction) from that biology, following *Building the network* and
   *Test sourcing*. Include the developmental or cellular **processes** the trait is explained
   through, where it has them, as PROCESS nodes on the route to the trait, with gene → process and
   process → phenotype edges, or a chain of processes the papers name step by step (*Process
   nodes*): for an organ's size, cell proliferation versus cell expansion; for a branch or tiller
   count, bud outgrowth.
3. **Verify each with search and take the DOI.** Confirm each edge or test from a search hit.
   First reuse relevant returned evidence; where support is missing, run a targeted query
   (e.g. `TITLE_ABS:(Ehd1 AND Hd3a) AND heading`; seeds in *Search queries*). From the hit:
   (a) confirm the **sign/direction**, (b) copy the **DOI from the search hit** into `d`, and
   (c) copy the **sentence that shows the sign/direction** into `qt`. One good review search
   often confirms several edges at once. Reuse a previously retrieved sentence when it confirms
   the new claim. Avoid identical successful queries; adapt the search to a remaining gap.
   Use gene aliases, phenotype synonyms or an alternative indexed source when the first
   query misses relevant evidence. Before stopping, scan retrieved reviews and primary
   abstracts for important regulators, processes and experiments absent from the checklist.
   Add relevant new targets and investigate them. Review planned pathways against the completeness
   template: explicitly check missing intermediates, separate gene-family members, feedback,
   alternative regulatory modalities and experimental links. Keep each evidence-confirmed edge
   even if a broader shortcut is supported. Stop a search thread when alternative
   queries yield no new relevant evidence; record any remaining target as unresolved.
   **Never invent a DOI from memory** — it must come from a search result.
   - **Search tool.** Search with `python Agent/shared/lit_search.py <NET> "<query>"`: it queries
     Europe PMC (PubMed when that finds nothing), prints each hit's DOI and its abstract as
     numbered sentences, and logs the query to `data/lit_search_log.jsonl`. Limit the key terms
     to titles and abstracts (`TITLE_ABS:(…)`); `--brief` prints only the sentences naming a
     query word. Use WebSearch when it finds nothing, or for synonyms and journals it does not
     index. Never write your own code to query a literature API.
   - `qt` is **copied, never retyped or paraphrased** — Step 1.6 looks it up in the paper
     character for character (case, spacing and quote/dash styles are forgiven; wording is not).
   - Where the snippet itself elides text, keep its `…`. Never join sentences from different
     snippets or different papers into one `qt`.
   - The `qt` must come from the same search hit as the `d`. Prefer hits that show the paper's own
     abstract (PubMed, Europe PMC, the publisher's page) over a review or news page restating it.
   - An edge kept only to close a gap (`gap: true`) may have no `qt`.
4. **Test discovery.** The draft holds the tests you already know. Run the *Test discovery*
   searches and add each experiment they turn up that meets *Test sourcing*. Discovery finds more
   tests; it never relaxes how a test is sourced.
5. **Results reading.** Have the open-access papers you cite read for further tests
   (*Results reading*).
6. **Linking and upstream checks.** Search for every test gene not yet linked to the network
   (*Linking check*), then for a regulator of each listed source node (*Upstream check*).
7. **Web access.** Do not open or download full papers yourself; full text reaches Step 1 only
   through *Results reading*. Confirm from search results only (`lit_search.py` abstracts or
   WebSearch snippets).
8. **Write incrementally.** Before the draft dispatch searches, initialize both output files
   with their metadata (including orientation), empty edge/test arrays, and the known phenotype
   node. Initialize the report with its coverage checklist and zero counts. For each topic,
   mark it active, batch the targeted searches, and save the newly confirmed edges and tests
   before starting the next topic. A saved batch must be schema-valid. Update the draft counts
   and coverage status with a concise note about any missing evidence. Do not postpone the
   writes until all searches finish or save unsourced candidate claims as confirmed records.
   At draft completion the counts are the actual saved edge/test totals, with every coverage
   target marked supported or unresolved, and each topic covered, partial or unresolved.
   A topic is covered only if all of its targets have sourced saved record IDs.
   The final lead dispatch preserves this initial
   coverage history. A worker writes its part file instead (*Workers*).
9. **Finish** with *Before you finish* (the second `flashp-literature` dispatch).

## Test sourcing

A test is an experiment reported in the cited paper: the right gene or treatment, the right
perturbation class, and the phenotype measured or a direct proxy of it. A review is acceptable only
when it states the result explicitly. Never:
- derive a test from the opposite perturbation (a knockout result does not give an overexpression test);
- give a single mutant the phenotype of a multiple mutant;
- move a result from one organ, stage or trait to another;
- record a condition-specific result without encoding its condition.

Record `sp` as the organism the experiment was done in. Evidence from another species is kept;
prefer the target species or a close relative.

To encode a condition or a genetic background, name the whole experiment in `g` — every mutant
gene and the treatment or environment, e.g. `"d14 + GR24"`, `"HKT1;5 + NaCl"` — with the matching
`pt` (`rsc`, `cmb`, `trt`); PERTURBATION maps the parts onto network nodes. The `qt` must show the
result for that experiment, not for a related one.

Name every growth condition the source states the result was obtained under, the usual one
included: `"Ghd7 oe + Long_Day"` (`cmb`), not `"Ghd7"`. Write each condition in node style, and
the same condition with the same name throughout the dataset (`Long_Day`, never `LD` in one test
and `Long_Day` in another). When the source reports the result under two conditions and they
differ ("late under long days, no change under short days"), record one test per condition; when
they agree, one test without a condition. A test whose source states no condition has none. The
network decides which condition its wild type stands for (`PIPELINE_REFERENCE.md` → *Comparison
baselines*), so never leave a condition out because it seems standard.

### Direction of a test

`ed` is the direction of `phenotype_node` as `phenotype_up` defines it (`CLAUDE.md` →
*Phenotype orientation*), compared with wild type — or, for a rescue (mutant + treatment), with the
mutant alone, or, for a mutant compared with another mutant or a background line, with that line;
then `pt` is `epistasis` (`PIPELINE_REFERENCE.md` → *Rescue direction*). When the paper gives both
(the double mutant against the single mutant and against wild type), use the mutant or line. Step 3
checks the comparison (`reference_line`).
- Read what the paper measured. If it reports the phenotype node's quantity or a direct proxy,
  copy its direction.
- If it reports the inverse measure, reverse the direction and set `inv: true`. Example: for
  `Shattering_Resistance` (up = fewer seeds shed at maturity), a mutant reported as having
  "reduced seed shattering" is `ed: up`, `inv: true`.
- `qt` stays the paper's own sentence even when you reversed the direction; `inv` records why the
  two read differently.
- A measure that is neither the phenotype, its inverse nor a direct proxy does not make a test.
  A component of the trait is not a proxy for it: grain number or grain weight does not give the
  direction of grain yield, since one can rise while the other falls.
- **A composite trait** (`phenotype_components` given: the size of one organ, set by
  dimensions such as length, width, thickness or diameter) has a direction only when the whole
  changes one way:
  - the paper reports the measure of the whole that `phenotype_up` names (organ weight, volume
    or area): take its direction;
  - otherwise, the dimensions it reports all move the same way, or one changes and the others do
    not (or are not reported): take that direction ("longer fruit" is `up`; "shorter and narrower
    leaves" is `dn`);
  - dimensions moving in opposite directions ("longer and narrower", "slender", "elongated with a
    smaller diameter") or only a shape index (length-to-width ratio, fruit shape index; round,
    oval, flat or pear-shaped) change the shape, not the size: no test, unless the same paper
    reports the measure of the whole, which then gives the direction. Judge the line as the
    paper describes it, not one sentence: a length increase for a line the same abstract calls
    slender or elongated is a shape result.
  The same holds for an edge to the PHENOTYPE node: a gene that changes only the shape gets none.
  An edge between two genes stands on its own evidence whatever the gene does to shape.
  The dimensions of one organ are not the separate traits of the rule above: a trait built from
  other traits (yield from grain number and grain weight) is not a composite here, and its
  components still give no direction.

## Test discovery

One discovery worker per family, in parallel; each runs only its own family and writes what it
finds to its part file (*Workers*). Discovery is for the experiments the draft does not know, so a
query names the trait and a kind of experiment, never a gene chosen in advance (the draft already
searched the genes it knows). Adapt these families:
- Genetic: the trait in the words papers use for a change in it, with a kind of experiment.
  First write the phrases — both directions, and the phenotype's synonyms (heading date:
  `"early heading" OR "late heading" OR "delayed heading" OR "earlier flowering"`; tiller number:
  `"more tillers" OR "increased tiller number" OR "reduced tillering" OR "fewer tillers"`) — then
  search them with each kind of experiment (`mutant OR knockout OR CRISPR`, `overexpression OR
  overexpressing OR transgenic`, `RNAi OR knockdown`, `"loss-of-function" OR "gain-of-function"`,
  natural alleles: `QTL OR "near-isogenic" OR allele`), in the species, then in one or two close
  relatives. For genetic discovery, cover loss of function, gain of function, knockdown, natural
  alleles and unchanged phenotypes where relevant: adapt to the trait and species. Search the
  target species first; include close relatives selectively and record their actual species.
  Examine all hits, including less-cited/recent papers (`--sort relevance`) and retrieve the
  full abstract when `--brief` hides the experimental contrast. Compare each candidate with the
  draft and your earlier parts using genotype, intervention, named conditions, phenotype direction,
  species and DOI. Preserve distinct experiments; avoid merely renaming an existing record.
  After broad discovery, target newly discovered genes by name to find directly supported
  signed molecular connections. Record missing links explicitly via their empty linking list.
  Log the exact query and its new test refs, including zero-result searches.
- Treatments and environment: derive the inputs from the phenotype, species and the draft's
  relevant regulatory modalities. Plan separate search threads for relevant resource or nutrient
  availability, water/stress, light/temperature regimes, hormones or other chemical interventions,
  and other physical or cultural treatments where the biology warrants them. Broaden the draft's
  inputs by searching phenotype synonyms and treatment classes; use both phenotype directions and
  explicitly reported null effects. Search the target species first. Search for the actual treatment
  and comparator, not just a condition mentioned in background prose. Use consistent input names,
  preserve reported treatment conditions and genotype, and distinguish dose, duration or stage when
  the source shows a different response. Record the actual species. Follow *Direction of a test*:
  use the measured trait or direct proxy, never a molecular response as a phenotype test. Extract
  distinct contrasts, including controls or unchanged outcomes when explicitly reported; compare with
  the draft and saved parts to avoid duplicates. Prefer treatment-only contrasts; keep explicitly
  reported genotype-by-treatment contrasts when informative, without initiating a separate genetic
  interaction search. For every newly discovered input, search for its direct molecular route to a
  node already connected to the trait. Record its name, new test refs and verified linking edges in
  `new_genes` (empty linking list if unresolved). Log every exact search, including empty results.
  Use phrases such as `TITLE_ABS:(nitrogen OR nitrate) AND TITLE_ABS:("more tillers" OR …) AND TITLE_ABS:(rice)`.
  These are examples; derive the relevant input classes for each research question.
- Combinations: plan separate search threads for double/multiple mutants and epistasis,
  suppression or enhancement by a second genetic perturbation, chemical rescue of a mutant,
  genotype-by-environment or genotype-by-treatment contrasts, and combined inputs where relevant.
  Use the draft to identify informative hubs, candidate pathways and inputs; prioritize contrasts
  that distinguish plausible mechanisms, and include broad searches for unexpected interactions.
  Adapt phenotype synonyms, interaction terms (including rescue, suppression, insensitivity and
  `"double mutant"`), and the specific regulators or inputs to the research question. Avoid an
  exhaustive pairwise search of all genes. Search the target species first; keep other-species
  contrasts with their actual `sp`, without inferring the target species has the same response.
  For every candidate, identify the full experimental genotype/interventions, the comparator,
  matched conditions, measured phenotype and observed direction from the source. Require an
  explicit comparison: never infer the direction of a double mutant from either single mutant
  or compare a rescue to wild type when the paper compares it to the untreated mutant.
  Use the existing *Direction of a test* rules and LEXICON codes: `ep` for a genetic/reference-line
  comparison, `rsc` for mutant plus chemical treatment compared to the mutant alone, `cmb` for a
  shared condition comparison, `dko`/`tko` for multiple knockouts compared to wild type when stated.
  Keep exact quoted evidence that identifies the reference contrast. Preserve each distinct gene
  modification and applied input in `g`, separated by ` + `, including explicit growth conditions;
  keep genotype aliases consistent with the draft and the actual experimental line. Record explicit
  unchanged responses. Do not treat an interaction or an observed phenotype as a signed molecular
  edge without separate evidence for the direct regulatory relationship. For each newly discovered
  gene or input (including every member of a multi-gene experiment), search the molecular route into
  the draft and use its own `new_genes` entry with test refs and linking edge refs (empty when
  unresolved). Compare against the fixed draft and prior parts to avoid duplicates. Record the
  exact query and contributed test refs, including searches that yield no new tests.

  **Focused combination mechanism review.** When comparing completed runs, accept a fixed list
  of earlier proposed relationships absent from the current draft. Treat each proposal as a
  candidate for adjudication. Read the saved original source and current draft first; search only
  where the exact claim remains uncertain or the saved evidence is insufficient. Check the named
  locus, species, measured quantity, sign, condition and whether an equivalent path already
  represents the mechanism. A net effect with the same sign does not cover a missing molecular
  intermediate. Keep a non-focal species' named locus distinct even if the draft already contains
  an ortholog; homology or earlier naming conventions cannot establish identical regulation.
  A family-level or joint perturbation effect must remain at the supported granularity: use a
  properly named group-level node when justified by joint evidence, and split effects across
  individual members only when the evidence supports each member's directional effect. A protein's
  localisation, binding or pathway interaction, activity and abundance are distinct quantities.
  Preserve a concrete signed claim when supported, revise its
  endpoints or sign only with exact evidence, and identify existing equivalent relationships by
  ID. Preserve unresolved or unsupported proposals with reasons. The controlled review leaves
  the current experimental dataset untouched and introduces only supported mechanistic edges.
  Save one `mechanism_decisions` entry per assigned candidate in the normal combination part:
  `{id, outcome: "proposed"|"revised"|"covered"|"unresolved"|"rejected", reason, refs}`.
  Proposed or revised entries reference their new edges, covered entries cite the exact existing
  `E...` record identifiers in the `existing` array, and unresolved or rejected entries carry no
  new edge refs. Review every
  candidate and save small batches; an earlier proposal is not evidence by itself.

For each hit:
- Add a test only when the snippet reports the phenotype, or a direct proxy, for that exact
  experiment (*Test sourcing*, *Direction of a test*). Take `d` and `qt` from the hit as in
  workflow step 3.
- Read every hit the search prints, not only the first few: one discovery search typically
  yields several tests. When one snippet states several results (a single and a double mutant; a
  knockout and an overexpression line), add each as its own test with that sentence as `qt`.
- Inspect each relevant hit for both the experimental contrast and the supported molecular
  mechanism, even when its experiment is already recorded. Add distinct signed relationships
  when the source supports their exact endpoints and quantities. Read the complete abstract
  when `--brief` leaves out the mechanistic sentence.
- For a test on a gene or input not yet in `curated_edges.json`, find at least one edge out of it
  — what it acts on — to a node already in `curated_edges.json` that leads to the PHENOTYPE node,
  spelled exactly as the node is, and verify it as in workflow step 3. Its regulators are worth
  adding too (*Bidirectional search*), but they do not link it, and neither does a direct edge to
  the PHENOTYPE node, which restates the test. If no such edge can be confirmed, keep the test:
  *Linking check* lists the gene and searches for what it acts on.

Run discovery searches with `lit_search.py --sort cited --brief --n 15`, which puts the
most-cited papers first — for a discovery query, the primary mutant and treatment papers — and
reads 15 hits deep, e.g.
`TITLE_ABS:("more tillers" OR "reduced tillering") AND TITLE_ABS:(mutant OR knockout OR overexpression) AND TITLE_ABS:(sorghum OR rice)`.
A query whose hits are mostly tests already in the files is worth running again with
`--sort relevance`, which reaches less-cited and newer papers.

For genetic discovery, cover the relevant experiment classes and both phenotype directions before
stopping. Continue while distinct searches yield relevant new tests or credible missing molecular
links. Stop a search thread after two distinct, appropriate queries yield no additional relevant
evidence and document the remaining gap. Use the draft's mechanisms to prioritize genuine gaps;
there is no fixed query ceiling for genetic discovery. Apply the same adaptive stopping rule to
treatment discovery, covering the relevant input classes before stopping. When a query yields only
known experiments or indirect outcomes, switch synonyms, intervention terms or ranking; inspect
complete abstracts when the brief result omits the measured response. Prioritize credible new
contrasts and missing mechanistic links over a fixed count or runtime. Apply the adaptive stopping
rule to combination discovery too: cover the pertinent interaction classes and prioritize tests
that distinguish pathways or expose context dependence. Continue particular search threads while
new independent contrasts or missing molecular links are found; stop a thread when two distinct
appropriate queries add no relevant evidence. Avoid an exhaustive search of all possible pairs.
Before returning, review discovery coverage and mechanistic linkage separately. Exhausting a broad
experiment-search thread does not complete the molecular review of the newly found components.
Use the relevant retrieved papers first, then targeted searches for the remaining independent
mechanisms. For every reported new component, save its test refs, supported links or an explicit
unresolved reason. Avoid repeating successful queries or forcing a link when evidence is missing.
Save separate schema-valid part files after each small batch (two or three queries), including
query records for zero-yield searches. Do not wait until the entire discovery pass ends. Spend
searches on different phrases and kinds of experiment. Never pad: a search that finds nothing adds nothing.

### Step 1 report

`<NET>/data/step1_report.json` (schema `Step1ReportFile`; readable keys). The draft dispatch writes
its `metadata` and `draft`; the merge script adds the workers' `discovery_queries`, `new_genes`
and `fulltext` from their part files:

```json
{"metadata": {…, "phenotype": "…", "species": "…"},
 "draft": {"edges": 40, "tests": 22,
           "coverage": [{"topic": "Pigment synthesis", "modality": "metabolic",
                         "status": "partial", "targets": [
                           {"relationship": {"source": "CHS", "target": "Chalcone", "sign": 1}, "status": "supported", "records": ["E012"]},
                           {"experiment": {"gene": "CHS", "perturbation_type": "ko"}, "status": "unresolved",
                            "note": "No direct perturbation sentence found."}]}]},
 "discovery_queries": [{"query": "<the search exactly as sent>", "family": "genetic", "tests": ["T023"]},
                       {"query": "…", "family": "treatment", "tests": []}],
 "new_genes": [{"name": "UF", "tests": ["T024"], "linking_edges": ["E061"]}]}
```

- `draft`: the edge and test counts before the first discovery search. `coverage` is the
  initial lead’s checklist of distinct topics, each with a modality and brief individual
  `targets`. Each target has one `relationship` or `experiment` as above, `status` (`planned`,
  `supported` or `unresolved`), and `records` (the exact matching saved edge/test IDs if
  supported). Leave `sign` or `direction` absent until evidence establishes it; use the same
  endpoint names or experiment `gene` and `perturbation_type` as the saved record.
  For unresolved targets, write a brief `note` describing the missing evidence.
  Topic status is `planned` before search, `active` during search, `covered` when every target
  is supported, `partial` when some remain unresolved, or `unresolved` when none is supported.
  Before returning the draft, run `python Agent/shared/validate_draft_coverage.py <NET>`.
  This checks matching endpoints or experimental contrast, IDs, DOI and quote. It leaves scientific
  evidence verification to Step 1.6. Retain the initial coverage history through later merges.
- `discovery_queries`: every discovery search, in order, including those that added nothing;
  `family` is `genetic`, `treatment` or `combination`; `tests` are the IDs it added.
- `new_genes`: each gene or input first brought in by discovery, its tests and its linking edges
  (empty when none was confirmed).
- `fulltext` (*Results reading*): `{"papers": <files read>, "candidates": <kept candidates>,
  "accepted": ["T120", …]}`, the new test IDs.

## Results reading

Mutant and treatment results are stated in full in a paper's Results, often only there. After
*Test discovery* has been merged, the open-access papers the two files cite are read for further
tests by Haiku results readers. The candidates worker assesses their records using the saved Results and the existing draft.
1. (Orchestrator) `python Agent/shared/fetch_results.py <NET>` writes
   `data/results_text/<doi>.txt` (the Results and figure legends) for each open-access paper the
   two files cite, and prints the files in batches of four.
2. (Orchestrator) Dispatch one `flashp-results-reader` per batch, all in one turn, each with
   `<NET>`, the phenotype, `phenotype_node`, `phenotype_up`, the species and its batch's file
   names. Each reads every assigned Results section and figure legend and saves one file per paper,
   including empty test lists. Record distinct experimental contrasts independently, with exact
   quoted outcome, organism and comparator; preserve separate perturbation components. Then run
   `python Agent/shared/results_candidates.py <NET> | tail -n 4`: a `not read yet` line names a
   file to dispatch a reader for; run it again after.
3. (Candidates worker) Read `data/results_candidates/_table.json` (generated in step 2),
   `perturbation_dataset.json` and the node names. Review every row with status `kept`, including
   possible overlaps. Use the local Results or figure legends for ambiguous context. Do no new searches.
4. Decide each candidate against *Test sourcing* and *Direction of a test*:
   - Require a measured phenotype in the requested orientation and an identifiable experimental
     intervention and control. Do not infer individual effects from pooled genotypes, indirect
     molecular proxies or an untreated/control comparison that the paper did not make.
   - Preserve the actual comparator, genotype, treatment and species in your decision. Correct
     gene shorthand, perturbation class and sign only when supported by the saved evidence.
     Expand multi-gene names with ` + ` when the intervention is joint; split individual contrasts
     only if individually established. Use the canonical binomial if explicitly supported.
   - Compare the actual contrast with existing tests and previously accepted candidates. Shared
     genes, DOI or direction are insufficient to declare duplication. Different environmental
     levels, treatment regimes, genotype backgrounds or control groups are distinct when they
     have independent measured outcomes, even when the direction agrees. Keep these contrasts
     with their conditions in the normal test `g` notation. If one quotation reports several
     conditions jointly, preserve the joint finding without fabricating condition-specific values.
   - Accepted tests retain the candidate's DOI and exact `qt`. Register every newly tested gene
     component in `new_genes` for later linking; do not infer edges or investigate linking here.
5. Save incremental `candidates.json`, `candidates.2.json`, etc., in batches of about 20–30
   candidate IDs (*Workers*). Include `decisions` with one record for each kept candidate:
   `{"id":"C001","outcome":"accepted","reason":"specific evidence and control judgment","refs":["t1"]}`.
   Use `duplicate` with the corresponding existing T ID or earlier t ref, or `rejected` with
   a specific scientific reason and empty refs. Assign unique test refs across files. In the
   last part include `fulltext` with the count of papers read, kept candidates and every
   accepted test ref. Read the parts back to ensure all kept IDs have one decision. The
   orchestrator's native merge performs the part check before merging.

## Linking check

A tested gene is linked when a curated edge leaves it for a node other than the PHENOTYPE node and
that node has a path of curated edges to the PHENOTYPE node: the perturbation then reaches the
phenotype through a mechanism (TGW6 → Auxin → BG1 → Grain_Size). A regulator edge into the gene
does not link it (ABA → KRP2 says what controls KRP2, not what KRP2 does), and neither does the
gene's own edge to the PHENOTYPE node, which restates its test. A gene whose edges out end at a
node with no edge onward (RBOHF → ROS, and nothing out of ROS) cannot carry its test either.
After *Results reading* has been merged, the orchestrator runs
`python Agent/shared/linking_check.py <NET> | tail -n 1`: the counts of unlinked targets, queries without a name match, and targets still pending review.
With no pending reviews the check exits 0, even if unresolved targets remain. Otherwise it
dispatches N linking workers in one turn (N = the targets pending review ÷ 12,
rounded up, at most 8), worker K with share `K/N`.

The check reconciles every tested gene component and explicitly reported input, including older
space-separated combinations and cross-species loci. A reported distinct locus requires its own
curated path; a generated species-prefix alias alone is insufficient.
Each linking worker runs `python Agent/shared/linking_check.py <NET> --batch K/N`, which lists its
share of the unlinked targets, each with its tests, why (`no curated edge`, `phenotype edge only`,
or `no path onward from X`) and whether a linking search has named it (for a dead end, named X).
Only searches run with `--tag linking` count, so run every linking search as
`python Agent/shared/lit_search.py <NET> "<query>" --tag linking --brief`. For each target without a completed review, look for what the gene, experimental input (or X) **acts on**: its targets, substrates, interaction
partners, the hormone or metabolite pool it changes, or the process its paper says it drives
(*Process nodes*). In this order:
1. Start with the cited paper and its saved Results when available; search `data/results_text/` for the target (`grep -ril` in Bash, or the Grep tool where the session has one): these are the Results
   sections *Results reading* already fetched, and the paper that characterised a gene often
   states its mechanism only there. Copy the exact confirming sentence into `qt` and use the DOI
   in the Results file header. If a local direct route is sufficient, there is no need to repeat a search.
2. Search broadly, most-cited first, so the papers that characterised the gene come first:
   `"TITLE_ABS:(<gene>) AND TITLE_ABS:(<genus or crop>)" --sort cited`, with the gene's other
   names joined by `OR` inside the first brackets (`TITLE_ABS:(GW2 OR OsGW2)`). Abstracts state a
   mechanism in their own words, so do not narrow this first search with mechanism terms.
3. Only when the broad search returns many hits that do not name a mechanism, narrow it with one
   more clause: `AND TITLE_ABS:(target* OR downstream OR interact* OR binds OR phosphorylat* OR
   ubiquitin* OR degrad* OR hydrolys* OR transport* OR biosynthe* OR signal*)`. Every extra
   `AND` clause is another chance of no hits.
For an experimental input, search the actual intervention and its established molecular or physiological effect.
Do not interpret a dose, timing, experimental control, or genetic annotation as a separate gene.
Do not create an ortholog link by assuming conservation; require evidence for the named target or an explicit identity.
Before accepting a signed edge, check the actual biological quantity named by its target.
A hormone concentration, hormone signalling activity, transport, and receptor response are
different quantities. Evidence for signalling does not establish a change in the hormone pool.
If the measured quantity is missing from the network, look for an explicit signed relationship from
that quantity to an existing mechanistic route. Use a distinct, appropriately typed node for the
actual quantity, with the supported upstream and downstream relationships. Search the bridge as
well as the source. Do not force a transport, signalling, localisation or activity result into a
concentration node just because a named hormone already exists. Distinguish different transport
regimes, species and physiological contexts where the evidence requires them.
A synthetic ligand may be mapped to its natural ligand during reconciliation; its identity as
an analogue is not evidence that it increases endogenous hormone concentration.
A rescued phenotype, pathway membership, experimental methods/constructs, a proposed mechanism,
or a correlation alone cannot establish the direction of a molecular edge. Use a sentence
reporting the named source's direct effect, or a source perturbation with a measured change in
the named target; include the actual comparator when its context matters. If this evidence
cannot be found, record the unresolved gap even when a plausible pathway is known.
A search that prints `search failed` did not reach the databases: run it again before moving on;
it does not count as searched. `no hits` is a real answer.
- Add each mechanism it confirms as an edge **out of** the gene (or X) to a node already in
  `curated_edges.json` that has a path to the PHENOTYPE node (in salt tolerance, ROS acting on
  SOS1 or HKT1; in grain size, TGW6 → Auxin). When the target is not yet a node, add it together
  with its own confirmed edge onward (GS5 ⊣ OsBAK1-7 needs OsBAK1-7's edge into brassinosteroid
  signalling). Never add an edge to the PHENOTYPE node here.

Save every 3–5 assigned targets, including those with no supported route. In each part include
`linking_decisions`, one record per reviewed target: `{"name":"<assigned target>","outcome":"proposed","reason":"specific evidence and route","refs":["e1"]}`
or `outcome: "unresolved"` with empty refs and a concise explanation of the evidence gap or ambiguity.
A proposed path must reach the phenotype through sourced intermediate relationships after merging.
If an otherwise supported source effect ends at a missing intermediate, record its exact identity
in the unresolved decision as `"bridge": {"node":"<specific biological quantity or node>",
"reason":"<supported source effect and the missing downstream step>"}`. Use the same precise
node name for equivalent quantities. Keep the evidence in the source archive. Do not invent an
edge to close the gap.
List the target with its new edges' refs in the part file's `linking`: only edges out of the gene or
its dead end, never a regulator edge into it and never an edge to the PHENOTYPE node. A gene still
unlinked after its search keeps its test, and any edge to the PHENOTYPE node that Step 1 found for
it elsewhere stays in `curated_edges.json` for the BUILDER: when nothing downstream is known, a
direct phenotype edge is the faithful record.

After the merge the orchestrator runs the check once more, and a second round of workers only if
it still lists targets pending review.

**Shared bridge review.** After ordinary linking reviews, run `linking_check.py <NET> --bridge-queue`.
It groups still-unlinked targets with a common graph dead end or explicitly identified missing
quantity. Review each common bridge together in one bounded linking round, with a worker assigned
the whole group rather than repeating independent gene searches. Read the previous decisions and
saved literature; seek the exact missing signed connection and then add only supported routes.
Write `linking_bridge_K.json` and incremental numbered parts with a new decision for every assigned
target. Merge once and reassess actual reachability. Leave unsupported bridges and targets
explicitly unresolved for the Literature Judge. Do not repeat this bridge round recursively.

**Focused downstream review of graph nodes.** Use `linking_check.py <NET> --include-network-nodes --json`
to inspect disconnected named intermediates alongside tested targets. The selected nodes may have
no test of their own. Read their incident edges and original cited evidence to identify native
species, measured quantity, and the conditions of the observed effect. Investigate common dead
ends together; search distinct routes separately. When the local evidence cannot close a route,
search the actual native locus and species, then test the most plausible specific downstream
intermediate with a targeted query. For each remaining distinct gap, record the searches
performed or the sufficient local source. Broad family queries spanning different species do
not establish that each native mechanism was investigated. Preserve collective mechanisms at the supported
granularity, and link individual members only when the source establishes their individual
effect. A shared name or orthology does not establish an interchangeable path across species.
Record an explicit decision for each assigned node. Add only supported signed steps toward an
existing downstream route; keep the actual missing step visible when the evidence is insufficient.
Keep the existing draft and experiments fixed.

### Focused linking evidence review

When an existing linking proposal is flagged for re-examination, a Sonnet worker reviews only
the selected edges against the original saved sources and the rules above. The proposed source,
target and sign must be supported by the actual experiment or explicit mechanism. Read the
source context, especially when the quotation is a fragment. The exact target quantity must
match the node definition. Preserve a direct, grounded relationship; revise its target, sign or
exact quotation when supported by the original paper; otherwise leave it unresolved. A known
compound or input-state mapping is recorded as a mapping for later encoding without creating
an endogenous pool relationship.

Read `data/linking_retest_input.json` for the selected edge records, review flags, and saved
article passages and Results file references. The curated draft provides the node definitions
and other existing paths. Use only these archived sources; no new searches, arbitrary node
creation, phenotype shortcuts, or changes to the draft. Each decision is saved in
`data/linking_retest_parts/review_1.json`, `review_2.json`, etc. in batches of about five:

```json
{"decisions":[{"eid":"E123","outcome":"retain","reason":"specific directional evidence"},
 {"eid":"E124","outcome":"revise","reason":"why the corrected target/sign/quote is supported",
  "edge":{"s":"Source","t":"Existing_Target","x":1,"d":"10.…","qt":"exact source passage"}},
 {"eid":"E125","outcome":"unresolved","reason":"specific evidence gap"},
 {"eid":"E126","outcome":"mapping","reason":"documented input or compound mapping"}]}
```

Retain and revise decisions require a verbatim source passage. A revision keeps the original
source and DOI, uses an existing target and supplies all five edge fields. Do not write a
replacement for an unresolved or mapping decision. The native `apply_linking_review.py <NET>`
validates all decisions and applies the scoped changes through the Step 1 editor; the worker
never edits the original draft. The original proposals and the full decision record are archived.

## Upstream check

A source node regulates other nodes but has no supported incoming relationship. Audit the
tested genes, regulatory RNAs, complexes and hormones and those with at least two downstream
targets. Use the usable graph: unconfirmed gaps do not make a source regulated. Environmental
inputs and other deliberately external quantities are outside this queue. The native
`python Agent/shared/source_check.py <NET>` prints the fixed source queue; split it among at
most four workers (about 12 targets per worker, cap four); one round only.

Each upstream worker uses `source_check.py <NET> --batch K/N` for its assigned targets, including
existing outgoing relationships and the tested species and experiments. Investigate only the
regulation of those named source nodes, using the following procedure.

1. Identify what the source node actually represents in the draft (locus, protein activity,
   hormone concentration, regulatory RNA or complex), and check its known aliases and species
   against the source evidence. A similar gene name or functional complementation in another
   species does not establish an identical locus or regulation.
2. Look first at the saved Results and cited papers of the source and its tests for a demonstrated
   upstream regulator. Search the literature for missing evidence with the exact gene or
   hormone and explicit synonyms. Start with a focused target/regulator query, broadening or
   narrowing by species or mechanism when needed; add trait terms only when they distinguish
   relevant hits. Use `python Agent/shared/lit_search.py <NET> "<query>" --tag upstream --brief`.
   Group independent searches in parallel. A failed search must be retried or recorded as an
   unresolved limitation, never treated as absence of evidence.
3. Require a signed direct relationship into the assigned node. A binding or interaction without
   demonstrated activation/repression, correlation, pathway membership, phenotype rescue,
   or a cross-species analogy alone does not establish the sign. A measured change in expression,
   protein activity, abundance, or hormone pool supports only that actual quantity. Hormone
   perception/signalling and hormone concentration are distinct. Avoid invented edges from
   an analogue or treatment name to the endogenous quantity. Copy the exact evidential
   sentence and DOI; where context is essential read the original saved Results.
4. Prefer an existing biologically matching regulator; declare a new regulator only when the
   evidence supports the relationship and the network lacks that actual quantity. Do not
   search newly introduced regulators in this round or add edges into unassigned nodes.
   Avoid duplicate edges or direct phenotype shortcuts.
5. A genuinely external effector, supplied non-biological input, or synthetic construct may be
   an intrinsic source. A natural plant gene remains eligible for its native-species regulatory
   evidence even if the test used heterologous overexpression or a non-focal species. Do not
   classify a native gene as intrinsic solely because of its assay, taxon or transgenic context.
   Search native-species regulators and preserve missing evidence as unresolved; only use a
   regulator from another taxon when evidence explicitly supports the relationship.
   If a supported regulator cannot be identified, preserve the gap with a specific reason.

Save after every 3–5 assigned nodes. Use native `upstream_K.json`, `upstream_K.2.json` parts and
include one `upstream_decisions` record for every source:
`{"name":"<assigned node>","outcome":"proposed","reason":"direct evidence and regulator","refs":["e1"]}`,
or `outcome: "unresolved"` / `"intrinsic_source"` with empty refs and the reason. Add only the
declared nodes and supported incoming relationships. The merge and a repeat source check show
which original targets acquired a usable regulator, and which newly created source nodes
remain for later review. Preserve the complete ledger and do not recursively extend the search.

## Unconfirmed edges

If search cannot confirm an edge or supply its DOI, leave it out — or, if it closes a known
mechanistic gap, keep it with `gap: true`, no DOI and no `qt`. Never write a placeholder DOI such
as `literature_gap`. A `gap: true` edge cannot enter `network.json` (structure check 2 needs a
DOI); it tells the BUILDER where the literature is thin.

A test that search cannot confirm is left out.

## Search queries

Weight the queries toward the trait's modality (workflow step 1). Adapt these seeds:
- Core and genes: `"{phenotype} {species} regulation review"`, `"{gene_family} {species} {phenotype} mutant"`, `"{species} {gene} knockout overexpression {phenotype} mutant"`
- By modality: `"{hormone} signaling {phenotype} {species}"` (one per relevant hormone), `"{pathway} biosynthesis {phenotype} {species}"`, `"rate-limiting enzyme {pathway} {species}"`, `"{substrate} transporter {phenotype} {species}"`
- Perception and entry: `"{ligand} receptor {species} signaling"`, `"{signal} sensor {species}"`, `"{ion or metabolite} transporter {species}"`, `"transcription factor {phenotype} {species}"`, `"light nitrogen phosphate temperature {phenotype} {species}"`
- Mechanism: `"{phenotype} {species} crosstalk"` (use `"hormone crosstalk …"` only if the trait is hormonal)
- Turnover: `"{signal or metabolite} degradation inactivation {species}"`, `"{ion} efflux sequestration {species}"`
- Upstream regulators: `"{gene} upstream regulators"`, `"{gene} promoter regulation"`, `"{gene} expression is regulated by"`
- Cross-species (conserved pathways): `"{ortholog/gene_family} {related_species} {phenotype_analog}"` — pick the species and analogous trait that fit YOUR phenotype (e.g. tillering → rice/maize; fruit traits → tomato; grain composition → wheat/maize), not a fixed pair; record `sp` as that species

## Scale guidance

Network size scales with the trait's regulatory breadth, not its fame. A trait governed by
multi-hormone crosstalk (branching, flowering time) is intrinsically larger than one governed by a
single biosynthetic, transport, or TF-cascade pathway (a pigment, a nutrient-content trait) — the
latter is often *well-studied yet compact*. Calibrate to the biology you actually find; never pad a
compact pathway with marginal edges just to hit a count.

**Step 1 target sizes by trait type (guides, not thresholds)**

| Trait type | Edges | Tests | Verification searches |
|---|---|---|---|
| Broad & well-studied (multi-pathway / hormone crosstalk) | ~80–120 | ~50–80 | ~30–40 |
| Focused & well-studied (single biosynthetic / transport / TF cascade) | ~40–70 | ~30–50 | ~20–30 |
| Moderately studied | ~50–80 | ~40–60 | ~20–30 |
| Niche | fewer | fewer | fewer; see *Unconfirmed edges* |

## Building the network

Think like a leading plant molecular biologist who has spent years on this phenotype — *whatever
its biology is*. Most traits are governed by one or two modalities (workflow step 1); you know
every enzyme, receptor, transporter, transducer and TF of them. When a source states a headline
relationship ("gibberellin promotes stem elongation", "RIN activates carotenoid synthesis in
ripening fruit", "HKT1;5 lowers leaf Na⁺"), don't write one edge — reconstruct the FULL molecular
cascade behind it (the *Completeness template*), because the simulation can only follow the steps
that are written down.

**Your instinct should be to INCLUDE, not to exclude.** Don't filter or reduce — that's the
BUILDER's job. Every mutant phenotype, treatment experiment and double/triple mutant combination
that search confirms for the phenotype and that meets *Test sourcing* goes in
`perturbation_dataset.json`; every confirmed "gene A regulates gene B" goes in `curated_edges.json`.

### Completeness template

Every input to the trait should appear as one closed chain:

```
Input_X → Sensor_or_Entry_Y → Committed_Step_Z → Output_W → Phenotype
Turnover_T ⊣ Input_X            degradation, inactivation, efflux or sequestration
Output_W → Input_X or Sensor_Y  feedback (usually negative)
```

For a signal perceived by a receptor the middle of the chain is often a gate,
`Ligand_X → Receptor_Y ⊣ Repressor_Z ⊣ Target_W → Phenotype`; curate the receptor edges
themselves, because BUILDER can gate a ligand only through curated edges (`PIPELINE_REFERENCE.md`
→ *Ligand gating*). Four short instances, one per modality — they show the shape, not a list to
copy; include only what search confirms:

**Hormone — gibberellin and plant height (rice, wheat)**
```
GA20ox → Gibberellin;  GA3ox → Gibberellin       input: synthesis
GA2ox ⊣ Gibberellin                              turnover: inactivation
Gibberellin → GID1 ⊣ DELLA (SLR1, Rht-B1)        sensor: derepression gate
DELLA ⊣ PIF → Plant_Height                       output: growth-promoting transcription factors
DELLA → GA20ox;  DELLA → GID1                    feedback
```

**Metabolic flux — carotenoids and lycopene content (tomato)**
```
DXS → GGPP;  GGPP → Phytoene;  PSY1 → Phytoene   input and committed step (PSY1)
Phytoene → Lycopene through PDS, ZDS and CRTISO  one edge from each enzyme to its product
LCYB ⊣ Lycopene;  CYCB ⊣ Lycopene                turnover: cyclisation to β-carotene
RIN → PSY1;  RIN → ACS2 → Ethylene → PSY1        output: ripening regulators
Ethylene → ACS2                                  feedback: autocatalytic ripening ethylene
Lycopene → Lycopene_Content
```

**Ion transport — Na⁺ exclusion (wheat)**
```
Salinity → Na                                    input
Na → SOS3 → SOS2 → SOS1                          sensor: Ca²⁺-sensing kinase module → efflux transporter
SOS1 ⊣ Na                                        turnover and feedback: efflux at the root surface
Na → HKT1_5;  HKT1_5 → Na_Exclusion              entry point: HKT1;5 (Nax2, Kna1) retrieves Na⁺ from the xylem
Na ⊣ Na_Exclusion                                Na⁺ not retrieved reaches the leaf
```

**Developmental — grain size and the cell-number / cell-size split (rice)**
```
GW2 ⊣ Cell_Proliferation;  GW5 ⊣ Cell_Proliferation   process: cell number in the spikelet hull
SPL16 (GW8) → Cell_Proliferation
SPL13 (GLW7) → Cell_Expansion;  GW6 → Cell_Expansion  process: cell size
Cell_Proliferation → Grain_Size;  Cell_Expansion → Grain_Size
GIF1 → Grain_Filling → Grain_Size                     process: assimilate import into the grain
```

A network that collapses any of these to one input → phenotype edge is useless for simulation.

### Process nodes

A PROCESS node (type `PR`) is a developmental, cellular or physiological activity that a paper
names as the route from its genes to the trait: `Cell_Proliferation` and `Cell_Expansion` for an
organ's size, `Bud_Outgrowth` for a tiller or branch count, `Grain_Filling` for grain weight. Draft
one wherever several of the trait's genes act through the same process: it shows the reader which
mechanism each gene works by.

- **Where it sits.** A PROCESS node sits on the route from genes to the trait. It feeds the
  phenotype, or the next step of a chain the papers name step by step: in sorghum stay-green,
  `Stg1 ⊣ Tillering → Canopy_Size ⊣ Water_Availability → Stay_Green` (the Stg loci reduce tillering,
  a smaller canopy uses less water before anthesis, and more is left for grain filling). Naming the
  reversed state does not change the node: it is always the process itself.

- **Evidence.** A process edge (`gene → process`, `process → phenotype`) is confirmed like any
  other edge, with the DOI and the verbatim sentence from a search hit. The sentence must name the
  process; a synonym counts ("cell division" for `Cell_Proliferation`, "axillary bud growth" for
  `Bud_Outgrowth`). Without such a sentence, leave the edge out.
- **One name per process.** Name it by *Node naming*. A reversed state is the same node with the
  sign reversed (bud dormancy is `Bud_Outgrowth` with `x: -1`). Never let one name stand for
  several distinct processes: cell division and cell expansion are two nodes.
- **Not a process:** the trait itself or a direct measure of it (`Heading` in a days-to-heading
  network, `Tillering` in a tiller-number network); a component the trait is computed from (grain
  number and grain weight for grain yield); a biosynthetic, transport or signalling pathway whose steps are already nodes
  describing the same quantity (`Carotenoid_Biosynthesis` beside
  PSY1, PDS and ZDS: the chain is the detail, *Completeness template*); vague words ("growth",
  "development"). By contrast, another measured trait that a paper names as a step on the route
  (tillering and canopy size in a stay-green network) is drafted as a PROCESS node.
- **Different biological quantities.** A hormone pool, its transport rate or flux, and its
  signalling response are distinct. Include specific PROCESS nodes for measured transport or
  signalling activity when evidence gives a signed connection along the phenotype route. Include
  these as individual directed relationships in the coverage checklist. Keep concentration,
  activity and spatial transport distinct even when they concern the same molecule. Do not duplicate
  a fully explicit molecular cascade with a redundant umbrella process.

### Six questions for every edge

Substitute your trait's own modality for the illustrations:
1. **"What are ALL the molecular steps between this input and this output?"** "RIN drives
   lycopene accumulation" → RIN → PSY1 and RIN → ACS2 → Ethylene → PSY1, not RIN → Lycopene.
2. **"Is the perception / entry step in the network?"** A ligand → its receptor (strigolactone →
   D14, gibberellin → GID1, flg22 → FLS2); an environmental input → its sensor (a phytochrome for
   photoperiod, as in rice heading date); a metabolite or ion → the transporter or rate-limiting
   enzyme that gates flux into the pathway (Na⁺ → HKT1;5, written `HKT1_5` as a node; GGPP → PSY1).
3. **"Are the transduction / committed-step intermediates in the network?"** Signalling: MAX2
   with D14 before SMXL, BAK1 with FLS2 before BIK1. Biosynthetic: the rate-limiting enzyme(s)
   between precursor and product (PSY1 for carotenoids).
4. **"Are the transcription factors / master regulators in the network?"** Rice heading date:
   Hd1 and Ehd1 upstream of the florigens Hd3a and RFT1, with Ghd7 repressing Ehd1. Fruit
   ripening: RIN. Branching: BRC1 (TB1 in grasses).
5. **"Are there feedback loops I should complete?"** DELLA → GA20ox (gibberellin synthesis is
   raised when signalling is low); SOS1 ⊣ Na (efflux lowers the signal that activates it).
6. **"Are there secondary / cross-talking pathways connected to the phenotype?"** A second
   hormone, an environmental input (light, N/P, temperature, photoperiod), a competing biosynthetic
   branch (LCYE beside LCYB) — if a source links it to the trait, include it.

**Name the compound in a metabolic step.** An enzyme → product or substrate → product edge needs a
sentence that names the specific compound (or the enzyme and the specific product), from
biochemistry in the trait's species or Arabidopsis where possible. Prefer the specific compound
whenever a sentence names it. When the only sentence found is about compound classes ("reduces
dihydroflavonols to leucoanthocyanidins"), the step may go onto compound-class nodes (type `M`:
`Dihydroflavonols`, `Leucoanthocyanidins`) whose `fn` names the class and lists its members known in
the species: `"fn": {"Leucoanthocyanidins": "leucoanthocyanidins (leucocyanidin, leucodelphinidin,
leucopelargonidin)"}`. Never put a class sentence on a specific compound, or a specific-compound
sentence on the class node. A sentence about another species' variant pathway (a 3-deoxy branch)
grounds nothing in this trait's pathway. Once a chain goes to class level, keep it there until a
sentence names the specific compound; never join a class node to one of its own members by an edge.

**Bidirectional search (the most-missed step).** For every gene, hormone, metabolite or ion, look
for edges in BOTH directions: what it regulates, and what regulates it (*Search queries* →
upstream regulators). BUILDER's network is constrained to use only curated edges. If PSY1 is
extracted only as `PSY1 → Phytoene` and never as `RIN → PSY1`, then PSY1 becomes a "source node"
with no upstream regulator in the eventual network, which pushes the source-node share up.

**Gene-family nodes for family-level evidence.** Prefer the member: an edge names a member gene
only when a sentence names that member. When the only sentence found is about a gene family
("Aux/IAA proteins", "ethylene receptors"), the edge may go onto a family node (`Aux_IAA`, `ETR`),
type `G` (or `PC` for a complex), whose `fn` names the family and lists its members known in the
species: `"fn": {"Aux_IAA": "Aux/IAA proteins (IAA3, IAA14, IAA19, IAA28)"}`. Never replace a member
edge that a member-level sentence supports with a family edge, and never put a member's edge on the
family node or a family sentence on a member. Step 3 maps a member's mutant test onto the family
node (`rt: fm`), where it counts as one member of a redundant family (the paralog modifier), not a
whole-family knockout; so where a member has its own tests, still look for member-level edges first.

### The ONLY edges to remove: clear shortcuts

Remove `A → C` ONLY when a full cascade `A → B → ... → C` exists with the **same mechanism** AND
the direct edge `A → C` has no independent evidence.
- Example remove: `Strigolactone → Shoot_Branching` when the full strigolactone cascade
  (`Strigolactone → D14 ⊣ SMXL678 ⊣ BRC1 → …`) is in the repository.
- Example keep: `RIN → PSY1` even though `RIN → ACS2 → Ethylene → PSY1` exists — RIN binds the
  PSY1 promoter directly, an independent mechanism with its own DOIs.
- Example keep: `SGR → Chlorophyll_Degradation` even though `SGR → NYC1 → Chlorophyll_Degradation`
  exists — a gene → process edge with its own sentence naming the process is not a shortcut
  (*Process nodes*), unless that sentence names a node on the other path as the means.
- Example remove: `DEP1 → Grain_Filling` when `DEP1 → Auxin → Grain_Filling` exists and its
  sentence reads "DEP1 regulates starch accumulation primarily through auxin and cytokinin" —
  the paper itself says the effect runs through the cascade ("through", "via", "by increasing"
  an intermediate). A sentence that only reports the process in the mutant (cell number, cell
  size) names no means: keep that edge.

**When in doubt: keep it.** The simulation handles large networks fine.

## Workers

A worker — `flashp-discovery` (job `discovery <family>`) or `flashp-step1-worker` (`candidates`,
`linking K/N`, `upstream K/N`) — is given its job besides the values every Step 1 agent gets. It
reads `curated_edges.json` for the node names (never edit it), applies this file's rules to its
job, and writes its part, `<part>` = `discovery_<family> | candidates | linking_<K> | upstream_<K>`,
to `<NET>/data/step1_parts/`. Save after each assessment batch or search (or batch of searches) that adds something,
so an interrupted worker loses little, but never rewrite what you saved: write only the records
new since the last save, to the next numbered file — `<part>.json` first, then `<part>.2.json`,
`<part>.3.json` … Each file has the shape below with its own `part`; continue the `ref` numbering
across files (`e1`–`e6` in the first, `e7` on in the second), and a list may name a ref from an
earlier file. `fulltext` goes, whole, in the last file. The merge joins a part's files in order:

```json
{"part": "discovery_genetic",
 "nodes": {"OsWOX13": "GENE"},
 "fn": {"OsWOX13": "WUSCHEL-RELATED HOMEOBOX 13"},
 "edges": [{"ref": "e1", "s": "OsWOX13", "t": "EHD1", "x": 1, "d": "10.…", "qt": "…"}],
 "tests": [{"ref": "t1", "g": "OsWOX13 oe", "pt": "oe", "ed": "dn", "sp": "Oryza sativa", "d": "10.…", "qt": "…"}],
 "discovery_queries": [{"query": "<the search exactly as sent>", "family": "genetic", "tests": ["t1"]}],
 "new_genes": [{"name": "OsWOX13", "tests": ["t1"], "linking_edges": ["e1"]}],
 "linking": [{"name": "OsCOL13", "linking_edges": ["e2"]}],
 "fulltext": {"papers": 39, "candidates": 208, "accepted": ["t2"]}}
```

- Edges and tests have the fields of the two Step 1 files except the ID: `ref` (`e1`, `t1`, …)
  is the part's own name for a record, used in the lists below it. A list may also name a record
  already in the files by its ID (`T012`, `E040`).
- `nodes`: each node a new edge introduces, with its LEXICON node type. An edge's ends are nodes
  already in `curated_edges.json`, spelled exactly as there, or nodes listed here. `fn`: the full
  name of each of them, as in *Output*.
- `discovery_queries` and `new_genes`: discovery workers (*Step 1 report*). `linking`: linking
  workers. `fulltext` and `decisions`: the candidates worker (see *Results reading*). Upstream workers write `nodes`, `fn`, `edges` and `upstream_decisions` (see *Upstream check*).
  Leave out the keys your job does not use.
- The merge gives new IDs, drops a record already in the files (an edge with the same `s`, `t`
  and `x`; a test with the same `g`, `pt`, `ed`, species and DOI), and moves the part to
  `data/step1_parts/merged/`. It adds a tested gene an edge starts from as a GENE node, but
  leaves out any edge whose other end is neither a node nor declared in some part's `nodes`.
  Before finishing, run `python Agent/shared/merge_step1_parts.py <NET> --check <any one of your part files>`
  (it checks them all) and fix every edge it lists in the file that holds it (a ref is used
  once per part, across all its files).

For discovery, linking and upstream work, batch independent searches in one turn with one
`lit_search.py` command per Bash call, followed by WebSearch as needed. Use the job-specific
flags in *Test discovery*, *Linking check* and *Upstream check*. Saved Results sections may
be searched by linking and upstream workers. Keep only the DOI and confirming sentence from
each search result. For all worker jobs, read the original perturbation file only to establish
which tests already exist. The focused review exceptions above use their own output format
and validation. For candidate assessment check that every kept ID has exactly one saved
decision and all accepted refs appear in the final fulltext list.

Return a short summary (under 10 lines): the worker job or family, searches run, edges and tests
added, and anything you were unsure about.

## Before you finish

Start from `python Agent/shared/step1_audit.py <NET>`: it lists the duplicate pairs, the shortcut
candidates (each with the other path), the tests with a missing or invalid field and the nodes no
edge uses, in a few kB. For the judgements below that need the quotes, list the records with
`--tests` or `--edges` (one line each, with the quote, page by page: `--page 2` …) or only the
ones in question with `--ids`; do not print the files with your own scripts. Make every change
in one call: write the edits to `<NET>/data/step1_edits.json` (shape: `step1_edit.py`'s
docstring) and run `python Agent/shared/step1_edit.py <NET> <NET>/data/step1_edits.json` (removals, merges of duplicate edges, field changes; it keeps `step1_report.json`
consistent and validates the three files), rather than one Edit per record.

1. **Merge duplicates.** Inspect the citations, exact locus, measured quantity and experimental
   context before consolidating an identical signed claim. Record conflicting signs and contexts
   for evidence verification; a shared endpoint pair alone cannot establish equivalence.
2. **Review shortcuts.** Inspect the original quote and the cited quotes of the alternative path
   for every candidate. Remove a shortcut only if the evidence explicitly attributes the original
   effect to that same cascade, the signs and quantities agree, and the steps are biologically
   compatible. For a gene-to-process edge, remove it only when the quote names a node on the other path as the means.
   Preserve independent direct effects, feedback, context-specific mechanisms and
   uncertain mediation. A graph path across different species is not evidence of mediation.
   Inspect the whole proposed edit batch so a removed shortcut does not depend on another removed
   edge. Never infer a new regulatory relationship from topology alone.
3. **Audit evidence and tests.** Inspect the paged edge and test records. Remove a record only for
   a clear scientific or sourcing defect demonstrated by the saved evidence; defer ambiguous cases
   to evidence verification. A valid experiment from another species, a null result, or an unlinked
   gene is eligible. Preserve distinct allele, dose, tissue, timing, comparator and interaction
   contrasts. Confirm target quantity, sign and phenotype orientation, `sp`, `ed`, and `inv`.
   Keep unresolved or mapping-dependent identities explicit for later review. Preserve all test
   records when there is no conclusive basis for an edit.
4. **Unused nodes.** Remove disconnected declarations only when no retained experiment, mapping
   decision or unresolved biological identity needs them. Record retained disconnected nodes as
   unresolved; do not create an unsupported edge to connect them.
5. **Review ledger.** Before applying edits, write `data/step1_finish_review.json` with
   `shortcuts` (one `{id, decision: "retain"|"remove"|"defer", reason}` per listed candidate),
   `test_audit` (`{reviewed: <number of original tests inspected>, notes: [...]}`),
   `edit_reasons` (one `{id, reason}` for each removed, merged or changed record or node), and
   `deferred` (specific IDs or names and questions for later verification). Save `step1_edits.json`
   even if empty, then apply it with the native editor. The editor archives the original
   three files in `data/finish_prior/`; verify the applied batch with the same command plus
   `--verify`. Record remaining issues explicitly. Check current counts, metadata and all three
   schemas, and rerun the native audit after editing. `step1_report.json`'s `draft` section
   remains the historical knowledge-first draft, so `validate_draft_coverage.py` applies only
   before the discovery workers, not to the merged Finish network.
   Run no searches here: the upstream workers have searched for regulators of source nodes, and
   the literature judge (Step 1.5) audits the network against the known biology next and closes
   the gaps it finds.

## Handoff

Next, Step 1.5 (LITERATURE REVIEW JUDGE) audits both files and appends to them; Step 1.6
(the evidence check: `evidence_prepare.py`, `flashp-evidence-reader`, `evidence_compare.py`) then
checks every claim against its cited paper (`CLAUDE.md` → *Evidence
standard*). BUILDER selects edges from `curated_edges.json` and takes the PHENOTYPE node from its
metadata; PERTURBATION works from `perturbation_dataset.json` after the BUILDER finishes.
