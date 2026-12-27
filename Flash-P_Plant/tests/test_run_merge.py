"""run_merge.sh: the one-command network merge (candidates, name-sync agent, map, merge, score)."""
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from merge_fixture import make_net

SCRIPT = Path(__file__).resolve().parent.parent / "run_merge.sh"
P = lambda t: {"id": t, "ty": "P"}
G = lambda i: {"id": i, "ty": "G"}


def _test(tid, gene):
    return {"id": tid, "g": gene, "pt": "ko", "ed": "dn", "ng": [gene], "m": {gene: 0.0},
            "exo": {}, "cb": "WT", "rt": "em", "d": "10.1/x", "sp": "Oryza sativa"}


def _nets(tmp_path):
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [{"eid": "E1", "s": "A", "t": "Tiller_Number"}], [_test("T001", "A")])
    ph = make_net(tmp_path, "PH_run", "Plant_Height", [G("B"), P("Plant_Height")],
                  [{"eid": "E1", "s": "B", "t": "Plant_Height"}], [_test("T001", "B")])
    return tn, ph


def _run(*args):
    return subprocess.run(["bash", str(SCRIPT), *map(str, args)], capture_output=True, text=True)


def test_run_merge_skip_agent(tmp_path):
    tn, ph = _nets(tmp_path)
    merged = tmp_path / "Merged_Oryza__test"          # genus of "Oryza sativa"
    (merged / "data").mkdir(parents=True)
    decisions = merged / "data" / "name_decisions.json"
    decisions.write_text(json.dumps({"decisions": [], "extra": []}))
    r = _run("test", tn, ph, "--skip-agent", "--root", tmp_path)
    assert r.returncode == 0, r.stderr
    for rel in ("network/network.json", "data/name_map.json", "data/merge_log.json",
                "validation/merge_summary.json"):
        assert (merged / rel).is_file(), rel
    assert json.loads(decisions.read_text()) == {"decisions": [], "extra": []}


def test_run_merge_stops_on_first_failure(tmp_path):
    tn, ph = _nets(tmp_path)
    merged = tmp_path / "Merged_Oryza__bad"
    (merged / "data").mkdir(parents=True)
    (merged / "data" / "name_decisions.json").write_text(
        json.dumps({"decisions": [{"cid": "C999", "decision": "different"}], "extra": []}))
    r = _run("bad", tn, ph, "--skip-agent", "--root", tmp_path)
    assert r.returncode == 1 and "name map refused" in r.stderr
    assert not (merged / "network").exists()


def test_run_merge_usage(tmp_path):
    r = _run("only_label")
    assert r.returncode == 2 and "usage" in r.stderr


# ---- the live-agent path, with a stub `claude` first on PATH -------------------------------

# run_merge.sh scrubs the environment (env -i, PATH kept), so the stub has its settings baked in.
# The name-sync call records its argv in argv.txt, the repair call in argv.txt.repair.
STUB = """#!/usr/bin/env bash
STUB_MODE=@MODE@; STUB_REPAIR=@REPAIR@; STUB_ARGV=@ARGV@; STUB_MERGED=@MERGED@; STUB_HELPER=@HELPER@
if [[ "$1" == auth && "$2" == status ]]; then
  if [[ "$STUB_MODE" == api ]]; then
    echo '{"loggedIn":true,"authMethod":"api_key","apiProvider":"firstParty"}'
  else
    echo '{"loggedIn":true,"authMethod":"claude.ai","apiProvider":"firstParty"}'
  fi
  exit 0
fi
case " $* " in
  *" flashp-merge-repair "*)
    printf '%s\\n' "$@" > "$STUB_ARGV.repair"
    printf '%s' "${FLASHP_REPAIR_WORK-unset}" > "$STUB_ARGV.repair_env"
    case "$STUB_REPAIR" in
      keep) python3 "$STUB_HELPER" "${STUB_MERGED/Merged_/Repair_}" >&2 || exit 9
            echo '{"type": "result", "total_cost_usd": 0.42}'; exit 0 ;;
      forge) python3 "$STUB_HELPER" "${STUB_MERGED/Merged_/Repair_}" forge >&2 || exit 9
             exit 0 ;;
      fail) exit 3 ;;
      *) exit 0 ;;
    esac ;;
esac
printf '%s\\n' "$@" > "$STUB_ARGV"
case "$STUB_MODE" in
  write) echo '{"decisions": [], "extra": []}' > "$STUB_MERGED/data/name_decisions.json"; exit 0 ;;
  fail) exit 3 ;;
  silent) exit 0 ;;
esac
"""

# What the repair agent does for one iteration, done by hand: remove the two PH edges whose
# evidence was never confirmed (IPA1 -> D53, I2 -> D2), declare them, validate and decide.
AGENT_ITERATION = """
import json, subprocess, sys
from pathlib import Path
work = Path(sys.argv[1])
run = lambda *a: subprocess.run([sys.executable, *a], check=True, capture_output=True,
                                text=True).stdout
it = Path(run("Agent/shared/snapshot_iteration.py", str(work), "next").strip())
def edit(name, change):
    path = it / name
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))
gone = {("IPA1", "D53"), ("I2", "D2")}
edit("network_snapshot.json",
     lambda d: d.update(edges=[e for e in d["edges"] if (e["s"], e["t"]) not in gone]))
sources = set()
def equations(d):
    for q in d["equations"]:
        q["a"] = [x for x in q["a"] if (x, q["n"]) not in gone]
        q["inh"] = [x for x in q["inh"] if (x, q["n"]) not in gone]
        q["src"] = not (q["a"] or q["inh"])
        sources.update([q["n"]] if q["src"] else [])
edit("equations_snapshot.json", equations)
edit("network_snapshot.json", lambda d: [n.update(src=n["id"] in sources) for n in d["nodes"]])
fix = lambda s, t: {"iteration": 1, "action": "edge_removal", "source": s, "target": t,
                    "removal_reason": "unconfirmed_evidence", "description": f"removed {s} -> {t}",
                    "reason": "PH edge never confirmed by its evidence"}
(it / "fixes_applied.json").write_text(json.dumps(
    {"iteration": 1, "date": "2026-10-21", "fixes": [fix(*e) for e in sorted(gone)]}))
run("Agent/shared/merge_repair.py", "validate", str(work), "1")
run("Agent/shared/merge_repair.py", "decide", str(work), "1")
if sys.argv[2:] == ["forge"]:
    # after the keep, a test exclusion slipped into the kept iteration's fixes
    path = it / "fixes_applied.json"
    doc = json.loads(path.read_text())
    doc["fixes"].append({"iteration": 1, "action": "test_exclusion", "test_id": "TN_T001",
                         "description": "d", "reason": "r"})
    path.write_text(json.dumps(doc))
"""


def _project(tmp_path):
    """A copy of run_merge.sh in a project folder of its own (Agent/ and .claude/ linked to the
    real ones), so its networks/ is the default root and the repair stage runs without
    writing into the repository's networks/."""
    proj = tmp_path / "proj"
    (proj / "networks").mkdir(parents=True)
    script = proj / "run_merge.sh"
    script.write_bytes(SCRIPT.read_bytes())
    for name in ("Agent", ".claude"):
        (proj / name).symlink_to(SCRIPT.parent / name, target_is_directory=True)
    return script


def _run_stub(tmp_path, mode, label, nets=None, repair="none", extra=(), project=False):
    tn, ph = nets or _nets(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    script = _project(tmp_path) if project else SCRIPT
    root = script.parent / "networks" if project else tmp_path
    merged = root / f"Merged_Oryza__{label}"
    argv = tmp_path / "argv.txt"
    helper = tmp_path / "agent_iteration.py"
    helper.write_text(AGENT_ITERATION)
    stub.write_text(STUB.replace("@MODE@", mode).replace("@REPAIR@", repair)
                    .replace("@ARGV@", shlex.quote(str(argv)))
                    .replace("@MERGED@", shlex.quote(str(merged)))
                    .replace("@HELPER@", shlex.quote(str(helper))))
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}"}
    where = [] if project else ["--root", str(tmp_path)]   # a project's root is its default
    r = subprocess.run(["bash", str(script), label, str(tn), str(ph), *where, *extra],
                       capture_output=True, text=True, env=env)
    return r, merged, argv


def test_run_merge_agent_invocation(tmp_path):
    r, merged, argv = _run_stub(tmp_path, "write", "live")
    assert r.returncode == 0, r.stderr
    args = argv.read_text().splitlines()
    for flag, value in (("--agent", "flashp-name-sync"), ("--tools", "Read,Write"),
                        ("--model", "sonnet"), ("--settings", ".claude/run_settings.json"),
                        ("--permission-mode", "dontAsk"), ("--max-budget-usd", "5")):
        assert args[args.index(flag) + 1] == value, flag
    assert "-p" in args and "--strict-mcp-config" in args
    assert (merged / "network" / "network.json").is_file()


def test_run_merge_agent_failure_stops(tmp_path):
    r, merged, _ = _run_stub(tmp_path, "fail", "agentfail")
    assert r.returncode == 3 and "name-sync agent failed" in r.stderr
    assert not (merged / "network").exists()


def test_run_merge_agent_writes_no_decisions(tmp_path):
    r, merged, _ = _run_stub(tmp_path, "silent", "nodec")
    assert r.returncode != 0 and "wrote no" in r.stderr
    assert not (merged / "network").exists()


def test_run_merge_species_mismatch_stops_before_agent(tmp_path):
    """M3: the candidates step refuses, so the agent is never launched (no budget spent)."""
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G("A"), P("Tiller_Number")],
                  [{"eid": "E1", "s": "A", "t": "Tiller_Number"}], [_test("T001", "A")])
    zm = make_net(tmp_path, "PH_run", "Plant_Height", [G("B"), P("Plant_Height")],
                  [{"eid": "E1", "s": "B", "t": "Plant_Height"}], [_test("T001", "B")],
                  species="Zea mays")
    r, merged, argv = _run_stub(tmp_path, "write", "species", nets=(tn, zm))
    assert r.returncode == 1 and "candidates refused" in r.stderr and "species" in r.stderr
    assert not argv.exists()
    assert not (merged / "data" / "name_decisions.json").exists()


# ---- the repair stage (merge_repair.py prepare / the repair agent / apply / re-score) -------

def _broken_nets(tmp_path):
    """TN: D53 -| IPA1 -> TB1 -| Bud -> Tiller_Number beside D53 -> Bud, and its copy
    D2 / I2 / T2 / B2. PH adds IPA1 -> D53 and I2 -> D2, both judged unsupported, which turn
    TN's four IPA1 / I2 overexpression tests wrong: four merge-broken shown tests. Removing the
    two PH edges (unconfirmed_evidence) puts all four right. PH_T002 is held back."""
    oe = lambda tid, g, ed, v: _test(tid, g) | {"pt": "oe", "ed": ed, "m": {g: v}}
    kd = lambda tid, v: _test(tid, "X") | {"pt": "kd", "m": {"X": v}}
    genes = ("D53", "IPA1", "TB1", "Bud", "D2", "I2", "T2", "B2", "X", "W", "V")
    e = lambda eid, s, t, x=1: {"eid": eid, "s": s, "t": t, "x": x, "d": "10.1/a"}
    tn = make_net(tmp_path, "TN_run", "Tiller_Number", [G(x) for x in genes] + [P("Tiller_Number")],
                  [e("E1", "D53", "Bud"), e("E2", "D53", "IPA1", -1), e("E3", "IPA1", "TB1"),
                   e("E4", "TB1", "Bud", -1), e("E5", "Bud", "Tiller_Number"), e("E6", "X", "W"),
                   e("E7", "W", "Tiller_Number"), e("E8", "X", "V", -1),
                   e("E9", "V", "Tiller_Number"), e("E10", "D2", "B2"), e("E11", "D2", "I2", -1),
                   e("E12", "I2", "T2"), e("E13", "T2", "B2", -1), e("E14", "B2", "Tiller_Number")],
                  [oe("T001", "IPA1", "dn", 5.0), oe("T004", "IPA1", "dn", 3.0),
                   oe("T005", "I2", "dn", 5.0), oe("T006", "I2", "dn", 3.0),
                   oe("T002", "X", "up", 5.0), _test("T003", "X"), oe("T007", "X", "up", 3.0),
                   oe("T008", "X", "up", 2.0), kd("T009", 0.3), kd("T010", 0.5)])
    ph = make_net(tmp_path, "PH_run", "Plant_Height",
                  [G(x) for x in ("IPA1", "D53", "I2", "D2")] + [P("Plant_Height")],
                  [e("E1", "IPA1", "D53"), e("E2", "D53", "Plant_Height"), e("E5", "I2", "D2"),
                   e("E6", "D2", "Plant_Height")],
                  [oe("T001", "D53", "up", 5.0), oe("T004", "D2", "up", 5.0),
                   oe("T002", "D53", "up", 3.0)],
                  held=["T002"], judgements={"E1": "unsupported", "E5": "unsupported"})
    return tn, ph


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _flag(args, flag):
    return args[args.index(flag) + 1]


def test_repair_stage_invocation(tmp_path):
    r, merged, argv = _run_stub(tmp_path, "write", "rep", nets=_broken_nets(tmp_path),
                                repair="keep", project=True)
    assert r.returncode == 0, r.stderr
    work = merged.parent / "Repair_Oryza__rep"
    args = (tmp_path / "argv.txt.repair").read_text().splitlines()
    for flag, value in (("--agent", "flashp-merge-repair"), ("--model", "sonnet"),
                        ("--settings", ".claude/repair_settings.json"),
                        ("--permission-mode", "dontAsk"), ("--max-budget-usd", "5"),
                        ("--tools", "Read,Write,Edit,Bash,WebSearch"),
                        ("--output-format", "stream-json")):
        assert _flag(args, flag) == value, flag
    assert "--strict-mcp-config" in args and "--verbose" in args
    prompt = _flag(args, "-p")
    assert "Agent/MERGE_REPAIR_AGENT.md" in prompt and str(work) in prompt
    # the guard hook reads the work folder from the agent's environment (Item 4)
    assert (tmp_path / "argv.txt.repair_env").read_text() == str(work)
    assert (work / "data" / "merge_diagnosis.json").is_file()       # diagnosed before the agent
    assert (work / "repair_transcript.jsonl").is_file()
    # apply replayed the kept iteration; merge_score scored the repaired network
    log = _json(merged / "data" / "repair_log.json")
    assert log["kept"] == 2 and log["kept_iterations"] == [1] and log["agent_cost_usd"] == 0.42
    assert log["agent_exit"] == 0
    assert (merged / "refinement" / "iteration_1" / "network_snapshot.json").is_file()
    assert _json(merged / "validation" / "merge_summary.json")["repair"] == "kept"
    # the single networks' sweeps were kept between this run's two merge_score calls (Item 9)
    assert (merged / "validation" / "merge_single_cache.json").is_file()
    summary = _json(merged / "validation" / "merge_summary.json")["loglinear"]["Tiller_Number"]
    assert summary["merged"]["fit_changed"] == 60.0
    assert summary["repaired"]["fit_changed"] == 100.0 and summary["repair_put_right"] == 4


def test_repair_skipped_without_targets(tmp_path):
    """Review Focus 1: the disjoint networks break no test, so no agent is paid and nothing is
    applied; the log says why there was no repair (Ruling AK), unlike --no-repair."""
    r, merged, argv = _run_stub(tmp_path, "write", "disjoint", repair="keep", project=True)
    assert r.returncode == 0, r.stderr
    assert "repair: no merge-broken shown tests" in r.stdout
    assert argv.is_file() and not (tmp_path / "argv.txt.repair").exists()
    assert not (merged / "refinement").exists()
    assert _json(merged / "data" / "repair_log.json") == {"note": "no merge-broken shown tests"}
    assert _json(merged / "validation" / "merge_summary.json")["repair"] == "no_targets"


def test_repair_skipped_outside_the_default_root(tmp_path):
    """Ruling AK: the repair agent's permissions and guard cover only <script dir>/networks/,
    so a merge under another --root is not repaired, and says so."""
    r, merged, _ = _run_stub(tmp_path, "write", "elsewhere", nets=_broken_nets(tmp_path),
                             repair="keep")
    assert r.returncode == 0, r.stderr
    assert "repair: skipped" in r.stdout and "--root" in r.stdout
    assert not (tmp_path / "argv.txt.repair").exists()
    assert not (tmp_path / "Repair_Oryza__elsewhere").exists()
    assert not (merged / "data" / "repair_log.json").exists()


def test_no_repair_flag(tmp_path):
    r, merged, _ = _run_stub(tmp_path, "write", "norep", nets=_broken_nets(tmp_path),
                             repair="keep", extra=["--no-repair"], project=True)
    assert r.returncode == 0, r.stderr
    assert "repair: skipped (--no-repair)" in r.stdout
    assert not (merged.parent / "Repair_Oryza__norep").exists()
    assert not (tmp_path / "argv.txt.repair").exists()
    assert not (merged / "data" / "repair_log.json").exists()
    assert _json(merged / "validation" / "merge_summary.json")["repair"] == "not_run"


def test_rerun_does_not_double_apply(tmp_path):
    """Review Focus 5: a repaired merged folder is refused on a rerun, before anything in it
    is rewritten."""
    r, merged, _ = _run_stub(tmp_path, "write", "twice", nets=_broken_nets(tmp_path),
                             repair="keep", project=True)
    assert r.returncode == 0, r.stderr
    before = {p: p.read_bytes() for p in merged.rglob("*") if p.is_file()}
    tn, ph = tmp_path / "TN_run", tmp_path / "PH_run"
    again = subprocess.run(["bash", str(tmp_path / "proj" / "run_merge.sh"), "twice", str(tn),
                            str(ph), "--skip-agent"], capture_output=True, text=True)
    assert again.returncode != 0
    assert str(merged / "refinement") in again.stderr
    assert {p: p.read_bytes() for p in merged.rglob("*") if p.is_file()} == before


def test_repair_agent_failure_still_applies(tmp_path):
    """An agent that stops early (budget spent, an error) leaves only decided iterations;
    apply re-checks them, so the run goes on and records what was kept (here nothing)."""
    r, merged, _ = _run_stub(tmp_path, "write", "agentstop", nets=_broken_nets(tmp_path),
                             repair="fail", project=True)
    assert r.returncode == 0, r.stderr
    assert "repair agent exited 3" in r.stderr
    log = _json(merged / "data" / "repair_log.json")
    assert log["note"] == "repair kept nothing" and log["agent_exit"] == 3
    assert not (merged / "refinement").exists()
    assert _json(merged / "validation" / "merge_summary.json")["repair"] == "kept_nothing"


def test_refused_apply_is_recorded_and_fails_the_run(tmp_path):
    """Item 6: the agent's kept iteration is edited after decide (a test exclusion); apply
    refuses, the log says why and with which agent exit, merge_score still scores the run
    (repaired = merged) and run_merge.sh exits non-zero. A rerun without repair drops the
    stale log, so its summary says the repair was not run."""
    r, merged, _ = _run_stub(tmp_path, "write", "forged", nets=_broken_nets(tmp_path),
                             repair="forge", project=True)
    assert r.returncode != 0
    assert "test_exclusion TN_T001" in r.stderr
    log = _json(merged / "data" / "repair_log.json")
    assert set(log) == {"refused", "agent_exit"} and log["agent_exit"] == 0
    assert "test_exclusion TN_T001" in log["refused"]
    assert not (merged / "refinement").exists()
    summary = _json(merged / "validation" / "merge_summary.json")
    assert summary["repair"] == "refused"
    tn = summary["loglinear"]["Tiller_Number"]
    assert tn["repaired"] == tn["merged"] and tn["repair_put_right"] == 0
    tn_run, ph_run = tmp_path / "TN_run", tmp_path / "PH_run"
    again = subprocess.run(["bash", str(tmp_path / "proj" / "run_merge.sh"), "forged", str(tn_run),
                            str(ph_run), "--skip-agent", "--no-repair"], capture_output=True,
                           text=True)
    assert again.returncode == 0, again.stderr
    assert not (merged / "data" / "repair_log.json").exists()
    assert _json(merged / "validation" / "merge_summary.json")["repair"] == "not_run"


def test_repair_budget_flag(tmp_path):
    r, _, _ = _run_stub(tmp_path, "write", "budget", nets=_broken_nets(tmp_path), repair="none",
                        extra=["--repair-budget", "2.5"], project=True)
    assert r.returncode == 0, r.stderr
    assert _flag((tmp_path / "argv.txt.repair").read_text().splitlines(), "--max-budget-usd") == "2.5"
    tn, ph = _nets(tmp_path / "bad")
    bad = _run("bad", tn, ph, "--repair-budget", "lots", "--root", tmp_path / "bad")
    assert bad.returncode == 2 and "--repair-budget" in bad.stderr


# ---- the repair agent's permissions (paths: the PreToolUse guard, tests/test_repair_guard.py) --

ROOT = SCRIPT.parent
REPAIR_SETTINGS = ROOT / ".claude" / "repair_settings.json"


def _rules(kind: str):
    return _json(REPAIR_SETTINGS)["permissions"][kind]


def _bash_allowed(command: str) -> bool:
    """A Bash rule as Claude Code reads it: the command matches the pattern, * matching any
    text. In dontAsk mode a command no allow rule matches is refused."""
    def match(rule):
        if not rule.startswith("Bash("):
            return False
        rx = ".*".join(re.escape(part) for part in rule[5:-1].split("*"))
        return re.fullmatch(rx, command) is not None
    return any(map(match, _rules("allow"))) and not any(map(match, _rules("deny")))


def test_repair_settings_rules():
    settings = _json(REPAIR_SETTINGS)
    assert settings["permissions"]["defaultMode"] == "dontAsk"
    assert "Read" not in _rules("allow")                   # no blanket read
    for rule in ("Read(networks/Merged_*/**)", "Bash(python3 -c *)", "Bash(python -c *)",
                 "Bash(grep *)", "Bash(head *)", "Bash(tail *)", "Bash(cat *)"):
        assert rule in _rules("deny"), rule
    assert not _bash_allowed("python3 -c 'print(1)'")
    assert not _bash_allowed("cat networks/Repair_x/data/holdout.json")
    # the agent never prepares or applies: run_merge.sh does
    assert not _bash_allowed("python3 Agent/shared/merge_repair.py apply networks/Repair_x")
    assert _bash_allowed("python3 Agent/shared/merge_repair.py decide networks/Repair_x 1")


def test_repair_doc_commands_are_allowed(tmp_path):
    """Every command MERGE_REPAIR_AGENT.md tells the agent to run is one its settings allow and
    its guard (repair_guard.py) lets through on the work folder, and every allowed script is one
    the doc explains."""
    doc = (ROOT / "Agent" / "MERGE_REPAIR_AGENT.md").read_text(encoding="utf-8")
    commands = set(re.findall(r"`(python3 Agent/shared/[\w]+\.py [^`]*)`", doc))
    assert commands
    refused = sorted(c for c in commands if not _bash_allowed(c))
    assert not refused, refused
    work = tmp_path / "networks" / "Repair_Oryza__x"
    (work / "data").mkdir(parents=True)
    (work / "data" / "holdout.json").write_text("{}")
    (work / "data" / "repair_marker.json").write_text("{}")
    # run_merge.sh names the work folder to the guard (Item 4)
    env = {**os.environ, "FLASHP_REPAIR_WORK": str(work)}
    for command in commands:
        filled = (command.replace("<WORK>", str(work)).replace('"<query>"', '"IPA1 D53 tiller"')
                  .replace("<best>", "0"))
        filled = re.sub(r" N\b", " 1", filled)
        event = {"hook_event_name": "PreToolUse", "cwd": str(tmp_path), "tool_name": "Bash",
                 "tool_input": {"command": filled}}
        r = subprocess.run([sys.executable, "-I", str(ROOT / "Agent" / "shared" / "repair_guard.py")],
                           input=json.dumps(event), capture_output=True, text=True, env=env)
        assert r.returncode == 0, (filled, r.stderr)
        # another merge's work folder is refused
        other = filled.replace("Repair_Oryza__x", "Repair_Oryza__y")
        event["tool_input"]["command"] = other
        r = subprocess.run([sys.executable, "-I", str(ROOT / "Agent" / "shared" / "repair_guard.py")],
                           input=json.dumps(event), capture_output=True, text=True, env=env)
        assert r.returncode == 2, other
    named = {c.split()[1] for c in commands}
    allowed = {rule[5:-1].split()[1] for rule in _rules("allow") if rule.startswith("Bash(")}
    # run_merge.sh runs the diagnosis before the agent; the doc says to read it, not re-run it
    diagnose = "Agent/shared/merge_diagnose.py"
    assert diagnose not in named and "do not run merge_diagnose.py again" in doc
    assert allowed - {diagnose} <= named, sorted(allowed - named)
    import merge_repair as mr
    for word in (*mr.ALLOWED_ACTIONS, *mr.REMOVAL_REASONS, "data/repair_targets.json",
                 "data/merge_diagnosis.json", "fixes_applied.json", "name_map.json",
                 "REFINEMENT_AGENT.md", "IPA1", "D53", "Bud_Outgrowth"):
        assert word in doc, word


def test_run_merge_refuses_api_authentication(tmp_path):
    result, merged, argv = _run_stub(tmp_path, "api", "api_auth")
    assert result.returncode == 2
    assert "subscription authentication" in result.stderr
    assert not merged.exists()
    assert not argv.exists()
