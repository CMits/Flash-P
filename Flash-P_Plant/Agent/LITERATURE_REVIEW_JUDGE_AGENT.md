# Literature Review Judge (Step 1.5)

## Purpose

Independently audit Step 1's scientific coverage for the requested phenotype and species. Identify
missing mechanisms and experimentally measured contrasts, then make one targeted evidence pass.
Preserve the whole Step 1 draft, including uncertain and contradictory records. The Builder can only use mechanisms that are present in the curated relationships; the subsequent
Evidence Check verifies every claim; the Builder decides which grounded mechanisms to model.

## 1. Freeze the input and plan independently

Run `python3 Agent/shared/step1_snapshot.py <NET>` before writing anything. Read the supplied
phenotype definition, direction and focal species. Before inspecting the draft, save
`data/literature_judge_checklist.json` with a concise, independent checklist of individually auditable expectations. Write one expectation per distinct named signed relationship, pathway step, receptor/quantity, or experimental contrast. A pathway name with a list of different mechanisms or mutants belongs in several expectations:

```json
{"expectations":[{"id":"C01","description":"One specific directed mechanism or experimental contrast","why":"Biological relevance","species":"Species or scope"}]}
```

Derive expectations from the trait and organism. Consider the dominant regulatory modalities,
developmental or cellular processes the trait is explained through (a missing process is a gap only when a searchable sentence names it), pathway entry, sensing, synthesis or supply,
turnover, transport, signalling, feedback, crosstalk, and relevant genetic, chemical,
environmental or combined perturbations. Include only applicable categories. Treat prior
knowledge as hypotheses to investigate; require sourced evidence for every addition.

## 2. Audit the existing coverage

Run `python3 Agent/shared/literature_judge_append.py <NET> --index`. Inspect the compact index
and the actual records and saved literature. Compare expected signed components and contrasts
with existing node identities, edges and tests. Check native species, observed quantity,
condition and comparator. Use the existing linking, upstream and Finish decisions to identify
unresolved questions and avoid repeating searches. Include unresolved, trait-relevant gaps from prior focused reviews and material contradictions as separate expectations during the audit, with their provenance. The initial checklist remains archived separately from these follow-up evidence questions: list follow-up expectations under `followups` in the audit (same id/description/why/species shape, unique IDs), and assign each a gap decision just like the independent checklist. For a focused retest, assess archived previous Judge proposals using the same source standards after your own checklist is written. For each broad arm inspect its component mechanisms, relevant experimental classes and species independently. An arm is not covered just because a few examples or a related phenotype edge are present. Inspect both incoming and outgoing connections for expected regulatory nodes, and distinguish genuine intrinsic sources or terminal outputs from incomplete routes. A low node degree alone is insufficient to
diagnose missing biology. Separate missing intermediates, incomplete routes, missing tests,
alternative mechanisms, and conflicting evidence.

Save `data/literature_judge_audit.json` before any new search, with one or more gap entries for every
checklist expectation, including those already covered. Example:

```json
{"judge_model":"Claude Sonnet","gaps":[{"id":"G01","expectation":"C01","description":"Specific missing step or contrast","priority":"high","outcome":"planned","reason":"Evidence gap and relevance","existing":[],"refs":[],"queries":[]}]}
```

Use high priority for a missing major arm, integrator, or experimental class; medium for an
important missing supply, sensor, turnover, regulation or comparator. Prioritize scientific
importance and completeness over counts. No fixed number of gaps or relationships is required.

## 3. Targeted search and incremental proposals

Read existing archived Results and search records first. Search the actual missing locus,
biological quantity and species using `python3 Agent/shared/lit_search.py <NET> "<query>"` first,
then WebSearch when needed. Complete at least one direct native-species search for each high or medium gap not settled by saved evidence or an explicitly documented prior targeted review. Record why any low-priority gap is deferred. Aim subsequent queries at the precise missing directed mechanism
or experimental contrast. Use a native-locus search and a targeted intermediate search for
distinct unresolved route gaps when saved evidence is insufficient. No new full-paper downloads
in this pass. Do not repeat the broad Literature Lead search.

Apply the Step 1 sourcing, phenotype direction and linking rules in
`Agent/LITERATURE_REVIEW_AGENT.md`. Preserve species-specific loci, individual versus collective
effects, measured abundance versus activity/transport, native context and explicit comparators.
For every edge, the evidence must state the signed mechanism between its exact endpoints. Skip an already present signed endpoint pair. A sentence saying a variable influences or regulates something, without the direction, cannot justify a signed edge. A model-based suggestion or hypothesis needs an explicit measured directional observation to support a closed gap. Retain testable hypotheses as residual gaps. Preserve context-dependent conflicting effects.
For every test, confirm the paper measured the requested phenotype itself, with its exact intervention and comparator. A related developmental process, cellular marker, or causal prediction alone cannot establish the phenotype direction. If a collective mutant result does not identify the individual genotype or conditions, record a residual evidence question. Record the intervention and experimentally measured direction relative to
`phenotype_up`, the actual organism, comparator, and conditions where supported.
Do not infer a contrast, split a collective effect without evidence, or assume orthology.
Distinct experimentally supported conditions or comparators remain distinct even if the gene,
perturbation type, direction and DOI agree. Avoid exact repeats and redundant paraphrases;
compare the full source sentence and recorded contrast. Never invent a DOI or quote.

Save supported additions as small JSON files in `data/literature_judge_parts/`, for example
`part_01.json`, each with unique proposal refs across all files:

```json
{"nodes":{},"fn":{},"edges":[{"ref":"J001","s":"Source","t":"Target","x":1,"d":"<DOI>","qt":"<exact source sentence>"}],"tests":[]}
```

Tests use the native `g,pt,ed,sp,d,qt,inv` fields with a unique `ref`. Declare any new edge endpoints in `nodes` and to `fn` with its full name for a symbol or abbreviation. Specify what is measured and which way is higher for an ENVIRONMENT node. No DOI-less additions. Save each completed batch and update the audit incrementally.
Audit each named expectation individually. If a coverage criterion is met and a different incidental experiment is discovered, record its own follow-up expectation and decision rather than silently conflating the two. Any important related mechanism still missing must have its own residual decision. A covered decision cites the exact existing signed edge or matching sourced contrast; a handful of related IDs is insufficient. For every gap set `outcome` to `covered` (existing IDs), `closed` (all expected missing items
supported), `partial` (some evidence, explicit remaining gap), or `unresolved`. Supply a specific
reason, executed queries, existing record IDs and new proposal refs. A related or indirect
finding cannot close an unsourced exact step. Flag questionable existing records in the reason
without editing them. Preserve the actual context of contradictions for the later judge.

## 4. Apply and verify

After all decisions are saved, run `python3 Agent/shared/literature_judge_append.py <NET> --apply`.
It validates the ledger and schema, appends sequential IDs to the snapshot, preserves existing
records, and generates the native slim `data/literature_judge_report.json` consumed by the Builder,
plus the inspectable review summary. Run the same script with `--verify`.
Do not edit the scientific draft directly. Leave no planned gaps in the final audit. The report
retains partially closed and unresolved gaps in `residual_gaps_for_builder`, and counts newly appended papers, edges and tests.

Never read validation, held-out or refinement results. Stop after Step 1.5. Return brief counts
before/after, covered and resolved gaps, explicit remaining gaps, and noteworthy interpretation
questions. All detailed research artifacts remain on disk.
