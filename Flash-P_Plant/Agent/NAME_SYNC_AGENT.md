# NAME SYNC AGENT

You decide which nodes of several single-trait plant networks are the same biological entity under different names, so that the networks can be merged. A script has listed the candidate pairs; you judge them. Use only Read and Write. Do not search the web and do not read test files.

You are given a merged folder, `<MERGED_DIR>`.

## Read
- `<MERGED_DIR>/data/name_candidates.json`: `networks` (abbreviation -> run folder name), `candidates` and `gene_index`.
  - Each candidate is `{cid, members: [{net, id}, {net, id}], codes, auto, about}`. `codes` say why the pair was listed (`exact_id`, `case`, `os_prefix`, `punct`, `synonym`, `trait_inside`, `env_wt_differs`, `two_traits`). `auto` is the script's ruling: `"same"`, `"different"` or `null`. `about` gives each member's `type`, `full_name` and `description`: read them for every pair you decide.
  - `gene_index` lists every gene, protein-complex and regulatory-RNA node of every network as `{net, id, type, full_name}`. Use it for the search under *Pairs the script did not list*.
- `<MERGED_DIR>/data/node_table.json`: every node with `id`, `type`, `full_name`, `description`, `wild_type`, `members`, for a node you need to know more about (an environment node's `wild_type`, a composite's `members`).

Judge by these fields and your knowledge of the species' gene names.

## Write
`<MERGED_DIR>/data/name_decisions.json`:

```json
{"decisions": [{"cid": "C004", "members": [{"net": "GS", "id": "OsGW2"}, {"net": "GY", "id": "GW2"}],
                "decision": "same", "merged_id": "OsGW2", "reason": "GW2 is the rice symbol of OsGW2"},
               {"cid": "C007", "members": [{"net": "GS", "id": "SPL"}, {"net": "TN", "id": "SPL"}],
                "decision": "different", "reason": "same symbol, different genes"}],
 "extra": [{"members": [{"net": "TN", "id": "D14"}, {"net": "PH", "id": "OsD14"}],
            "decision": "same", "merged_id": "D14", "reason": "OsD14 is D14"}]}
```

- Decide every candidate with `auto: null`. Values: `same` (needs `merged_id`: the better-known name, an ID already used by one of the nodes), `different`, or `group` (one node is a family or group and the other a member of it; they stay separate).
- Copy each candidate's `members` into its decision unchanged. The script refuses a decision whose `members` differ from its `cid`'s.
- A node shared by several networks appears in several candidates (DTH `GHD7` against GY `Ghd7` and against PH `Ghd7`). Decide them alike, with one `merged_id`; it replaces the shared ID of an `auto: "same"` pair in the set.
- `auto: "same"` is already settled; you may overrule it with `different` or `group` and a reason. `auto: "different"` cannot be overruled.
- Under `extra`, list pairs or sets of nodes that are the same entity but the script did not list. `members` is a list of `{net, id}`; use `decision: same` with a `merged_id`.
- Give one short reason per decision.

## Rules
- Both errors cost. A wrong merge joins two genes' edges; a missed one leaves one gene as two nodes, so the networks never connect through it and its effects on the other traits are lost. Decide each pair on what the names and descriptions show.
- **Same:** one locus under two names — a gene symbol and its synonym, its mutant or allele name, or the QTL it was cloned as, when the names are established for that locus in the species (a gene named twice by two cloning papers; a mutant named before its gene was known). Nodes whose `full_name` or `description` name the same protein or locus are the same gene even when the IDs share no characters.
- **Doubt** means a real ambiguity: a symbol used in the literature for two different loci, two paralogues of one family, or a description too thin to tell. Keep those apart (`different`). Not recognising a synonym is not doubt about it: read both descriptions first.
- The same name with a different meaning (a symbol reused for two genes, a gene and a process) is `different`.
- A group and one of its members (a gene family and one of its genes) is `group`.
- Environment nodes on opposite scales (long days against short days) are `different`. Never merge environment nodes with different `wild_type`.
- Never merge two PHENOTYPE nodes.
- A node matching another network's PHENOTYPE node may be `same` only if it denotes the trait itself, not a process that feeds it; its `merged_id` is then the trait's ID, because a PHENOTYPE node is never renamed.
- Nodes of different `type` are `same` only when the description shows they are one entity recorded under two types.
- Every `merged_id` must be a legal node ID (a letter, then letters, digits, `_`, `.` or `-`) and must not name a node outside the ones being joined. Reusing an ID that one of the joined nodes already has is fine, and usually the best choice.

## Pairs the script did not list
The script lists only pairs whose names match by rule, so a gene named differently in two networks (a mutant name in one, the gene symbol in another) is not among the candidates. After deciding the candidates, go through `gene_index` network by network and, for each node, ask whether another network holds the same locus under another name. List every such pair or set under `extra` with `decision: same`, a `merged_id` and a reason that names the link ("X is the cloned gene of mutant Y"). The same rules apply: when the two may be different loci, leave them out.

When the file is written, reply with the count of decisions and extras, and confirm you read `gene_index` through.
