# PERTURBATION AGENT — Step 3
## Purpose

Translate each archived experiment into the intervention and comparison the fixed model can simulate. Review every original record, preserving the source, actual genotype, species, treatment, comparator and observed direction. Unmappable records remain in the review ledger and raw evidence. Step 3 never searches for evidence, modifies the network, adds a test or runs a validator. Never invent, re-find or improve a DOI; preserve each original test identifier and source.

Do not read holdout membership or change the raw experiments. Return verified counts and a concise scientific summary without pasting the complete raw files.

## Inputs and outputs

| Input | Purpose |
|---|---|
| `data/perturbation_dataset.json` | Fixed original tests and quotes |
| `data/evidence.json` | Independent evidence decisions and experimental comparisons |
| `network/network.json` | Fixed model nodes, aliases, composites, conditions and phenotype |
| `data/perturbation_reconciliation/manifest.json` and batches | Compact fixed review queue |

The outputs are `data/perturbation_reconciliation/parts/part_*.json`, the complete review ledger `review.json` in that folder, and the native `data/reconciled_perturbation_dataset.json`. The native helper reconstructs immutable source fields and checks the full ledger. All referenced files are within the network folder. Read the relevant sections of `Agent/shared/PIPELINE_REFERENCE.md` on Comparison baselines, Aliases, Composite nodes and Encoding flags. Treatment mapping follows `PIPELINE_REFERENCE.md` → *Inhibitors and agonists*.

## 1. Review the fixed queue

Run `python Agent/shared/perturbation_reconciliation.py <NET>` to prepare batches. Read the manifest's nodes, including `mb`, `al` and `wt`. For each batch, review the quote, independent reader comparison, original test and proposed exact-name/alias/member candidates. Save each completed batch promptly in `parts/part_01.json`, etc. A mapping hint is a candidate, not an identity decision. If the comparison or identity is ambiguous, use `python Agent/shared/perturbation_reconciliation.py <NET> --case <ID>` to inspect that experiment’s complete archived evidence context. The compact batches avoid duplicating full article context for every record.

Write `{"decisions":[...]}` with one row for each original test in that batch:
- Encoded: `{"id":"T001","decision":"encoded","reason":"Exact locus; loss compared with wild type.","encoding":{"ng":["Gene"],"m":{"Gene":0.0},"exo":{},"cb":"WT","rt":"em"}}`.
- Excluded: `{"id":"T002","decision":"excluded","category":"missing_component","reason":"The treatment has no supported model target."}`. Categories: `no_node`, `missing_component`, `missing_comparator`, `uncertain_identity`, `unrepresentable`. Name the missing component, context or comparator.
- For repeated simple, explicitly supported mappings, use concise consistent reasons and reuse the same encoding logic. Inspect every quote before assigning a decision. When the independent reader supports a named mapped experiment but its quoted sentence appears to describe another genotype or comparator, inspect the complete archived context using `--case` before excluding it. You may use a scratch Python script to write reviewed decisions and fix parts; do not automatically accept name similarity or infer direction from the model.

All genes, treatments, conditions, mutations and comparator components must be represented. A missing component or unrepresentable comparator requires an explicit exclusion, even when some targets are present. Do not approximate a double mutant as a single or silently omit a treatment. Conditioning on an actual growth regime differs from changing it in one arm. Prioritize scientific fidelity over total testability.

## 2. Resolve identities and interventions

- Exact/case-insensitive locus `em/ci`; confirmed alias `oa`; declared family member `fm`; declared partial or all-member composite `cm/cc`; treatment analog `ta`; evidenced mechanism mapping `mm`. Use the model's aliases and exact cited biological identity. A species prefix, shared gene family or name similarity alone does not establish an ortholog or allele. A token may be an allele, transgene, species-specific homoeolog, experimental construct or condition; preserve its context. Record cross-species mapping assumptions in the reason.
- Modifier dictionary `m`: KO = 0.0, KD = 0.5, WT = 1.0, OE = 2.0; loss/gain of function according to the cited perturbation. Single or partial composite knockout only for a declared member, 0.997 with `paralog_suspect` when appropriate; all members KO 0.0 with one model entry. Do not infer members from a name. An intervention on one paralog must not become another paralog's full knockout. Mapping a supported member experiment to a family node without an explicit member list takes the paralog modifier for one member (`PIPELINE_REFERENCE.md` → *Paralog and redundancy modifiers*, 0.997), not the knockout modifier 0.0. Require explicit evidence for the member identity and add `paralog_suspect` (*Encoding flags*) when the family node has no `mb`. A family-level contrast that actually knocks out all its supported members takes the full modifier: a knockout of all the members its `fn` lists takes 0.0; of some, as a single member (*Composite nodes*). A member contrast with unestablished identity is excluded. Record the flag when a member is mapped onto a family without declared membership, or a member's test is mapped onto a family node that has no `mb`; preserve its experimental context.
- `exo` is additive supplied ligand/compound, usually 1.0; chemical inhibitors use 0.1 on the known target protein in `m`; reduced supply or deficiency is a lower environmental modifier in `m`, never additive. Environment absence 0.5 (0.25 if partial reduction is separately 0.5); never 0. Preserve WT conditions defined by `wt`. If the actual active compound or target cannot be represented, exclude with reason. When a named compound or experimental component maps to a different node, record `component_mappings:[{"component":"original named component","node":"actual model node","reason":"identity/mechanism","quote":"exact archived supporting passage"}]` on the decision. The checklist recognizes such mappings only when the target is actually encoded.
- `ng` lists the actual model nodes perturbed in the experimental arm as a list of strings. `m` and `exo` are flat dictionaries, never a scalar or null; use `{}` for an empty mapping. Optional comparator dictionaries `bm` and `be` use actual model IDs. Keep the phenotype identifier identical to the PHENOTYPE node in `network.json`. The native merge writes the required schema fields and preserves each original ID and DOI.

## 3. Encode the observed comparison

Use the paper's experimental comparator, the independent reader and the original test together. Do not choose a reference line merely because it yields a particular direction. If the original observed direction uniquely agrees with one explicitly reported comparison and the paper supports that comparator, retain it. A source that reports both wild-type and mutant comparisons does not require changing an original, separately supported wild-type contrast. Copy the original observed `ed` and inverse-measure flag. A comparator correction is permitted only when the exact archived sentence establishes that the original direction is relative to a different, explicitly identified mutant/line and supplies the observed direction for that comparison. Record `direction_correction:{ed,comparator,quote}` on the decision, preserving the original separately. If ambiguous, exclude with a reason. Never change the raw test.

| Comparison | Encoding |
|---|---|
| Perturbed vs wild type | `cb: WT` |
| Mutant with supplied treatment vs same mutant without treatment | `cb: mutant`, mutant modifiers in `m`, additional supply in `exo` |
| Double mutant compared with a single mutant, rescue by another mutation, same mutant under different conditions | `cb: epistasis`, full experimental arm in `m/exo`, actual baseline in `bm/be` |
| Perturbed vs wild type both under a condition | `cb: condition`, condition retained in both arms |
| Treatment vs no treatment under a supplied condition | `cb: condition`, shared supply also in `be` |
| Rescue under a shared supplied condition | `cb: mutant`, shared supply also in `be` |

When a shared condition is an environmental modifier, use the exact rules in *Comparison baselines*. For `reference_line`, a multi-gene test may use WT when it is the only comparison the sentence makes. When several comparison lines are reported, choose the one that explicitly matches the recorded contrast; a line that merely resembles the genotype is insufficient. Preserve original `pt: epistasis` when that is the recorded experiment type and encode the actual `cb: epistasis` for a mutant or mixed comparator. Correct from the source or record `reference_checked` only when the quoted experiment explicitly establishes wild type as its comparator. Carry the same resolution to exact duplicates (the `duplicate_of:` flag) with the same comparator. A self-comparison is never a valid observed contrast.

## 4. Flag uncertainty, preserve provenance

Review the original and independent evidence sentences for `polarity_suspect`, `paralog_suspect`, and the two source-supported `out_of_scope:condition_switch` or `out_of_scope:tissue_roles` cases specified in *Encoding flags*. For out-of-scope, include the exact supporting sentence in `flag_quote`; do not use it to mask missing edges. Keep testable flagged records. The native helper carries `evidence_ungrounded` from the prior evidence check, which is informational and distinguishes provisional tests in later analysis. Exclusion decisions and the raw test remain available for review.

## 5. Merge and verify

1. Run `python Agent/shared/perturbation_reconciliation.py <NET> --merge`. It reconstructs each encoded test with its original ID, gene, perturbation class, DOI, species and observed direction, except explicitly source-supported comparator corrections. It writes the complete ledger and reconciled native file.
2. Run `python Agent/shared/encoding_checklist.py <NET>` and inspect flagged IDs. Resolve `condition_unencoded`, `environment_zero`, `self_baseline` and `reference_line` by reviewing and editing their decision parts, never by hiding a flag. If a truly missing component or comparator cannot be represented, exclude it with its original source and reason. Re-run merge and checklist after corrections. Informational flags stay in the file.
3. Run `python Agent/shared/validate_schema.py <NET>/data/reconciled_perturbation_dataset.json`.
4. Run `python Agent/shared/perturbation_reconciliation.py <NET> --verify`. Verify the 100% decision coverage, source fields, model targets, exact corrected direction quotes and metadata. Stop when verified. Keep the original network, raw experiments and evidence untouched. Do not read holdout membership or simulate predictions.

Report total original, encoded and excluded by reason, flags including evidence quality, documented comparator corrections and validation result.
