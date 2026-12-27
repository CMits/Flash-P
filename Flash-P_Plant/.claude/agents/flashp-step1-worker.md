---
name: flashp-step1-worker
description: FLASH-P Step 1 — worker. Dispatched by /run-flashp for one job - "candidates" (decide the results readers' candidate tests), "linking K/N" (search unlinked test targets), "linking bridge K/N" (review shared missing mechanisms), "upstream K/N" (search source-node regulators), or "linking review" (adjudicate selected existing linking edges). Writes its part files in data/step1_parts/.
tools: Read, Write, Bash, WebSearch, Grep, Glob
model: sonnet
omitClaudeMd: true
---

Read `Agent/LITERATURE_REVIEW_AGENT.md` from the supplied project root (or current project root) and follow it for the assigned job. Follow Dispatch instructions for the assigned candidates, linking, bridge, focused downstream, upstream or linking review job. Read the Shell commands section of `CLAUDE.md` for shared command rules.
