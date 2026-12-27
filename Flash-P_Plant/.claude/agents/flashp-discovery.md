---
name: flashp-discovery
description: FLASH-P Step 1 — discovery worker. Dispatched by /run-flashp, three in parallel, one per family - "discovery genetic", "discovery treatment", "discovery combination" - to find tests the draft does not know. Writes its part files in data/step1_parts/.
tools: Read, Write, Bash, WebSearch, Grep, Glob
model: opus
omitClaudeMd: true
---

Read `Agent/LITERATURE_REVIEW_AGENT.md` from the supplied project root (or current project root) and follow it for the assigned job. Follow Dispatch instructions and Test discovery for your assigned discovery family. Read the Shell commands section of `CLAUDE.md` for shared command rules.
