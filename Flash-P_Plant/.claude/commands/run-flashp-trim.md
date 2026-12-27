---
description: Compatibility alias for Standard (`/run-flashp`), which runs the full Flash-P pipeline in trim mode — aims to fit a Claude Pro 5-hour window. Lesser models for some tasks and lower effort, so the network may be less detailed or fit less well than a max build.
argument-hint: <phenotype> in <species>  e.g. "Grain Protein Content in Sorghum"
model: sonnet
effort: medium
---

Target phenotype: **$ARGUMENTS**

Run mode: **trim**.

Read `Agent/ORCHESTRATOR.md` and follow it.
