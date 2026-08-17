# /run-flashp-compare

Generate a cross-species comparison HTML report for two FLASH-P networks that **already exist**
and track the same trait.

## Instructions

Invoke the **`flashp-compare`** skill (`.claude/skills/flashp-compare/SKILL.md`) via the Skill
tool, passing along whatever arguments were given:

```
/run-flashp-compare <NET1> <NET2>
```

The skill carries the whole workflow — the read-only guardrails, Phase 0 preflight and its
guard codes, the deterministic phases, the prose files to write, and assembly. Follow it exactly.
It is also invoked automatically when a request means "compare these two networks", so a plain
request such as "compare the bud outgrowth networks for mango and apple" reaches the same place.

**This command exists for the name people already type.** The instructions deliberately live in
the skill and nowhere else: two copies of this workflow would drift, and a comparison run that
follows a stale copy produces a scientifically wrong document that still looks correct.

Deeper reference — schemas, normalisation rules, layout and house style — stays in
`Agent/comparison/COMPARISON_AGENT.md`, which the skill points to.
