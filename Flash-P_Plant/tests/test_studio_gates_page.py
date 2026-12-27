"""The Studio page (studio_template.html): log-linear as the reported model, the Conditions box,
condition-aware baselines and, from Task 6, gates in place. Without a browser, the checks are: the
built page's scripts parse, the page names its controls, and the pure functions behave (run under
Node with the real flashp-sim.js)."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "Agent" / "shared" / "visual" / "studio_template.html"
SIM_JS = ROOT / "Agent" / "shared" / "visual" / "flashp-sim.js"
sys.path.insert(0, str(ROOT / "tests"))
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def template():
    return TEMPLATE.read_text(encoding="utf-8")


def js_function(html: str, name: str) -> str:
    start = html.index(f"\n    function {name}(")
    end = html.index("\n    }\n", start)
    return html[start:end + 6]


def test_method_buttons_offer_loglinear_first_and_keep_hill():
    html = template()
    assert "['loglinear', 'ode', 'algebraic', 'rwr']" in html
    assert "log-linear" in html[html.index("var TIPS = {"):html.index("var TYPE_LABELS")]


def test_conditions_box_and_baseline_buttons_present():
    html = template()
    for s in ('id="sim-conditions"', 'data-base="wt-normal"', "Wild type, normal conditions",
              "Set conditions in the Conditions box"):
        assert s in html, s


@needs_node
def test_page_scripts_parse(tmp_path):
    from test_studio_gates_payload import _payload, _run_folder
    _run_folder(tmp_path)
    _payload(tmp_path)
    html = (tmp_path / "Flash-P_Studio.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script(?![^>]*\bsrc=)(?![^>]*application/json)[^>]*>(.*?)</script>", html, re.S)
    assert scripts
    for i, body in enumerate(scripts):
        f = tmp_path / f"s{i}.js"
        f.write_text(body, encoding="utf-8")
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, (i, r.stderr[-1500:])


PROBE = r"""
const fs = require('fs');
const SIM = require(process.argv[2]).FLASHPSIM;
const src = fs.readFileSync(process.argv[3], 'utf8');
const state = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
var simState = state;
eval(src);
console.log(JSON.stringify(simInputs()));
"""

CONDITIONS = {"Photoperiod": {"wt": "Long Day", "presets": [{"name": "Short Day", "value": 0.5},
                                                            {"name": "Long Day", "value": 1.0}]}}


def sim_inputs(tmp_path, state):
    html = template()
    src = "\n".join(js_function(html, n) for n in ("modShort", "describe", "effectiveBaselineMode", "simInputs"))
    (tmp_path / "fns.js").write_text(src)
    (tmp_path / "probe.js").write_text(PROBE)
    (tmp_path / "state.json").write_text(json.dumps(state))
    r = subprocess.run(["node", str(tmp_path / "probe.js"), str(SIM_JS), str(tmp_path / "fns.js"),
                        str(tmp_path / "state.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def state(**kw):
    s = {"net": {"conditions": CONDITIONS}, "genes": [{"node": "G", "modifier": 0}], "treatments": [],
         "conditions": {"Photoperiod": 0.5}, "baselineMode": "wt", "baseGenes": [], "baseTreatments": []}
    s.update(kw)
    return s


@needs_node
def test_conditions_go_into_both_arms(tmp_path):
    out = sim_inputs(tmp_path, state())
    assert out["perturbation"]["geneModifiers"] == {"Photoperiod": 0.5, "G": 0}
    assert out["baseline"]["geneModifiers"] == {"Photoperiod": 0.5}
    assert out["baselineLabel"] == "Wild type under short day"
    assert out["testLabel"] == "G KO under short day"


@needs_node
def test_normal_conditions_baseline_shows_the_conditions_own_effect(tmp_path):
    out = sim_inputs(tmp_path, state(genes=[], baselineMode="wt-normal"))
    assert out["perturbation"]["geneModifiers"] == {"Photoperiod": 0.5}
    assert out["baseline"]["geneModifiers"] == {} and out["baselineLabel"] == "Wild type, normal conditions"


@needs_node
def test_custom_baseline_carries_the_conditions_too(tmp_path):
    out = sim_inputs(tmp_path, state(baselineMode="custom", baseGenes=[{"node": "H", "modifier": 2}]))
    assert out["baseline"]["geneModifiers"] == {"Photoperiod": 0.5, "H": 2}


@needs_node
def test_without_conditions_labels_are_as_before(tmp_path):
    out = sim_inputs(tmp_path, state(conditions={}))
    assert out["baselineLabel"] == "Wild type" and out["testLabel"] == "G KO"


# ---- Task 6: gates in place ------------------------------------------------------------------
def test_gate_controls_are_named():
    html = template()
    for s in ('id="sim-gatelist"', 'id="ac-gate"', "Acts only under", "Ignore all gates", "yours",
              "Gates apply to the log-linear ODE only", "flashp-studio-gates:", "With gates:", "without gates:"):
        assert s in html, s


def test_user_gates_never_reach_downloads():
    html = template()
    for fn in ("downloadEvidenceJson", "downloadEvidenceCsv"):
        assert "userGates" not in js_function(html, fn)
    assert "userGates" not in (ROOT / "Agent" / "shared" / "network_to_studio.py").read_text()


GATE_PROBE = r"""
const fs = require('fs');
const SIM = require(process.argv[2]).FLASHPSIM;
const src = fs.readFileSync(process.argv[3], 'utf8');
const job = JSON.parse(fs.readFileSync(process.argv[4], 'utf8'));
var simState = job.state;
var curSlug = 'N';
var localStorage = job.storage === 'throws'
  ? { getItem: function () { throw new Error('denied'); }, setItem: function () { throw new Error('denied'); } }
  : { _d: job.storage || {}, getItem: function (k) { return this._d[k] == null ? null : this._d[k]; },
      setItem: function (k, v) { this._d[k] = v; } };
eval(src);
console.log(JSON.stringify(eval(job.expr)));
"""

LIT = {"gid": "G001", "n": "G", "e": "Photoperiod", "on": "Long Day", "open": 1, "closed": 0.5,
       "source": "literature", "papers": 1}
USER = {"gid": "U:Q", "n": "Q", "e": "Photoperiod", "on": "Short Day", "open": 0.5, "closed": 1, "source": "user"}
GNET = {"nodes": [{"id": "Photoperiod", "ty": "ENVIRONMENT"}, {"id": "G", "ty": "GENE"}, {"id": "Q", "ty": "GENE"},
                  {"id": "P", "ty": "PHENOTYPE"}], "edges": []}
GALG = {"equations": [{"n": "Photoperiod", "a": [], "inh": []}, {"n": "G", "a": [], "inh": []},
                      {"n": "Q", "a": ["G"], "inh": []}, {"n": "P", "a": ["Q", "Photoperiod"], "inh": []}]}


def gate_probe(tmp_path, state, expr, storage=None):
    html = template()
    names = ("modShort", "describe", "effectiveBaselineMode", "simInputs", "activeGates", "gateStatus", "loadUserGates",
             "saveUserGates")
    (tmp_path / "fns.js").write_text("\n".join(js_function(html, n) for n in names))
    (tmp_path / "probe.js").write_text(GATE_PROBE)
    (tmp_path / "job.json").write_text(json.dumps({"state": state, "expr": expr, "storage": storage}))
    r = subprocess.run(["node", str(tmp_path / "probe.js"), str(SIM_JS), str(tmp_path / "fns.js"),
                        str(tmp_path / "job.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


def gstate(**kw):
    s = state(net={"conditions": CONDITIONS, "gates": [LIT], "net": GNET, "algEq": GALG, "slug": "N"},
              userGates=[USER], gateOff={}, ignoreGates=False, genes=[], conditions={})
    s.update(kw)
    return s


@needs_node
def test_active_gates_honour_switches(tmp_path):
    assert gate_probe(tmp_path, gstate(), "activeGates().map(g => g.gid)") == ["G001", "U:Q"]
    assert gate_probe(tmp_path, gstate(gateOff={"G001": True}), "activeGates().map(g => g.gid)") == ["U:Q"]
    assert gate_probe(tmp_path, gstate(ignoreGates=True), "activeGates()") == []


@needs_node
def test_gate_status_reads_the_current_conditions(tmp_path):
    assert gate_probe(tmp_path, gstate(), "gateStatus(simState.net.gates[0]).text") == "open"
    assert gate_probe(tmp_path, gstate(conditions={"Photoperiod": 0.5}), "gateStatus(simState.net.gates[0]).text") == "closed"
    half = 2 ** -0.5
    assert gate_probe(tmp_path, gstate(conditions={"Photoperiod": half}),
                      "gateStatus(simState.net.gates[0]).text") == "50% open"


@needs_node
def test_user_gates_round_trip_through_storage(tmp_path):
    expr = "(saveUserGates(), loadUserGates(simState.net))"
    assert gate_probe(tmp_path, gstate(), expr) == [USER]


@needs_node
def test_user_gates_load_empty_when_storage_fails_or_is_stale(tmp_path):
    assert gate_probe(tmp_path, gstate(), "loadUserGates(simState.net)", storage="throws") == []
    stale = {"flashp-studio-gates:N": json.dumps([{**USER, "n": "Gone"}, "junk"])}
    assert gate_probe(tmp_path, gstate(), "loadUserGates(simState.net)", storage=stale) == []


# ---- Task 7: Visual Propagation for the log-linear model ------------------------------------
PROP_CORE = ROOT / "Agent" / "shared" / "visual" / "flashp-prop-core.js"
PROP_VIEW = ROOT / "Agent" / "shared" / "visual" / "flashp-prop-view.js"


@needs_node
def test_prop_files_parse():
    for f in (PROP_CORE, PROP_VIEW, SIM_JS):
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, (f.name, r.stderr[-800:])


def prop(tmp_path, expr):
    (tmp_path / "p.js").write_text(
        "const P = require(process.argv[2]).FLASHPPROP;\nconsole.log(JSON.stringify(" + expr + "));\n")
    r = subprocess.run(["node", str(tmp_path / "p.js"), str(PROP_CORE)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    return json.loads(r.stdout)


@needs_node
def test_iteration_note_for_loglinear(tmp_path):
    assert prop(tmp_path, "P.iterationNote('loglinear')") == \
        "Iterations of a fixed-point solve in log space; the last step is the exact answer."


@needs_node
def test_prop_replay_highlights_previous_regulator_during_settling(tmp_path):
    baseline = {"A": 1, "B": 1, "C": 1}
    values = [baseline, {"A": .01, "B": 1, "C": 1},
              {"A": .01, "B": 2, "C": 1}, {"A": .01, "B": 4, "C": 2},
              {"A": .01, "B": 4, "C": 4}, {"A": .01, "B": 4, "C": 4}]
    result = {"method": "loglinear", "iterations": [{"values": row} for row in values],
              "wtValues": baseline, "converged": True, "convergedAt": 5}
    edges = [{"id": "ab", "s": "A", "t": "B", "carriesSignal": True},
             {"id": "bc", "s": "B", "t": "C", "carriesSignal": True},
             {"id": "inactive", "s": "A", "t": "C", "carriesSignal": False}]
    steps = prop(tmp_path, "P.buildTrace(" + json.dumps(result) + ", " + json.dumps(edges) +
                 ", ['A'], 'loglinear').steps")
    by_iteration = {step["iter"]: step["activeEdges"] for step in steps}
    assert by_iteration[1] == []
    assert by_iteration[2] == ["ab"]
    assert by_iteration[4] == ["bc"]
    assert by_iteration[5] == []
    assert all("inactive" not in routes for routes in by_iteration.values())


@needs_node
def test_loglinear_terms_add_up_in_log_space(tmp_path):
    eq = {"activators": ["A"], "inhibitors": ["B"]}
    out = prop(tmp_path, "P.logLinearTerms(" + json.dumps(eq) + ", {A: 2, B: 0.5}, 1, 0, 1, 2, {})")
    act, inh = 2 * 1 / 2, -2 / 2
    want = act * 0.6931471805599453 + inh * (-0.6931471805599453)
    assert abs(out["sum"] - want) < 1e-12 and abs(out["value"] - 2.718281828459045 ** want) < 1e-9
    assert [t["source"] for t in out["terms"]] == ["A", "B"]


@needs_node
def test_loglinear_terms_show_a_closed_gate(tmp_path):
    eq = {"activators": ["A"], "inhibitors": []}
    out = prop(tmp_path, "P.logLinearTerms(" + json.dumps(eq) + ", {A: 2}, 1, 0, 1, 2, {A: 0})")
    assert out["terms"][0]["g"] == 0 and out["terms"][0]["share"] == 0


@needs_node
def test_loglinear_terms_knocked_out_node_is_fixed(tmp_path):
    out = prop(tmp_path, "P.logLinearTerms({activators: ['A'], inhibitors: []}, {A: 2}, 0, 0, 1, 2, {})")
    assert out["knockedOut"] is True and abs(out["value"] - 0.01) < 1e-12


def test_studio_command_names_the_reported_model():
    doc = (ROOT / ".claude" / "commands" / "run-flashp-studio.md").read_text()
    assert "ODE (log-linear, reported)" in doc and "Conditions" in doc


# ---- final-review fixes ---------------------------------------------------------------------
def test_perturbation_rings_are_styled_after_gate_outlines():
    body = js_function(template(), "initSimGraph")
    assert body.index("node.gated-lit, node.gated-user") < body.index("node.pert-ko")


def test_edges_fade_only_under_the_log_linear_model():
    assert "simState.method === 'loglinear'" in js_function(template(), "repaintGates")


def test_non_converged_step_shows_no_exp_equation():
    view = PROP_VIEW.read_text()
    start = view.index("if (cfg.method === 'loglinear') {")
    block = view[start:view.index("row('slopes'", start)]
    assert "converged === false" in block and "exactOnly ? '' :" in block


@needs_node
def test_re_added_user_gate_is_switched_on(tmp_path):
    expr = ("(simState.gateOff['U:Q'] = true, applyUserGate('U:Q', null), applyUserGate('U:Q', " + json.dumps(USER) +
            "), [simState.userGates.map(g => g.gid), simState.gateOff])")
    html = template()
    names = ("modShort", "describe", "effectiveBaselineMode", "simInputs", "activeGates", "gateStatus", "loadUserGates",
             "saveUserGates", "applyUserGate")
    (tmp_path / "fns.js").write_text("\n".join(js_function(html, n) for n in names))
    (tmp_path / "probe.js").write_text(GATE_PROBE)
    (tmp_path / "job.json").write_text(json.dumps({"state": gstate(userGates=[]), "expr": expr, "storage": None}))
    r = subprocess.run(["node", str(tmp_path / "probe.js"), str(SIM_JS), str(tmp_path / "fns.js"),
                        str(tmp_path / "job.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-1500:]
    assert json.loads(r.stdout) == [["U:Q"], {}]


def test_conditions_are_compact_dropdowns_with_a_combination_picker():
    html = template()
    body = js_function(html, "conditionsHtml")
    for s in ('id="sim-scenario"', "Wild-type conditions", "data-cond-sel", "Custom (set below)"):
        assert s in body, s
    assert "class=\"pill" not in body


@needs_node
def test_conditions_alone_are_compared_with_normal_conditions(tmp_path):
    out = sim_inputs(tmp_path, state(genes=[]))                    # baselineMode 'wt', only a condition set
    assert out["perturbation"]["geneModifiers"] == {"Photoperiod": 0.5}
    assert out["baseline"]["geneModifiers"] == {} and out["baselineLabel"] == "Wild type, normal conditions"


@needs_node
def test_a_treatment_keeps_the_same_conditions_baseline(tmp_path):
    out = sim_inputs(tmp_path, state(genes=[], treatments=[{"node": "ABA", "value": 1}]))
    assert out["baseline"]["geneModifiers"] == {"Photoperiod": 0.5} and out["baselineLabel"] == "Wild type under short day"


# ---- the baseline buttons show the comparison in force; sections are boxed ------------------
@needs_node
def test_effective_baseline_mode_follows_what_is_set(tmp_path):
    expr = "[effectiveBaselineMode()]"
    assert gate_probe(tmp_path, gstate(conditions={"Photoperiod": 0.5}), expr) == ["wt-normal"]
    assert gate_probe(tmp_path, gstate(conditions={"Photoperiod": 0.5}, genes=[{"node": "G", "modifier": 0}]), expr) == ["wt"]
    assert gate_probe(tmp_path, gstate(conditions={}), expr) == ["wt"]
    assert gate_probe(tmp_path, gstate(conditions={"Photoperiod": 0.5}, baselineMode="custom"), expr) == ["custom"]


def test_baseline_buttons_are_lit_by_the_mode_in_force():
    html = template()
    assert "effectiveBaselineMode()" in js_function(html, "buildBuilder")
    assert "updateBaselineButtons()" in js_function(html, "refreshPertRows")


def test_left_bar_sections_are_boxed():
    css = template()[: template().index("</style>")]
    rule = css[css.index(".builder .group {"): css.index("}", css.index(".builder .group {"))]
    assert "border:" in rule and "border-radius" in rule


def test_settings_bar_is_wider_than_results_and_flows_in_two_columns():
    html = template()
    css = html[: html.index("</style>")]
    rule = css[css.index(".sim-grid {"): css.index("}", css.index(".sim-grid {"))]
    cols = re.search(r"grid-template-columns:\s*([^;]+);", rule).group(1)
    left, _net, right = re.findall(r"minmax\((\d+)px,\s*([\d.]+)fr\)", cols)
    assert int(left[0]) >= 440 and float(left[1]) > float(right[1])
    body = js_function(html, "buildBuilder")
    assert body.count('class="bcol"') == 2 and ".builder .bcols" in css


def test_gate_rows_separate_target_state_and_source():
    body = js_function(template(), "gateListHtml")
    for s in ('class="gate-target', 'class="gate-state', 'class="gate-meta', "acts only under "):
        assert s in body, s
    assert "chip gate-yours" not in body
