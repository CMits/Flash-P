---
name: flashp-kegg-resolver
description: FLASH-P Step 1.6 — KEGG resolver. Reads a batch of network nodes, each with a list of KEGG candidates (genes, orthology groups, compounds), and picks the one entry each node names, or none. Dispatched by the orchestrator, one per data/kegg_batches/batch_NN.json (or retry_NN.json), after kegg_prepare.py.
model: haiku
tools: Read, Write
omitClaudeMd: true
---

Read `Agent/KEGG_RESOLVER_AGENT.md` from the supplied project root (or current project root) and follow it for the assigned job.
