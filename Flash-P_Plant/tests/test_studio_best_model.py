"""Plan 3 Task 9: the Studio embeds each run folder once, from its best model, and the test
drawer shows fl, direction_ok, inv and ed0 -> ed (addendum §1.6, contract §3.7)."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import best_model
import light_io
import network_to_studio as studio
from provenance.resolve import CO_MENTIONED


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _save(path: Path, data: dict):
    path.write_text(json.dumps(data), encoding="utf-8")


def _refined_pea(net_copy):
    """Pea copy whose best iteration (1) differs from network/: one edge fewer, and three
    marked tests (a relabel, two flags, an inverse measure) plus a direction check."""
    net = net_copy("Bud_Outgrowth_In_Pea")
    paths = best_model.best_model(net)
    netj = _load(paths.network)
    netj["edges"].pop()
    _save(paths.network, netj)

    raw = light_io.read_raw(str(paths.tests), "reconciled")
    t_relabel, t_flag, t_inv = raw["perturbations"][:3]
    t_relabel["ed0"] = "dn" if t_relabel["ed"] == "up" else "up"
    t_flag["fl"] = ["twin:T003", "polarity_suspect"]
    t_inv["inv"] = True
    _save(paths.tests, raw)

    ev_path = net / "data" / "evidence.json"
    ev = _load(ev_path)
    for r in ev["perturbations"]:
        if r["id"] == t_flag["id"]:
            r["direction_ok"] = False
        if r["id"] == t_inv["id"]:
            r["direction_ok"] = True
    _save(ev_path, ev)
    return net, paths, {"relabel": t_relabel, "flag": t_flag, "inv": t_inv,
                        "n_edges": len(netj["edges"])}


def _write_composite_net(root: Path) -> Path:
    """A minimal run folder: SMXL678 (composite, members SMXL6/7/8) -| BRC1 -| Ph. The
    composite edge has no direct evidence record; only member SMXL7 -> BRC1 does, so
    the studio's console summary must ground it through that member (controller ruling:
    network_edge_status_counts passed members= to match_edge, so a composite edge check 6
    grounds through its members is no longer miscounted as "no record")."""
    net = root / "Composite_Trait"
    (net / "network").mkdir(parents=True)
    (net / "data").mkdir()
    meta = {"phenotype": "test", "species": "synthetic", "phenotype_node": "Ph"}
    nodes = [{"id": "SMXL678", "ty": "PC", "src": True, "mb": ["SMXL6", "SMXL7", "SMXL8"]},
             {"id": "BRC1", "ty": "G", "src": False}, {"id": "Ph", "ty": "P", "src": False}]
    edges = [{"s": "SMXL678", "t": "BRC1", "x": -1, "d": "10.1111/sb"},
             {"s": "BRC1", "t": "Ph", "x": -1, "d": "10.1111/bp"}]
    (net / "network" / "network.json").write_text(
        json.dumps({"metadata": meta, "nodes": nodes, "edges": edges}), encoding="utf-8")
    ev = {"metadata": {}, "summary": {"papers": 0, "papers_with_fulltext": 0}, "papers": {},
          "edges": [{"s": "SMXL7", "t": "BRC1", "x": -1, "doi": "10.1111/m7",
                    "verification": "co-mentioned", "verification_reason": ""},
                   {"s": "BRC1", "t": "Ph", "x": -1, "doi": "10.1111/bp",
                    "verification": "co-mentioned", "verification_reason": ""}],
          "perturbations": []}
    (net / "data" / "evidence.json").write_text(json.dumps(ev), encoding="utf-8")
    return net


def test_network_edge_status_counts_grounds_composite_through_members(tmp_path):
    net = _write_composite_net(tmp_path)
    counts = studio.network_edge_status_counts(net)
    assert counts[CO_MENTIONED] == 2, counts     # composite edge (via SMXL7) + BRC1 -> Ph
    assert counts["no record"] == 0


def test_find_networks_one_entry_per_run_folder(tmp_path):
    for rel in ("A/network", "A/refinement/iteration_1/network", "B/network",
                "C/refinement/iteration_2/network"):
        (tmp_path / rel).mkdir(parents=True)
        (tmp_path / rel / "network.json").write_text("{}", encoding="utf-8")
    # D: a legacy run folder with no network/network.json at all (only a data/ folder,
    # as a stalled or pre-Step-2 run might leave behind) -- must be skipped, never crash.
    (tmp_path / "D" / "data").mkdir(parents=True)
    assert studio.find_networks(tmp_path) == [tmp_path / "A", tmp_path / "B"]


def test_entry_is_built_from_the_best_model(net_copy):
    net, paths, want = _refined_pea(net_copy)
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    assert entry["model"] == "iteration_1"
    assert entry["nEdges"] == want["n_edges"] == len(entry["net"]["edges"])
    n_eq = len(light_io.load(str(paths.equations))["equations"])
    assert len(entry["algEq"]["equations"]) == n_eq
    # iteration_1 has no accuracy_metrics.json: the fit comes from its own results files
    assert entry["accuracy"]["algebraic"]["accuracy"] == 98.5
    assert entry["accuracy"]["rwr"]["best_alpha"] == 0.6
    assert entry["accuracy"]["ode"]["best_K"] == 0.5
    assert entry["bestMethod"] == "ode"                     # the reported method, whatever fits best
    assert entry["params"] == {"alpha": 0.6, "K": 0.5, "n": 2}

    base = studio.build_network_entry(net, {}, {}, with_fulltext=False,
                                      paths=best_model.baseline_paths(net))
    assert base["model"] == "baseline" and base["nEdges"] == want["n_edges"] + 1
    counts = studio.network_edge_status_counts(net)
    assert sum(counts.values()) == want["n_edges"]


def test_drawer_payload_carries_test_fields(net_copy):
    net, _paths, want = _refined_pea(net_copy)
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    tests = entry["tests"]
    rel, flg, inv = (tests[want[k]["id"]] for k in ("relabel", "flag", "inv"))
    assert rel["ed0"] == light_io.normalise_direction(want["relabel"]["ed0"])
    assert rel["ed"] == light_io.normalise_direction(want["relabel"]["ed"])
    assert flg["fl"] == ["twin:T003", "polarity_suspect"] and "ed0" not in flg
    assert inv["inv"] is True and "fl" not in inv
    perts = {r["id"]: r for r in entry["ev"]["perts"]}
    assert perts[want["flag"]["id"]]["direction_ok"] is False
    assert perts[want["inv"]["id"]]["direction_ok"] is True
    assert "direction_ok" not in perts[want["relabel"]["id"]]      # not checked -> not embedded


def test_studio_html_embeds_the_fields_and_the_template_renders_them(net_copy, shared_dir):
    net, _paths, want = _refined_pea(net_copy)
    r = subprocess.run([sys.executable, str(shared_dir / "network_to_studio.py"), str(net.parent),
                        "--no-open", "--lean"], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-1500:]
    assert "iteration_1" in r.stdout
    html = (net.parent / "Flash-P_Studio.html").read_text(encoding="utf-8")
    start = html.index('<script id="flashp-data" type="application/json">')
    blob = html[html.index(">", start) + 1: html.index("</script>", start)]
    payload = json.loads(blob.replace("<\\/", "</"))
    entry = payload["networks"][0]
    assert entry["model"] == "iteration_1"
    assert entry["tests"][want["relabel"]["id"]]["ed0"]

    template = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    body = _js_function_body(template, "testFactsHtml")
    for ref in ("rec.direction_ok", "t.inv", "t.fl", "t.ed0", "t.ed"):
        assert ref in body, ref
    assert "testFactsHtml(rec)" in _js_function_body(template, "openDrawer")


def _js_function_body(html: str, name: str) -> str:
    start = html.index(f"\n    function {name}(")
    end = html.index("\n    }\n", start)
    return html[start:end + 6]


NODE_PROBE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => '&#' + c.charCodeAt(0) + ';'); }
var curSlug = 'N';
var bySlug = { N: { tests: {
  T1: { ed: 'increased', ed0: 'decreased' },
  T2: { ed: 'decreased', fl: ['twin:T3', 'polarity_suspect'] },
  T3: { ed: 'increased', inv: true } } } };
eval(src);
console.log(JSON.stringify({
  relabel: testFactsHtml({ id: 'T1' }),
  flags: testFactsHtml({ id: 'T2', direction_ok: false }),
  inv: testFactsHtml({ id: 'T3', direction_ok: true }),
  none: testFactsHtml({ id: 'T9' }),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_drawer_renders_the_test_facts(shared_dir, tmp_path):
    template = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    fn = tmp_path / "fn.js"
    fn.write_text(_js_function_body(template, "testFactsHtml"), encoding="utf-8")
    p = subprocess.run(["node", "-e", NODE_PROBE, str(fn)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert "decreased → increased" in out["relabel"]
    assert "twin:T3" in out["flags"] and "polarity_suspect" in out["flags"]
    assert "not confirmed" in out["flags"]
    assert "inverse measure" in out["inv"] and "confirmed" in out["inv"]
    assert "not in the reported model" in out["none"]


# --------------------------------------------------------------------------- Step 1 quote check
def test_drawer_payload_carries_the_quote_check(net_copy):
    net = net_copy("Stay_Green_In_Sorghum")
    p = net / "data" / "evidence.json"
    ev = _load(p)
    ev["edges"][0].update({"quote": "Q edge.", "quote_check": "found", "quote_direction_ok": False,
                           "quote_locator": "abstract"})
    ev["perturbations"][0].update({"quote": "Q test.", "quote_check": "absent",
                                   "quote_note": "not in the abstract or the open-access full text"})
    _save(p, ev)
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    e = next(r for r in entry["ev"]["edges"] if r.get("quote") == "Q edge.")
    assert e["quote_check"] == "found" and e["quote_direction_ok"] is False
    assert e["quote_locator"] == "abstract"
    t = next(r for r in entry["ev"]["perts"] if r.get("quote") == "Q test.")
    assert t["quote_check"] == "absent" and t["quote_note"]


QUOTE_PROBE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"]/g, c => '&#' + c.charCodeAt(0) + ';'); }
eval(src);
console.log(JSON.stringify({
  found: quoteCheckHtml({ quote: 'Q1', quote_check: 'found', quote_locator: 'abstract',
                          quote_direction_ok: false, doi: '10.1/a' }),
  absent: quoteCheckHtml({ quote: 'Q2', quote_check: 'absent', doi: '10.1/b' }),
  unver: quoteCheckHtml({ quote: 'Q3', quote_check: 'unverifiable', doi: '10.1/c' }),
  subst: quoteCheckHtml({ quote: 'Q4', quote_check: 'absent', doi: '10.1/sub',
                          previous_doi: '10.1/cited', verification: 'repaired' }),
  none: quoteCheckHtml({ doi: '10.1/d' }),
}));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_drawer_renders_the_quote_check(shared_dir, tmp_path):
    template = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    assert "quoteCheckHtml(rec)" in _js_function_body(template, "openDrawer")
    fn = tmp_path / "fn.js"
    fn.write_text(_js_function_body(template, "quoteCheckHtml"), encoding="utf-8")
    p = subprocess.run(["node", "-e", QUOTE_PROBE, str(fn)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    out = json.loads(p.stdout)
    assert "Q1" in out["found"] and "found in the cited paper" in out["found"]
    assert "direction" in out["found"] and "abstract" in out["found"]
    assert "Q2" in out["absent"] and "not found" in out["absent"]
    assert "abstract only" in out["unver"]
    # a substituted claim: the drawer shows the substitute, the quote was checked on the cited paper
    assert "10.1/cited" in out["subst"] and "substitute" in out["subst"]
    assert out["none"] == ""
    for k in ("found", "absent", "unver", "subst"):
        assert "Information only" in out[k], k


def test_evidence_csv_download_has_the_quote_columns(shared_dir):
    template = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    body = _js_function_body(template, "downloadEvidenceCsv")
    assert "'step1_quote'" in body and "'quote_check'" in body


def test_entry_carries_build_time_of_the_run_network(net_copy):
    """'Most recent' sorts on when the run's network/network.json was last written."""
    import datetime, os
    net = net_copy("Bud_Outgrowth_In_Pea")
    when = datetime.datetime(2026, 10, 11, 23, 42).timestamp()
    os.utime(net / "network" / "network.json", (when, when))
    entry = studio.build_network_entry(net, {}, {}, with_fulltext=False)
    assert entry["built"] == "2026-10-11T23:42"


SORT_PROBE = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
function accuracyOf(n) { return n.acc; }
eval(src);
var nets = [{ name: 'B', built: '2026-10-09T10:00' }, { name: 'A' },
            { name: 'C', built: '2026-10-11T23:42' }];
console.log(JSON.stringify(nets.slice().sort(function (a, b) {
  return compareNetworks(a, b, 'recent'); }).map(function (n) { return n.name; })));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_most_recent_sort_puts_newest_first_and_undated_last(shared_dir, tmp_path):
    template = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")
    assert '<option value="recent">Most recent</option>' in template
    assert "compareNetworks(a, b, filterState.sort)" in _js_function_body(template, "renderCards")
    fn = tmp_path / "fn.js"
    fn.write_text(_js_function_body(template, "compareNetworks"), encoding="utf-8")
    p = subprocess.run(["node", "-e", SORT_PROBE, str(fn)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == ["C", "B", "A"]
