"""Instruction lint for the FLASH-P agent instructions (spec §3 safety check, §6.4).

Three jobs, all offline:

1. **Rule inventory.** Every line of the baseline instructions that states a rule
   (must / never / only / always / do not / mandatory / required / forbidden, or a
   numeric threshold) is listed once in ``rules_baseline.json``. The cleanup may keep a
   rule (``rules_disposition.json`` names the file and a snippet that must still be
   there) or remove it (with a reason). Nothing is lost silently.
2. **Dead terms.** Words that name removed files, removed tools or removed editions.
3. **References.** Scripts, agent files and command-line flags named in the
   instructions exist.

Checks 1-3 apply to a file once its cleanup task has written its disposition file,
``dispositions/<path with / as __>.json`` = ``{"file": path, "rules": {id: fate}}``,
where a fate is ``{"fate": "kept", "where": <file>, "snippet": <text>}`` or
``{"fate": "removed", "reason": <text>}``. The last task requires every file.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent                      # Flash-P_Plant
REPO = ROOT.parent                             # the trim3 git root
REPO_PREFIX = "Flash-P_Plant/Claude/"          # Historical path at BASELINE_REV
BASELINE_REV = "855e564"                       # master before Plan 2
BASELINE_FILE = HERE / "rules_baseline.json"
DISPOSITION_DIR = HERE / "dispositions"

INSTRUCTION_FILES: List[str] = [
    "CLAUDE.md",
    "Agent/BUILDER_AGENT.md",
    "Agent/EXPORT_AGENT.md",
    "Agent/JUDGE_AGENT.md",
    "Agent/LITERATURE_REVIEW_AGENT.md",
    "Agent/LITERATURE_REVIEW_JUDGE_AGENT.md",
    "Agent/MERGE_AGENT.md",
    "Agent/PERTURBATION_AGENT.md",
    "Agent/REFINEMENT_AGENT.md",
    "Agent/VALIDATOR_AGENT.md",
    "Agent/shared/LEXICON.md",
    "Agent/shared/PIPELINE_REFERENCE.md",
    ".claude/agents/flashp-builder.md",
    ".claude/agents/flashp-export.md",
    ".claude/agents/flashp-judge.md",
    ".claude/agents/flashp-literature-judge.md",
    ".claude/agents/flashp-perturbation.md",
    ".claude/agents/flashp-refinement.md",
    ".claude/agents/flashp-validator.md",
    ".claude/commands/run-flashp.md",
    ".claude/commands/run-flashp-help.md",
    ".claude/commands/run-flashp-studio.md",
]

# Instruction files written after the baseline revision: no baseline rules to account for,
# but the per-file checks (dead terms, references, pointers, shape keys) apply to them.
ADDED_FILES: List[str] = [
    "Agent/EVIDENCE_READER_AGENT.md",
    "Agent/KEGG_RESOLVER_AGENT.md",
    "Agent/RESULTS_READER_AGENT.md",
    ".claude/agents/flashp-discovery.md",
    ".claude/agents/flashp-evidence-reader.md",
    ".claude/agents/flashp-results-reader.md",
    ".claude/agents/flashp-literature.md",
    ".claude/agents/flashp-step1-worker.md",
    "Agent/ORCHESTRATOR.md",
    "Agent/NAME_SYNC_AGENT.md",
    ".claude/agents/flashp-name-sync.md",
    "Agent/MERGE_REPAIR_AGENT.md",
    ".claude/agents/flashp-merge-repair.md",
    ".claude/commands/run-flashp-trim.md",
    ".claude/commands/run-flashp-cheap.md",
    ".claude/agents/flashp-kegg-resolver.md",
]

RULE_RE = re.compile(
    r"\b(must|never|only|always|do not|don't|mandatory|forbidden|not allowed|required)\b"
    r"|[≥≤<>]=?\s*\d|\b0\.\d+\b",
    re.I)


# ---------------------------------------------------------------------------
# rule inventory
# ---------------------------------------------------------------------------
def extract_rules(text: str) -> List[Tuple[int, str]]:
    """(line number, stripped line) for every rule line outside fenced code blocks."""
    out: List[Tuple[int, str]] = []
    in_code = False
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line.strip():
            continue
        if RULE_RE.search(line):
            out.append((i, line.strip()))
    return out


def baseline_text(path: str, rev: str = BASELINE_REV) -> str:
    return subprocess.run(["git", "-C", str(REPO), "show", f"{rev}:{REPO_PREFIX}{path}"],
                          capture_output=True, text=True, check=True).stdout


def build_baseline(rev: str = BASELINE_REV) -> List[Dict]:
    rules = []
    for path in INSTRUCTION_FILES:
        for k, (line, text) in enumerate(extract_rules(baseline_text(path, rev)), 1):
            rules.append({"id": f"{path}#{k:03d}", "file": path, "line": line, "text": text})
    return rules


def write_baseline() -> int:
    rules = build_baseline()
    BASELINE_FILE.write_text(json.dumps(rules, indent=1, ensure_ascii=False) + "\n",
                             encoding="utf-8")
    return len(rules)


def load_baseline() -> List[Dict]:
    return json.loads(BASELINE_FILE.read_text(encoding="utf-8"))


def disposition_path(path: str) -> Path:
    return DISPOSITION_DIR / (path.replace("/", "__") + ".json")


def load_disposition() -> Dict:
    """``{"files_done": [...], "rules": {id: fate}}`` merged from ``dispositions/``."""
    done, rules = [], {}
    for p in sorted(DISPOSITION_DIR.glob("*.json")):
        d = json.loads(p.read_text(encoding="utf-8"))
        assert p == disposition_path(d["file"]), f"{p.name} should be named after {d['file']}"
        done.append(d["file"])
        rules.update(d["rules"])
    return {"files_done": done, "rules": rules}


def norm(s: str) -> str:
    """Case-folded, whitespace-collapsed, without markdown emphasis or code ticks."""
    return re.sub(r"\s+", " ", re.sub(r"[*`]", "", s)).strip().casefold()


# ---------------------------------------------------------------------------
# dead terms
# ---------------------------------------------------------------------------
# (pattern, files where it is allowed, why it is dead)
DEAD_TERMS: List[Tuple[str, Tuple[str, ...], str]] = [
    (r"candidate_papers", (), "removed in the Light cut"),
    (r"papers_read\.json", (), "removed in the Light cut"),
    (r"WebFetch", (), "Step 1 and 1.5 use search snippets only"),
    (r"SendUserFile", (), "not a tool the pipeline has"),
    (r"(?i)cattle|bos taurus", (), "animal edition text"),
    (r"\{(trait|phenotype)\}_network", (), "old output layout; each run writes its own run folder (run_folder.py)"),
    (r"\bv1\.0\b", (), "version in titles"),
    (r"compact\.py", (), "removed (D6)"),
    (r"export_all_csvs|export_master_csv", (), "removed dead exporters"),
    (r"cut_release|RELEASE\.md", (), "removed release tooling"),
    (r"scan_epistasis|scan_gxe|gxe_report", (), "epistasis/GxE add-ons not carried"),
    (r"curated_edges_filtered", (), "a file that never existed"),
    (r"(?i)perception gate", (), "renamed ligand gating (spec §4.6, D5): PIPELINE_REFERENCE.md → Ligand gating"),
    (r"(?i)stored as \*\*TOON\*\*|may be stored as TOON", (), "JSON-only writing (D6)"),
    (r"(?i)\bquarantin", ("Agent/shared/LEXICON.md",),
     "status renamed to ungrounded (LEXICON lists the legacy names)"),
    (r"(?i)\brepaired\b", ("Agent/shared/LEXICON.md",),
     "status renamed to substituted (LEXICON lists the legacy names)"),
    (r"(?i)(?<![`\"])\baccuracy\b(?![`\"])", (),
     "say 'fit' (D7); field names (overall_accuracy, `accuracy`, \"accuracy\") are fine"),
    (r"refined_network\.json|refined_equations\.json", (),
     "no longer written (addendum P2); the best model is refinement_report.json metadata.best_iteration"),
    (r"(?i)copy the refined network into", (),
     "export reads the best model through best_model.py; nothing is copied into network/ (addendum P2)"),
    (r"(?i)no arabidopsis data", (),
     "cross-species evidence is kept; record sp and prefer the target species (spec §4.2)"),
    (r"receptor_missing", (), "gap type replaced by sensor_or_entry_missing (spec §4.4)"),
    (r"year_range_thin|extraction_shallow", (),
     "gap types dropped: the Light files hold no year or reading-depth data (spec §4.4)"),
]


def dead_term_hits(path: str, text: str) -> List[str]:
    hits = []
    for pat, allowed, why in DEAD_TERMS:
        if path in allowed:
            continue
        for m in re.finditer(pat, text):
            line = text.count("\n", 0, m.start()) + 1
            hits.append(f"{path}:{line}: '{m.group(0)}' — {why}")
    return hits


# ---------------------------------------------------------------------------
# references
# ---------------------------------------------------------------------------
_SCRIPT_RE = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w-]+\.py)\b")
_AGENT_MD_RE = re.compile(r"\b([A-Z][A-Z_]+_AGENT\.md|PIPELINE_REFERENCE\.md|LEXICON\.md)\b")
_FLAG_RE = re.compile(r"(?<![\w-])(--[a-z][a-z-]*)")
_SKIP_DIRS = {"tests", "node_modules", "__pycache__", ".flashp_cache"}


def runtime_python_files() -> Dict[str, Path]:
    found: Dict[str, Path] = {}
    for pattern in ("*.py", "Agent/**/*.py"):
        for p in sorted(ROOT.glob(pattern)):
            if not _SKIP_DIRS.intersection(p.relative_to(ROOT).parts):
                found.setdefault(p.name, p)
    return found


def reference_problems(path: str, text: str) -> List[str]:
    scripts = runtime_python_files()
    problems = []
    for i, line in enumerate(text.splitlines(), 1):
        for m in _SCRIPT_RE.finditer(line):
            name = Path(m.group(1)).name
            src = scripts.get(name)
            if src is None:
                problems.append(f"{path}:{i}: script {m.group(1)} does not exist")
                continue
            # flags written after the script name on the same line must be its own
            code = src.read_text(encoding="utf-8", errors="replace")
            for f in _FLAG_RE.findall(line[m.end():]):
                if f"'{f}'" not in code and f'"{f}"' not in code:
                    problems.append(f"{path}:{i}: {name} has no flag {f}")
        for m in _AGENT_MD_RE.finditer(line):
            name = m.group(1)
            if not (list((ROOT / "Agent").glob(name)) or list((ROOT / "Agent/shared").glob(name))):
                problems.append(f"{path}:{i}: {name} does not exist")
    return problems


def lexicon_keys() -> set:
    text = (ROOT / "Agent/shared/LEXICON.md").read_text(encoding="utf-8")
    section = text.split("## Field keys", 1)[1].split("\n## ", 1)[0]
    return set(re.findall(r"^\|\s*`([a-z0-9_]+)`\s*\|", section, re.M))


def shape_key_problems(path: str, text: str) -> List[str]:
    """Short keys in record-array shapes (``edges:[{a,b,c}]``) must be LEXICON field keys."""
    keys = lexicon_keys()
    problems = []
    for i, line in enumerate(text.splitlines(), 1):
        for group in re.findall(r"\[\{([a-z0-9_]+(?:,[a-z0-9_]+)+)\}", line):
            for k in group.split(","):
                if k not in keys:
                    problems.append(f"{path}:{i}: shape key '{k}' is not in LEXICON.md")
    return problems


_POINTER_RE = re.compile(
    r"(CLAUDE\.md|PIPELINE_REFERENCE\.md|LEXICON\.md)`?\s*(?:→|->)\s*\*([^*\n]+)\*")
_CANONICAL = {"CLAUDE.md": "CLAUDE.md",
              "PIPELINE_REFERENCE.md": "Agent/shared/PIPELINE_REFERENCE.md",
              "LEXICON.md": "Agent/shared/LEXICON.md"}


def pointer_problems(path: str, text: str) -> List[str]:
    """``PIPELINE_REFERENCE.md → *Heading*`` must name a ``## Heading`` of that file."""
    problems = []
    for i, line in enumerate(text.splitlines(), 1):
        for fname, heading in _POINTER_RE.findall(line):
            target = (ROOT / _CANONICAL[fname]).read_text(encoding="utf-8")
            heads = {norm(h) for h in re.findall(r"^#{1,3}\s+(.+?)\s*$", target, re.M)}
            if norm(heading) not in heads:
                problems.append(f"{path}:{i}: {fname} has no heading '{heading}'")
    return problems


if __name__ == "__main__":
    print(f"wrote {write_baseline()} rules to {BASELINE_FILE}")