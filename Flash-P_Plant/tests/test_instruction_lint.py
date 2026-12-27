"""Instruction lint (spec §3 safety check, §6.4). Files are checked once their cleanup
task writes tests/instruction_lint/dispositions/<path with / as __>.json."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "instruction_lint"))
import lint  # noqa: E402

BASELINE = lint.load_baseline()
DISPO = lint.load_disposition()
DONE = DISPO.get("files_done", [])


def _text(path: str) -> str:
    return (lint.ROOT / path).read_text(encoding="utf-8")


def test_disposition_file_names_only_known_files_and_rules():
    assert set(DONE) <= set(lint.INSTRUCTION_FILES)
    ids = {r["id"] for r in BASELINE}
    unknown = sorted(set(DISPO.get("rules", {})) - ids)
    assert not unknown, f"dispositions for rules not in the baseline: {unknown[:5]}"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_baseline_matches_the_baseline_revision():
    try:
        rebuilt = lint.build_baseline()
    except subprocess.CalledProcessError:
        pytest.skip(f"revision {lint.BASELINE_REV} not available")
    assert rebuilt == BASELINE
    historical = "\n".join(lint.baseline_text(p) for p in lint.INSTRUCTION_FILES)
    assert _baseline_script_names() == set(re.findall(r"\b([a-z_]+\.py)\b", historical))


@pytest.mark.parametrize("path", DONE)
def test_every_baseline_rule_has_a_fate(path):
    rules = DISPO.get("rules", {})
    missing = [r["id"] for r in BASELINE if r["file"] == path and r["id"] not in rules]
    assert not missing, f"{len(missing)} rule(s) of {path} have no disposition: {missing[:5]}"


@pytest.mark.parametrize("path", DONE)
def test_kept_rules_are_still_where_the_ledger_says(path):
    problems = []
    for r in BASELINE:
        if r["file"] != path:
            continue
        d = DISPO["rules"].get(r["id"])
        if d is None:
            continue                      # reported by test_every_baseline_rule_has_a_fate
        if d["fate"] == "kept":
            snippet = lint.norm(d["snippet"])
            if len(snippet) < 15:
                problems.append(f"{r['id']}: snippet under 15 characters")
            elif snippet not in lint.norm(_text(d["where"])):
                problems.append(f"{r['id']}: '{d['snippet'][:60]}' not found in {d['where']}")
        elif d["fate"] == "removed":
            if len(d.get("reason", "").strip()) < 10:
                problems.append(f"{r['id']}: removed without a reason")
        else:
            problems.append(f"{r['id']}: unknown fate {d['fate']!r}")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("path", DONE + lint.ADDED_FILES)
def test_no_dead_terms(path):
    hits = lint.dead_term_hits(path, _text(path))
    assert not hits, "\n".join(hits)


@pytest.mark.parametrize("path", DONE + lint.ADDED_FILES)
def test_referenced_scripts_flags_and_agent_files_exist(path):
    problems = lint.reference_problems(path, _text(path))
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("path", DONE + lint.ADDED_FILES)
def test_pointers_name_real_headings(path):
    problems = lint.pointer_problems(path, _text(path))
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("path", DONE + lint.ADDED_FILES)
def test_shape_keys_are_lexicon_keys(path):
    problems = lint.shape_key_problems(path, _text(path))
    assert not problems, "\n".join(problems)


def test_lint_catches_what_it_should():
    """The checks themselves, on made-up text."""
    assert lint.extract_rules("a\n```\nnever here\n```\nYou must do X\nratio > 5\n") == \
        [(5, "You must do X"), (6, "ratio > 5")]
    assert lint.dead_term_hits("X.md", "see candidate_papers.json; overall_accuracy ok")[0] \
        .startswith("X.md:1: 'candidate_papers'")
    assert lint.dead_term_hits("X.md", "overall_accuracy and accuracy_metrics.json") == []
    assert lint.dead_term_hits("X.md", "Best accuracy wins")
    assert lint.dead_term_hits("X.md", "use the Perception Gate motif")
    assert lint.dead_term_hits("X.md", 'the `accuracy` field and {"accuracy": 88.2}') == []
    assert lint.reference_problems("X.md", "run python Agent/shared/nope_script.py <NET>")
    assert lint.reference_problems("X.md", "python Agent/shared/verify_evidence.py <NET> --bogus")
    assert not lint.reference_problems("X.md", "python Agent/shared/verify_evidence.py <NET> --apply")
    assert lint.shape_key_problems("X.md", "edges:[{eid,s,zz}]")
    assert not lint.shape_key_problems("X.md", "edges:[{eid,s,t,x,d}] metadata.{a,b}")



def test_pointer_check_on_a_made_up_tree(tmp_path, monkeypatch):
    (tmp_path / "Agent" / "shared").mkdir(parents=True)
    (tmp_path / "Agent" / "shared" / "LEXICON.md").write_text("# L\n## Field keys\n")
    monkeypatch.setattr(lint, "ROOT", tmp_path)
    assert lint.pointer_problems("X.md", "see `LEXICON.md` → *No Such Heading*")
    assert not lint.pointer_problems("X.md", "see `LEXICON.md` → *Field keys*")


def test_refinement_file_names_are_dead_terms():
    """Plan 3 (addendum P2): refinement writes no refined_* copies and nothing is copied
    into network/; the best model is refinement_report.json metadata.best_iteration."""
    assert lint.dead_term_hits("X.md", "read refinement/refined_network.json")
    assert lint.dead_term_hits("X.md", "and refined_equations.json")
    assert lint.dead_term_hits("X.md", "Copy the refined network into network/network.json")
    assert not lint.dead_term_hits("X.md", "refinement_report.json names the best iteration")


def test_step1_dead_terms_are_pinned():
    """Plan 3 Task 12: Step 1 and Step 1.5 wording removed by spec §4.2 and §4.4 stays out."""
    for term in ("only cross-species with no Arabidopsis data", "receptor_missing",
                 "year_range_thin", "extraction_shallow"):
        assert lint.dead_term_hits("X.md", term), term
    assert not lint.dead_term_hits("X.md", "sensor_or_entry_missing, turnover_arm_missing")


# ------------------------------------------------------------------ Plan 2 final gate
import re  # noqa: E402

# Scripts named in the baseline instructions that may legitimately disappear from them.
DROPPED_SCRIPTS = {"toon_codec.py"}          # the "may be stored as TOON" option (D6)


def _corpus() -> str:
    return "\n".join(_text(p) for p in lint.INSTRUCTION_FILES + lint.ADDED_FILES)


def test_every_instruction_file_is_done():
    assert sorted(DONE) == sorted(lint.INSTRUCTION_FILES)


def test_instruction_corpus_size_is_reported():
    """Plan 3 P8: 3,300 lines is a soft target, so the size is reported, not gated
    (run with -s to see it). Growth is justified per file in CHANGELOG_trim3.md."""
    sizes = {p: len(_text(p).splitlines()) for p in lint.INSTRUCTION_FILES}
    print(f"\ninstruction corpus: {sum(sizes.values())} lines (soft target 3300)")
    for p, n in sorted(sizes.items(), key=lambda kv: -kv[1]):
        print(f"  {n:5d}  {p}")


def test_one_paralog_modifier_value():
    """0.997 is the only single-paralog value (PIPELINE_REFERENCE); 0.99 and
    '0.99–0.997' were the conflicting copies."""
    bad = [f"{p}:{i}: {line.strip()}" for p in lint.INSTRUCTION_FILES
           for i, line in enumerate(_text(p).splitlines(), 1)
           if re.search(r"(?i)paralog|redundan", line) and re.search(r"0\.99(?!7)", line)]
    assert not bad, "\n".join(bad)


def test_no_stale_structure_check_count():
    """The structure check has 9 checks (check 9 added 2026-10-08); 5 to 8 are stale."""
    stale = re.findall(r"(?i)[^\n]{0,40}\b(?:5|6|7|8|five|six|seven|eight) (?:structural |structure )?checks\b",
                       _corpus())
    assert not stale, stale


def _baseline_script_names():
    return set((lint.HERE / "scripts_at_855e564.txt").read_text().splitlines())


def test_no_script_invocation_lost():
    scripts = lambda t: set(re.findall(r"\b([a-z_]+\.py)\b", t))   # noqa: E731
    existing = set(lint.runtime_python_files())
    before = _baseline_script_names()
    lost = (before & existing) - scripts(_corpus()) - DROPPED_SCRIPTS
    assert not lost, sorted(lost)


def test_resolved_contradictions_stay_resolved():
    """Contradictions the Plan 2 reviews resolved; the rule ledger cannot see new text."""
    lj = _text("Agent/LITERATURE_REVIEW_JUDGE_AGENT.md")
    assert "No DOI-less additions" in lj                # Step 1.5 adds nothing DOI-less
    assert "residual_gaps_for_builder" in lj
    assert "No DOI-less additions" in _text("Agent/LITERATURE_REVIEW_JUDGE_AGENT.md")
    assert "writes only the ungrounded flag" not in _text("Agent/ORCHESTRATOR.md")
    assert "0.5%" not in _text("Agent/REFINEMENT_AGENT.md")
    assert "0.5 percentage points" in _text("Agent/REFINEMENT_AGENT.md")
    assert "do not rebuild the network" in _text("Agent/BUILDER_AGENT.md")


# ------------------------------------------------------------------ Plan 3 canonical homes
# One distinctive phrase of each Plan 3 canonical text (contract §4), in its home.
PLAN3_CANONICAL = [
    ("CLAUDE.md", "oriented so that an increase at the node means more of the trait"),          # §4.1
    ("CLAUDE.md", "The only writes to `data/` after Step 4 are the added-edge route"),        # §4.8
    ("Agent/shared/PIPELINE_REFERENCE.md", "every downstream effect flows through the gated node"),  # §4.2
    ("Agent/shared/PIPELINE_REFERENCE.md", "Trap 3 — Rescue of a perception mutant."),          # §4.2
    ("Agent/shared/PIPELINE_REFERENCE.md", "Trap 1 — Positive feedback loop."),             # §4.2
    ("Agent/shared/PIPELINE_REFERENCE.md", "never relative to wild type"),                      # §4.3
    ("Agent/shared/PIPELINE_REFERENCE.md", "gene modifier 0.1 on the target node"),             # §4.4
    ("Agent/shared/PIPELINE_REFERENCE.md", "finds a composite edge's evidence through its members"),  # §4.5
    ("Agent/shared/PIPELINE_REFERENCE.md", "runs 9 checks on the reported model"),              # §4.6
    ("Agent/shared/PIPELINE_REFERENCE.md", "never adds, removes, renumbers or re-encodes a test"),  # §4.7
    ("Agent/shared/PIPELINE_REFERENCE.md", "never give it the target species' prefix"),         # §4.14
    ("Agent/shared/PIPELINE_REFERENCE.md", "Every score here is fit to the curated tests"),     # spec §5.5
]


@pytest.mark.parametrize("path, phrase", PLAN3_CANONICAL)
def test_plan3_canonical_text_is_in_its_home(path, phrase):
    assert lint.norm(phrase) in lint.norm(_text(path)), f"{path} lacks '{phrase}'"


def test_no_held_out_fit_justification():
    """Spec §5.5: the scores are fit to curated tests, not held-out validation."""
    bad = [p for p in lint.INSTRUCTION_FILES
           if re.search(r"(?i)not an overfitting risk|held-out[- ]validated", _text(p))]
    assert not bad, bad


# ------------------------------------------------------------------ Plan 3 final gate
# Canonical sentences Plan 3 wrote (contract §4): each distinctive phrase lives in its home
# only; every other file points to the home instead of copying the rule.
PLAN3_ONE_HOME = [
    ("every downstream effect flows through the gated node", "Agent/shared/PIPELINE_REFERENCE.md"),  # Ligand gating
    ("never relative to wild type", "Agent/shared/PIPELINE_REFERENCE.md"),                           # Rescue direction
    ("gene modifier 0.1 on the target node", "Agent/shared/PIPELINE_REFERENCE.md"),                  # Inhibitors and agonists
    ("oriented so that an increase at the node means more of the trait", "CLAUDE.md"),               # Phenotype orientation
]
# PIPELINE_REFERENCE headings that are the one home of a Plan 3 rule: any other file that
# names the topic must carry a pointer to the heading (addendum §2, consistency test).
PLAN3_POINTED_TOPICS = ["Ligand gating", "Rescue direction", "Inhibitors and agonists"]
LAUNCHERS = [p for p in lint.INSTRUCTION_FILES if p.startswith(".claude/agents/")]
PLAN3_TASKS = range(1, 20)                   # Plan 3 Tasks 1-19


@pytest.mark.parametrize("phrase, home", PLAN3_ONE_HOME)
def test_plan3_rules_have_one_home(phrase, home):
    where = [p for p in lint.INSTRUCTION_FILES if lint.norm(phrase) in lint.norm(_text(p))]
    assert where == [home], f"'{phrase}' belongs only in {home}; found in {where}"


@pytest.mark.parametrize("topic", PLAN3_POINTED_TOPICS)
def test_plan3_copies_point_to_their_home(topic):
    home = "Agent/shared/PIPELINE_REFERENCE.md"
    bad = []
    for p in lint.INSTRUCTION_FILES:
        text = _text(p)
        if p == home or lint.norm(topic) not in lint.norm(text):
            continue
        pointed = {lint.norm(h) for f, h in lint._POINTER_RE.findall(text)
                   if f == "PIPELINE_REFERENCE.md"}
        if lint.norm(topic) not in pointed:
            bad.append(p)
    assert not bad, f"these files name '{topic}' without a PIPELINE_REFERENCE.md → *{topic}* pointer: {bad}"


def test_launchers_cite_no_agent_file_sections():
    """Launchers name an agent file or a canonical heading, never a § number (contract §5)."""
    bad = [f"{p}:{i}: {line.strip()}" for p in LAUNCHERS
           for i, line in enumerate(_text(p).splitlines(), 1) if "§" in line]
    assert not bad, "\n".join(bad)


def test_every_plan3_task_has_a_changelog_entry():
    log = _text("CHANGELOG_trim3.md")
    missing = [n for n in PLAN3_TASKS if not re.search(rf"\*\*Plan 3 Task {n}\b", log)]
    assert not missing, f"CHANGELOG_trim3.md has no entry for Plan 3 Task(s) {missing}"
