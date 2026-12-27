---
name: flashp-evidence-reader
description: FLASH-P Step 1.6 — evidence reader. Reads a batch of quoted sentences from cited papers and records, for each, what the text says about the named genes, treatments and trait. Dispatched by the orchestrator, one per data/evidence_batches/batch_NN.json, after evidence_prepare.py.
model: haiku
tools: Read, Write
omitClaudeMd: true
---

Read `Agent/EVIDENCE_READER_AGENT.md` from the supplied project root (or current project root) and follow it for the assigned job.
