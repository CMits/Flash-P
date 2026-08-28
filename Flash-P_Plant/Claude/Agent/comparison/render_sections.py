#!/usr/bin/env python3
"""
Phase 2c — render the section files that carry no judgement.

Eleven of the nineteen section files are pure functions of `_comparison_data.json`
and the template's palette: a JSON dump, two node/edge counts, a byline, a colour
block, and one preamble paragraph per section. Having an LLM agent retype them costs a model call per file and
introduces drift — in one observed run the section agents invented eleven CSS
class names that do not exist in the template stylesheet, so the perturbation
stat cards rendered completely unstyled and nobody noticed.

Generating them removes the failure mode rather than detecting it afterwards.

Writes:
    _sec_shared_tests.js        SHARED_TESTS — verbatim from comparison_data
    _sec_sp1_net_header.html    scientific name + "N nodes · M edges"
    _sec_sp2_net_header.html    ditto for species 2
    _sec_footer.html            generated-by byline
    _sec_sp_colors.js           SP*_HEX / SP*_LABEL constants for the renderer
    _sec_sp_colors_css.html     matching :root custom properties
    _sec_intro_*.html           one preamble paragraph per report section
                                (networks, accuracy, differences, provenance,
                                perturbations) — what the section contains and
                                how it was derived, with every figure read off
                                the merge

Usage:
    python Agent/comparison/render_sections.py [--work-dir DIR] [--palette N]

`--palette` selects one of the template's three built-in palettes (0, 1 or 2);
they are the same triple the report's palette switcher cycles through, so the
generated colours always match a palette the page already knows how to render.

`--stage prose` renders a further six (Phase 3b) whose skeleton is likewise
derived but which carry a small agent-written insert:

    _sec_accuracy.html          both accuracy tables + one note per species
    _sec_header.html            stat cards + subtitle/intro
    _sec_perturbations.html     stat cards, verdict callout, shared-failure
                                box, legend, unique-test tables
    _sec_dois.js                SP*_DOIS from edge provenance + DOI_META
    _sec_provenance.html        perturbation sources, grouped by SOURCE species
    _sec_edge_source_rows.html  edge-sources rows, one per pathway module

Phase 3 agents must NOT write any of these files. What is left for them is the
prose and the biology: the header intro, the accuracy notes, the structural
differences, the provenance rationale, the perturbation commentary and the DOI
metadata.
"""

import argparse
import html
import json
import os
import sys

# The per-species `perturbations` lists in _comparison_data.json are passed
# through by the merge verbatim, so they still carry the Light short codes
# (`up`/`dn`, and whatever the PERTURBATION agent wrote for `pt`). Reuse the
# merge's canonical maps rather than keeping a second copy in sync.
from merge_comparison import norm_dir, norm_pt

DEFAULT_WORK_DIR = os.path.join("networks", "_comparisons", "_work")

# Mirrors the PALETTES array in comparison_template.html. Index 0 is the
# default the template ships with; keep these in sync if that array changes.
# `*_dk` is the ink for a LIGHT ground, `*_dk_d` the ink for a DARK one — the same
# role, not the same colour. The dark values are the base hue lightened to ~7:1 on
# --bg2, so they stay recognisably the species colour rather than washing to white.
PALETTES = [
    {"sp1": "#C2600A", "sp1_lt_l": "#FEF3E8", "sp1_lt_d": "#2A1A08",
     "sp1_dk": "#7A3605", "sp1_dk_d": "#F5933D",
     "sp2": "#2775B8", "sp2_lt_l": "#EAF3FC", "sp2_lt_d": "#0B1E30",
     "sp2_dk": "#1A4F88", "sp2_dk_d": "#77B1E2"},
    {"sp1": "#8B3A9B", "sp1_lt_l": "#F5ECF7", "sp1_lt_d": "#200B27",
     "sp1_dk": "#5B1F6B", "sp1_dk_d": "#CD96D8",
     "sp2": "#0E9B8A", "sp2_lt_l": "#E4F7F5", "sp2_lt_d": "#082E2A",
     "sp2_dk": "#096B5E", "sp2_dk_d": "#11C0AB"},
    {"sp1": "#C0284B", "sp1_lt_l": "#FDEEF2", "sp1_lt_d": "#280D15",
     "sp1_dk": "#821A32", "sp1_dk_d": "#E993A7",
     "sp2": "#4E7D56", "sp2_lt_l": "#EAF3EB", "sp2_lt_d": "#152918",
     "sp2_dk": "#2D5235", "sp2_dk_d": "#87B48F"},
]

FLASH_P_VERSION = "FLASH-P Light v1.0-debiasing"
REPO_URL = "https://github.com/CMits/FlashP"


def esc(text):
    return html.escape(str(text or ""), quote=True)


def trait_label(cmp_data):
    """Phenotype as display text: Bud_Outgrowth → Bud Outgrowth."""
    for key in ("sp1", "sp2"):
        pheno = cmp_data.get(key, {}).get("phenotype")
        if pheno:
            return pheno.replace("_", " ")
    return "trait"


def panel_counts(sp):
    """Node/edge counts as drawn in that species' canvas panel."""
    nodes = len(sp.get("nodes", [])) or sp.get("total_nodes", 0)
    edges = len(sp.get("edges", [])) or sp.get("total_edges", 0)
    return nodes, edges


def common_name(sp):
    return (sp.get("species_common")
            or sp.get("species_slug")
            or (sp.get("species_scientific", "").split() or ["Species"])[0])


# ── the deterministic renderers ─────────────────────────────────────────────────────

def render_shared_tests(cmp_data):
    rows = cmp_data.get("shared_tests", [])
    body = ",\n  ".join(json.dumps(r, separators=(",", ":"), sort_keys=True)
                        for r in rows)
    return (
        "// Generated by Agent/comparison/render_sections.py — do not hand-edit.\n"
        "// Verbatim from _comparison_data.json shared_tests; the guard re-checks it.\n"
        f"const SHARED_TESTS = [\n  {body}\n];\n" if rows else
        "// Generated by Agent/comparison/render_sections.py — do not hand-edit.\n"
        "const SHARED_TESTS = [];\n"
    )


def render_net_header(sp):
    nodes, edges = panel_counts(sp)
    return (f"<span>{esc(sp.get('species_scientific', ''))}</span>\n"
            f'<span class="species-label">{nodes} nodes &middot; {edges} edges</span>\n')


def render_footer(cmp_data):
    sp1, sp2 = cmp_data.get("sp1", {}), cmp_data.get("sp2", {})
    return (
        '<div class="footer">\n'
        f"  <p>Generated by {FLASH_P_VERSION} &middot; Comparative analysis of\n"
        f"    <em>{esc(sp1.get('species_scientific', ''))}</em> and "
        f"<em>{esc(sp2.get('species_scientific', ''))}</em> &middot; "
        f"{esc(trait_label(cmp_data))} networks &middot;\n"
        f'    <a href="{REPO_URL}" target="_blank" rel="noopener">FLASH-P pipeline</a>\n'
        "  </p>\n"
        "</div>\n"
    )


SECTION_INTRO_FILES = {
    "networks":      "_sec_intro_networks.html",
    "accuracy":      "_sec_intro_accuracy.html",
    "differences":   "_sec_intro_differences.html",
    "provenance":    "_sec_intro_provenance.html",
    "perturbations": "_sec_intro_perturbations.html",
}


def native_test_count(sp):
    """Tests performed in the species the network is about, and the total."""
    perts = sp.get("perturbations", [])
    scientific = (sp.get("species_scientific") or "").strip().lower()
    slug = (sp.get("species_slug") or "").strip().lower()
    native = sum(1 for p in perts
                 if (s := (p.get("sp") or "").strip().lower())
                 and (s == scientific or s == slug or s.startswith(slug + " ")))
    return native, len(perts)


def qty(n, singular, plural=None):
    """'1 edge' / '2 edges' — these paragraphs quote counts that can be 1."""
    return f"{n} {singular if n == 1 else (plural or singular + 's')}"


def method_phrase(sp):
    """'algebraic' → 'Algebraic', for naming the method a prediction came from."""
    best = sp.get("accuracy", {}).get("best_method")
    return dict(METHOD_LABELS).get(best, best or "the best-performing method")


def render_section_intros(cmp_data):
    """A preamble paragraph for each report section.

    These say what the section contains and how it was derived — the register of
    a methods preamble in a paper, not a restatement of the findings, which the
    sections themselves already carry. Every figure in them is read off
    `_comparison_data.json`, so they are generated rather than written: an intro
    that quotes a count is a place a hand-written paragraph would silently go
    stale the next time the underlying network changed.
    """
    sp1, sp2 = cmp_data.get("sp1", {}), cmp_data.get("sp2", {})
    n1, n2 = common_name(sp1), common_name(sp2)
    trait = trait_label(cmp_data).lower()

    union_nodes = (len(cmp_data.get("shared_nodes", []))
                   + len(cmp_data.get("sp1_only_nodes", []))
                   + len(cmp_data.get("sp2_only_nodes", [])))
    union_edges = (len(cmp_data.get("shared_edges", []))
                   + len(cmp_data.get("sp1_only_edges", []))
                   + len(cmp_data.get("sp2_only_edges", [])))
    p1n, p1e = panel_counts(sp1)
    p2n, p2e = panel_counts(sp2)
    t1 = sp1.get("total_tests") or len(sp1.get("perturbations", []))
    t2 = sp2.get("total_tests") or len(sp2.get("perturbations", []))
    nat1, tot1 = native_test_count(sp1)
    nat2, tot2 = native_test_count(sp2)
    n_shared_tests = len(cmp_data.get("shared_tests", []))
    n_divergent = len(cmp_data.get("divergent_tests", []))
    n_dois = len(cmp_data.get("doi_union", []))

    div_clause = ("no test in the shared set is divergent"
                  if n_divergent == 0 else
                  f"{n_divergent} of them {'is' if n_divergent == 1 else 'are'} divergent")

    intros = {
        "networks": (
            f"Both panels are drawn from a single hierarchic layout computed over the "
            f"union of the two graphs ({qty(union_nodes, 'node')}, "
            f"{qty(union_edges, 'edge')}), so any "
            f"node or interaction the species share occupies the identical position in "
            f"both. Differences between the panels are therefore structural rather than "
            f"an artefact of laying the two networks out separately. Flow runs top to "
            f"bottom, from upstream inputs to the {esc(trait)} phenotype on the lowest "
            f"band; {esc(n1)} draws {qty(p1n, 'node')} and {qty(p1e, 'edge')}, "
            f"{esc(n2)} {p2n} and {p2e}."
        ),
        "accuracy": (
            f"Each network was evaluated against its own curated perturbation set by three "
            f"independent solvers &mdash; an algebraic steady-state solution, a numerical "
            f"ODE integration, and random-walk-with-restart propagation &mdash; each scored "
            f"on whether it predicts the published direction of change. Cohen's &kappa; and "
            f"the Matthews correlation coefficient are reported alongside raw accuracy "
            f"because they discount chance agreement and penalise imbalance between outcome "
            f"classes, which a proportion of correct calls does not. The two sets are not a "
            f"common benchmark &mdash; {esc(n1)} was tested on {qty(t1, 'perturbation')} and "
            f"{esc(n2)} on {t2} &mdash; so each figure describes a model against its own "
            f"evidence, and the two are not directly competitive."
        ),
        "differences": (
            f"Node and edge sets are compared by exact identifier, edges keyed on "
            f"source&rarr;target, so a node counts as conserved only where both networks "
            f"name it identically; the shared core is a lower bound on biological "
            f"conservation rather than a claim about orthology. The cards below record "
            f"rewiring events, defined as either a sign reversal on an edge both species "
            f"carry, or an edge present in one species where both of its endpoints are "
            f"nodes the other species also has &mdash; the second condition is what makes "
            f"an absence informative rather than a side effect of a missing node."
        ),
        "provenance": (
            f"Neither network is built only from experiments performed in its own species, "
            f"so this section records where each interaction's evidence came from and on "
            f"what grounds it was carried across. Of the {qty(tot1, 'perturbation')} behind "
            f"the {esc(n1)} model, {nat1} {'was' if nat1 == 1 else 'were'} performed in "
            f"{esc(n1)} itself; for {esc(n2)}, "
            f"{nat2} of {tot2}. The first table gives the reasoning for transfer per "
            f"pathway module, across the {qty(n_dois, 'study', 'studies')} cited on edges of "
            f"the two "
            f"networks; the second lists every test grouped by the organism it was "
            f"actually performed in."
        ),
        "perturbations": (
            f"A perturbation test pairs a documented experimental manipulation with the "
            f"direction of change it produced, and passes when the model predicts that "
            f"direction. This section reports the {qty(n_shared_tests, 'manipulation')} present in "
            f"both datasets, followed by those unique to each species. A shared test is "
            f"divergent when the two models predict opposite directions for it, which is "
            f"the only measurement in this report that isolates the behavioural consequence "
            f"of the structural differences; {div_clause}. Predictions are taken from each "
            f"model's best-performing solver &mdash; {esc(method_phrase(sp1))} for "
            f"{esc(n1)}, {esc(method_phrase(sp2))} for {esc(n2)}."
        ),
    }
    return {SECTION_INTRO_FILES[key]: f'<p class="section-intro">{body}</p>\n'
            for key, body in intros.items()}


def render_sp_colors_js(cmp_data, pal):
    sp1_label = f"{common_name(cmp_data.get('sp1', {}))}-specific node"
    sp2_label = f"{common_name(cmp_data.get('sp2', {}))}-specific node"
    return (
        "// Generated by Agent/comparison/render_sections.py — do not hand-edit.\n"
        f"const SP1_HEX   = '{pal['sp1']}';\n"
        f"const SP1_LT_L  = '{pal['sp1_lt_l']}';\n"
        f"const SP1_LT_D  = '{pal['sp1_lt_d']}';\n"
        f"const SP1_DK    = '{pal['sp1_dk']}';\n"
        f"const SP1_DK_D  = '{pal['sp1_dk_d']}';\n"
        f"const SP2_HEX   = '{pal['sp2']}';\n"
        f"const SP2_LT_L  = '{pal['sp2_lt_l']}';\n"
        f"const SP2_LT_D  = '{pal['sp2_lt_d']}';\n"
        f"const SP2_DK    = '{pal['sp2_dk']}';\n"
        f"const SP2_DK_D  = '{pal['sp2_dk_d']}';\n"
        "const SP1_ACCENT = SP1_HEX;\n"
        "const SP2_ACCENT = SP2_HEX;\n"
        f"const SP1_LABEL = {json.dumps(sp1_label)};\n"
        f"const SP2_LABEL = {json.dumps(sp2_label)};\n"
    )


def render_sp_colors_css(pal):
    return (
        "<style>\n"
        ":root {\n"
        f"  --sp1: {pal['sp1']}; --sp1-lt: {pal['sp1_lt_l']}; --sp1-dk: {pal['sp1_dk']};\n"
        f"  --sp2: {pal['sp2']}; --sp2-lt: {pal['sp2_lt_l']}; --sp2-dk: {pal['sp2_dk']};\n"
        "}\n"
        f':root[data-theme="dark"] {{ --sp1-lt: {pal["sp1_lt_d"]}; '
        f'--sp2-lt: {pal["sp2_lt_d"]}; '
        f'--sp1-dk: {pal["sp1_dk_d"]}; --sp2-dk: {pal["sp2_dk_d"]}; }}\n'
        "@media (prefers-color-scheme:dark) {\n"
        '  :root:not([data-theme="light"]) { '
        f'--sp1-lt: {pal["sp1_lt_d"]}; --sp2-lt: {pal["sp2_lt_d"]}; '
        f'--sp1-dk: {pal["sp1_dk_d"]}; --sp2-dk: {pal["sp2_dk_d"]}; }}\n'
        "}\n"
        "</style>\n"
    )


# ── prose-backed sections (Phase 3b) ──────────────────────────────────────
#
# These four carry a deterministic skeleton plus a small prose insert. The
# skeleton — every number, every class, every cell — is rendered here; the
# agent supplies only the sentences it is actually qualified to write, in a
# small `_prose_*.json` file. That keeps judgement with the model and markup
# with the script.

METHOD_LABELS = [("algebraic", "Algebraic"), ("ode", "ODE"), ("rwr", "RWR")]

PT_LEGEND = [
    ("ko", "knockout"), ("kd", "knockdown"), ("oe", "overexpression"),
    ("trt", "treatment"), ("dko", "double knockout"), ("tko", "triple knockout"),
    ("gof", "gain of function"), ("cmb", "combination"),
]

# The perturbation-sources key. Unlike PT_LEGEND above — which is filtered to the
# codes a given pair actually uses — all eight types are printed verbatim in
# every source-species dropdown, as a fixed statement of the vocabulary.
PT_KEY = [
    ("ko", "Knockout"), ("kd", "Knockdown"), ("oe", "Overexpression"),
    ("trt", "Chemical / hormonal treatment"), ("dko", "Double knockout"),
    ("tko", "Triple knockout"), ("gof", "Gain-of-function"),
    ("cmb", "Combination treatment"),
]

DIRECTIONS = {
    "increased": ("direction-up", "&uarr;"),
    "decreased": ("direction-dn", "&darr;"),
    "unchanged": ("direction-nc", "&mdash; no change"),
}


def direction_cell(value):
    """A direction as the template renders it — never the raw enum word."""
    cls, glyph = DIRECTIONS.get(value, ("direction-nc", "&mdash;"))
    return f'<td class="{cls}">{glyph}</td>'


def direction_span(value):
    """Same glyph, as an inline span for tables that centre the cell instead."""
    cls, glyph = DIRECTIONS.get(value, ("direction-nc", "&mdash;"))
    return f'<span class="{cls}">{glyph}</span>'


def load_prose(work_dir, name, warnings):
    path = os.path.join(work_dir, name)
    if not os.path.exists(path):
        warnings.append(f"{name} not found — its prose will be omitted")
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        warnings.append(f"{name} is not valid JSON ({exc}); prose omitted")
        return {}


def load_doi_meta(work_dir, cmp_data, warnings):
    """Resolved citation metadata from fetch_doi_meta.py, if it has been run.

    Missing or incomplete coverage is a warning, not an error: the section
    still renders, with a bare DOI wherever nothing is known. Run
    `python Agent/comparison/fetch_doi_meta.py` to fill it in.
    """
    path = os.path.join(work_dir, "_doi_meta.json")
    if not os.path.exists(path):
        warnings.append("_doi_meta.json not found — citations will show a bare "
                        "DOI wherever the DOI agent recalled nothing. Run "
                        "Agent/comparison/fetch_doi_meta.py to resolve them.")
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            meta = json.load(f)
    except json.JSONDecodeError as exc:
        warnings.append(f"_doi_meta.json is not valid JSON ({exc}); ignored")
        return {}

    unresolved = [d for d in cmp_data.get("doi_union", []) if d not in meta]
    if unresolved:
        warnings.append(
            f"{len(unresolved)} of {len(cmp_data.get('doi_union', []))} DOI(s) "
            f"unresolved, e.g. {', '.join(unresolved[:3])}")
    return meta


def best_pct(sp):
    acc = sp.get("accuracy", {})
    best = acc.get("best_method")
    if best and isinstance(acc.get(best), dict):
        return acc[best].get("pct")
    pcts = [v.get("pct") for v in acc.values()
            if isinstance(v, dict) and v.get("pct") is not None]
    return max(pcts) if pcts else None


def top_methods(acc):
    """Method keys sharing the highest accuracy — every one of them gets a star.

    The star marks the top of the Accuracy column, so a tie stars each method
    rather than only `best_method` (which resolves ties on kappa then MCC to name
    a single winner for the prose). Methods without a pct are not candidates.
    Compared on a rounded value so float noise cannot split a genuine tie.
    """
    pcts = {method: m["pct"] for method, _ in METHOD_LABELS
            if isinstance(m := acc.get(method), dict) and m.get("pct") is not None}
    if not pcts:
        return set()
    top = max(pcts.values())
    return {method for method, pct in pcts.items() if round(pct - top, 6) == 0}


def render_accuracy(cmp_data, prose):
    cards = []
    for key, val_cls in (("sp1", "sp1-val"), ("sp2", "sp2-val")):
        sp = cmp_data.get(key, {})
        acc = sp.get("accuracy", {})
        best = top_methods(acc)
        rows = []
        for method, label in METHOD_LABELS:
            m = acc.get(method)
            if not isinstance(m, dict):
                continue
            star = " &#9733;" if method in best else ""
            pct = m.get("pct")
            pct_txt = f"{pct}%" if pct is not None else "&mdash;"
            correct, total = m.get("correct"), m.get("total")
            ratio = (f"{correct}/{total}" if correct is not None and total is not None
                     else "&mdash;")
            kappa = m.get("kappa")
            mcc = m.get("mcc")
            fails = ", ".join(m.get("failures") or []) or "&mdash;"
            rows.append(
                f'        <tr><td class="method-col">{esc(label)}{star}</td>'
                f'<td><span class="pct {val_cls}">{pct_txt}</span></td>'
                f'<td class="dim">{ratio}</td>'
                f'<td>{kappa if kappa is not None else "&mdash;"}</td>'
                f'<td>{mcc if mcc is not None else "&mdash;"}</td>'
                f'<td class="dim">{esc(fails) if fails != "&mdash;" else fails}</td></tr>'
            )
        note = prose.get(f"{key}_note", "")
        note_html = (f'    <div class="acc-note">{note}</div>\n' if note else "")
        cards.append(
            f'  <div class="acc-card">\n'
            f'    <div class="acc-header {key}">{esc(common_name(sp))} '
            f'({esc(sp.get("species_scientific", ""))}) &mdash; Validation Results</div>\n'
            f'    <div class="table-wrap">\n'
            f'    <table>\n'
            f'      <thead><tr><th>Method</th><th>Accuracy</th><th>Correct/Total</th>'
            f'<th>&kappa;</th><th>MCC</th><th>Failures</th></tr></thead>\n'
            f'      <tbody>\n' + "\n".join(rows) + "\n"
            f'      </tbody>\n'
            f'    </table>\n'
            f'    </div>\n'
            f'{note_html}'
            f'  </div>'
        )
    return '<div class="accuracy-grid">\n' + "\n".join(cards) + "\n</div>\n"


def render_header(cmp_data, prose):
    sp1, sp2 = cmp_data.get("sp1", {}), cmp_data.get("sp2", {})
    trait = trait_label(cmp_data)
    subtitle = prose.get("subtitle") or (
        "A structural and predictive comparison across two species")
    intro = prose.get("intro", "")
    intro_html = (f'<div class="intro-section"><p>{intro}</p></div>\n'
                  if intro else "")

    cards = []
    for key in ("sp1", "sp2"):
        sp = cmp_data.get(key, {})
        nodes, edges = panel_counts(sp)
        tests = sp.get("total_tests", 0)
        pct = best_pct(sp)
        pct_txt = f"{pct}%" if pct is not None else "&mdash;"
        cards.append(
            f'  <div class="species-card {key}">\n'
            f'    <div class="common">{esc(common_name(sp))}</div>\n'
            f'    <div class="name">{esc(sp.get("species_scientific", ""))}</div>\n'
            f'    <div class="stat-row">\n'
            f'      <div class="stat"><div class="stat-n">{nodes}</div>'
            f'<div class="stat-l">Nodes</div></div>\n'
            f'      <div class="stat"><div class="stat-n">{edges}</div>'
            f'<div class="stat-l">Edges</div></div>\n'
            f'      <div class="stat"><div class="stat-n">{tests}</div>'
            f'<div class="stat-l">Tests</div></div>\n'
            f'      <div class="stat"><div class="stat-n">{pct_txt}</div>'
            f'<div class="stat-l">Accuracy</div></div>\n'
            f'    </div>\n'
            f'  </div>'
        )
    return (
        f'<div class="header-eyebrow">{FLASH_P_VERSION} &middot; '
        f'Comparative Analysis</div>\n'
        f'<h1>{esc(trait)} Signalling Networks</h1>\n'
        f'<p class="header-subtitle">{subtitle}</p>\n'
        f'{intro_html}'
        f'<div class="species-strip">\n' + "\n".join(cards) + "\n</div>\n"
    )


def short_cite(meta):
    """'Dun et al., 2011' — the compact form for a table cell.

    `au` from fetch_doi_meta.py is up to three family names plus "et al.", which
    is 48 characters at worst and too wide for a column that sits beside six
    others. This is the conventional in-text short form instead: one name, two
    joined by an ampersand, or the first name and "et al." beyond that.

    Computed once here and carried into DOI_META so the server-rendered species
    tables and the template's script for the shared table cannot drift into two
    different citation styles.
    """
    au = (meta.get("au") or "").strip()
    yr = meta.get("yr")
    if not au:
        return str(yr) if yr else ""
    names = [n.strip() for n in au.split(",") if n.strip()]
    many = len(names) > 2 or au.endswith("et al.")
    first = names[0].replace(" et al.", "").strip() if names else ""
    # Escaped here, not by the caller: the result is inserted as markup on both
    # paths (Python cell and DOI_META.sh read by the template's script), so it
    # has to be safe HTML by the time it leaves this function.
    if many:
        who = f"{esc(first)} et al."
    elif len(names) == 2:
        who = f"{esc(names[0])} &amp; {esc(names[1])}"
    else:
        who = esc(first)
    return f"{who}, {yr}" if yr else who


def cite_hover(doi, doi_meta):
    """A citation cell reading 'Author, year', with the detail on hover.

    The short form is what a reader scans down the column; the full title,
    author list and a link to the paper matter only when one row is being
    checked, so they go in a tooltip rather than widening the column the way the
    evidence-provenance tables do.

    Degrades twice: to a bare DOI when no metadata resolved (a blank DOI_META
    entry is a fact about our knowledge, not a licence to invent a citation),
    and to an em dash when there is no DOI at all.
    """
    if not doi:
        return '<td class="dim">&mdash;</td>'
    meta = doi_meta.get(doi) or {}
    title = (meta.get("ti") or "").strip()
    au = esc((meta.get("au") or "").strip())
    short = short_cite(meta)
    link = (f'<a class="ct-doi" href="https://doi.org/{esc(doi)}" '
            f'target="_blank" rel="noopener">doi:{esc(doi)}</a>')
    if not short:
        # Nothing resolved — show the DOI itself, still linked.
        return f'<td class="dim"><span class="cite" tabindex="0">{esc(doi)}' \
               f'<span class="cite-tip">{link}</span></span></td>'
    tip = ((f'<span class="ct-ti">{esc(title)}</span>' if title else "")
           + (f'<span class="ct-au">{au}</span>' if au else "")
           + link)
    return (f'<td class="dim"><span class="cite" tabindex="0">{short}'
            f'<span class="cite-tip">{tip}</span></span></td>')


def render_unique_panel(cmp_data, key, prose, doi_meta=None):
    sp = cmp_data.get(key, {})
    tests = cmp_data.get(f"{key}_unique_tests", [])
    doi_meta = doi_meta or {}
    show_cite = any(t.get("d") for t in tests)
    head = ("<th>Gene / Perturbation</th><th>Type</th><th>Expected</th>"
            "<th>Predicted</th><th>Correct?</th>")
    if show_cite:
        head += "<th>Citation</th>"

    rows = []
    for t in tests:
        badge = ('<span class="badge badge-pass">Pass</span>' if t.get("ok")
                 else '<span class="badge badge-fail">Fail</span>')
        cite = cite_hover(t.get("d"), doi_meta) if show_cite else ""
        rows.append(
            f'          <tr><td>{esc(t.get("gene", ""))}</td>'
            f'<td><code>{esc(t.get("pt", ""))}</code></td>'
            f'{direction_cell(t.get("exp"))}'
            f'{direction_cell(t.get("pred"))}'
            f'<td>{badge}</td>{cite}</tr>'
        )
    body = "\n".join(rows) if rows else (
        f'          <tr><td colspan="{6 if show_cite else 5}" class="dim">'
        f'&mdash;</td></tr>')
    note = prose.get(f"{key}_note", "")
    note_html = (f'    <p style="font-size:.78rem;color:var(--fg2);'
                 f'margin-top:10px">{note}</p>\n' if note else "")
    return (
        f'  <div class="unique-panel {key}">\n'
        f'    <div class="unique-panel-head {key}">{esc(common_name(sp))} '
        f'&mdash; unique perturbations ({len(tests)})</div>\n'
        f'    <div class="table-wrap">\n'
        f'      <table class="pert-table">\n'
        f'        <thead><tr>{head}</tr></thead>\n'
        f'        <tbody>\n{body}\n        </tbody>\n'
        f'      </table>\n'
        f'    </div>\n'
        f'{note_html}'
        f'  </div>'
    )


def render_callout(prose, warnings=None):
    """
    The one-sentence verdict that sits between the stat cards and the tables.

    `callout` is either a string (rendered as plain body text) or
    `{"lead": ..., "body": ...}`, where the lead is the coloured claim the
    reader takes away and the body is the evidence for it. Both carry the
    agent's inline HTML unescaped, as the header intro and panel notes do.
    """
    callout = prose.get("callout")
    if not callout:
        if warnings is not None:
            warnings.append(
                "_prose_perturbations.json has no 'callout' — the perturbation "
                "section renders without its verdict line.")
        return ""
    if isinstance(callout, str):
        lead, body = "", callout
    else:
        lead = (callout.get("lead") or "").strip()
        body = (callout.get("body") or "").strip()
    lead_html = f'<strong>{lead}</strong> ' if lead else ""
    return f'<div class="pert-callout">{lead_html}{body}</div>\n'


# Small-number words for the shared-failure heading. Above ten the digit reads
# better than the word, so anything larger falls through to str().
NUM_WORDS = {2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
             7: "seven", 8: "eight", 9: "nine", 10: "ten"}


def fail_box_title(n):
    if n == 1:
        return "Shared framework limitations &mdash; both networks fail this test"
    return ("Shared framework limitations &mdash; both networks fail these "
            f"{NUM_WORDS.get(n, n)} tests")


def render_fail_row(rec, note, trait):
    """
    One shared failure: the test ID, what was expected, what both models said,
    and why. Only the ID and the gene are known from the merge — a shared
    failure means both predictions were wrong, not what they were — so the
    expected direction is derived and everything else comes from the agent's
    note, which may be a plain string (root cause only) or an object.
    """
    tid = rec.get("m_tid") or rec.get("c_tid") or ""
    gene = rec.get("gene", "")
    if isinstance(note, str):
        note = {"root_cause": note}
    note = note or {}

    title = note.get("title") or esc(gene)
    _, glyph = DIRECTIONS.get(rec.get("exp"), ("", "&mdash;"))
    default_exp = (glyph if rec.get("exp") == "unchanged"
                   else f"{glyph} {trait.lower()}")
    expected = (note.get("expected") or default_exp).rstrip(".")
    predicted = note.get("predicted") or "Both networks predict otherwise."
    root = note.get("root_cause", "")
    detail = (f'\n      <span class="fail-detail">{root}</span>' if root else "")
    return (
        f'  <div class="fail-row">\n'
        f'    <div class="fail-id">{esc(tid)}</div>\n'
        f'    <div>\n'
        f'      <strong>{title}</strong> &mdash; Expected: {expected}. '
        f'{predicted}{detail}\n'
        f'    </div>\n'
        f'  </div>'
    )


def render_perturbations(cmp_data, prose, doi_meta=None, warnings=None):
    shared = cmp_data.get("shared_tests", [])
    failures = cmp_data.get("shared_failures", [])
    divergent = cmp_data.get("divergent_tests", [])
    sp1_u = cmp_data.get("sp1_unique_tests", [])
    sp2_u = cmp_data.get("sp2_unique_tests", [])
    sp1, sp2 = cmp_data.get("sp1", {}), cmp_data.get("sp2", {})
    doi_meta = doi_meta or {}

    # A shared test is divergent when one species passes and the other fails —
    # that is the only case where the two predictions are demonstrably
    # different. Everything else counts as the same prediction, including the
    # both-fail tests: they are wrong in both models, not wrong differently.
    same_pred = len(shared) - len(divergent)
    stats = [
        ("ok", len(shared), "Shared tests"),
        ("ok", same_pred, "Same prediction"),
        ("fail" if divergent else "ok", len(divergent), "Divergent outcomes"),
        ("fail" if failures else "ok", len(failures), "Shared failures"),
        ("sp1", len(sp1_u), f"{common_name(sp1)}-unique tests"),
        ("sp2", len(sp2_u), f"{common_name(sp2)}-unique tests"),
    ]
    cards = "\n".join(
        f'  <div class="pert-stat-card{" " + mod if mod else ""}">'
        f'<div class="n">{n}</div><div class="l">{esc(label)}</div></div>'
        for mod, n, label in stats)
    out = f'<div class="pert-summary">\n{cards}\n</div>\n'

    out += render_callout(prose, warnings)

    # Shared-failure box. The agent supplies the head line and root cause per
    # test ID; the IDs, genes and expected directions come from the merge.
    fail_notes = prose.get("failures", {})
    if failures:
        trait = trait_label(cmp_data)
        rows = [render_fail_row(
                    r,
                    fail_notes.get(r.get("m_tid") or r.get("c_tid") or "")
                    or fail_notes.get(r.get("gene", "")),
                    trait)
                for r in failures]
        out += ('<div class="fail-box">\n'
                f'  <div class="fail-box-title">{fail_box_title(len(failures))}'
                '</div>\n' + "\n".join(rows) + "\n</div>\n")

    # Legend, limited to the codes this pair actually uses.
    used = {r.get("pt") for r in shared}
    used |= {t.get("pt") for t in sp1_u} | {t.get("pt") for t in sp2_u}
    chips = "\n".join(
        f'  <div class="pt-chip"><span class="pt-code">{code}</span>'
        f'<span class="pt-label">{label}</span></div>'
        for code, label in PT_LEGEND if code in used)
    if chips:
        out += ('<div class="pt-legend">\n'
                '  <div class="pt-legend-title">Perturbation types</div>\n'
                + chips + "\n</div>\n")

    # The three test tables are tabbed rather than stacked: side by side, the two
    # species panels each get half the width for a six-column table, which forces
    # the gene column to wrap. One at a time each spans the page. `switchTab` is
    # scoped to the nearest .tab-group, so this group and the one in
    # #sub-pert-sources operate independently.
    # Same .unique-panel shell as the two species tabs, in the --shared colour
    # this document uses everywhere else for "applies to both". The rows
    # themselves are filled by the template's script from SHARED_TESTS.
    shared_table = (
        '    <div class="unique-panel shared">\n'
        '      <div class="unique-panel-head shared">Shared perturbations '
        f'&mdash; tested in both networks ({len(shared)})</div>\n'
        '      <div class="table-wrap">\n'
        '        <table class="pert-table" id="shared-test-table">\n'
        '          <thead><tr><th>Gene / Perturbation</th><th>Type</th><th>Expected</th>'
        f'<th>{esc(common_name(sp1))} pred.</th><th>{esc(common_name(sp2))} pred.</th>'
        f'<th>{esc(common_name(sp1))} result</th>'
        f'<th>{esc(common_name(sp2))} result</th><th>Citation</th></tr></thead>\n'
        '          <tbody id="shared-tbody"></tbody>\n'
        '        </table>\n'
        '      </div>\n'
        '    </div>\n'
    )
    out += (
        '<div class="tab-group">\n'
        '  <div class="tabs">\n'
        '    <button class="tab-btn active" '
        f'onclick="switchTab(event,\'tab-shared-tests\')">Shared tests '
        f'({len(shared)})</button>\n'
        '    <button class="tab-btn" '
        f'onclick="switchTab(event,\'tab-sp1-tests\')">{esc(common_name(sp1))} '
        f'only ({len(sp1_u)})</button>\n'
        '    <button class="tab-btn" '
        f'onclick="switchTab(event,\'tab-sp2-tests\')">{esc(common_name(sp2))} '
        f'only ({len(sp2_u)})</button>\n'
        '  </div>\n'
        '  <div id="tab-shared-tests" class="tab-pane active">\n'
        f'{shared_table}'
        '  </div>\n'
        '  <div id="tab-sp1-tests" class="tab-pane">\n'
        f'{render_unique_panel(cmp_data, "sp1", prose, doi_meta)}\n'
        '  </div>\n'
        '  <div id="tab-sp2-tests" class="tab-pane">\n'
        f'{render_unique_panel(cmp_data, "sp2", prose, doi_meta)}\n'
        '  </div>\n'
        '</div>\n'
    )
    return out


def render_dois(cmp_data, prose):
    """SP*_DOIS are pure edge derivations; only DOI_META needs recall."""
    def edge_map(sp):
        out = {}
        for e in sp.get("edges", []):
            if e.get("d"):
                out.setdefault(f"{e['s']}||{e['t']}", []).append(e["d"])
        return {k: sorted(set(v)) for k, v in sorted(out.items())}

    sp1_dois = edge_map(cmp_data.get("sp1", {}))
    sp2_dois = edge_map(cmp_data.get("sp2", {}))
    known = set(cmp_data.get("doi_union", []))
    meta = {d: dict(m) for d, m in (prose or {}).items() if d in known}
    for d in sorted(known):
        meta.setdefault(d, {"au": "", "ti": "", "yr": 0})
    # `sh` is the short "Author, year" the table cells display. Derived here so
    # the template's script renders the same string as cite_hover() does for the
    # species tables, rather than reimplementing the abbreviation rules in JS.
    for d, m in meta.items():
        m["sh"] = short_cite(m)

    return (
        "// Generated by Agent/comparison/render_sections.py — do not hand-edit.\n"
        "// SP1_DOIS/SP2_DOIS are derived from edge provenance; DOI_META comes\n"
        "// from _prose_dois.json (blank entries = not confidently recalled).\n"
        f"const SP1_DOIS = {json.dumps(sp1_dois, indent=2)};\n"
        f"const SP2_DOIS = {json.dumps(sp2_dois, indent=2)};\n"
        # ensure_ascii=False: the page is UTF-8, and accented author names read
        # better as themselves than as \\uXXXX escapes.
        f"const DOI_META = {json.dumps(dict(sorted(meta.items())), indent=2, ensure_ascii=False)};\n"
    )


# ── perturbation test sources (PROVENANCE slot) ──────────────────
#
# One tab per compared species; inside each, one <details> per species the
# evidence was actually MEASURED in. Grouping by source organism is the whole
# point of the section — it is what shows a reader how much of a network is
# validated in its own species and how much is transferred from a model. Mango,
# for instance, carries 53 tests of which 7 are mango and 27 are Arabidopsis.
#
# The agent supplies only the per-species transfer argument; every ID, gene,
# type, direction and DOI here is read off the extracted data.

NO_SPECIES = "Species not recorded"


def pt_key_block(indent):
    """The fixed perturbation-type key, repeated in every dropdown."""
    chips = "\n".join(
        f'{indent}  <div class="pt-chip"><span class="pt-code">{code}</span>'
        f'<span class="pt-label">{esc(label)}</span></div>'
        for code, label in PT_KEY)
    return (f'{indent}<div class="pt-legend">\n'
            f'{indent}  <div class="pt-legend-title">Perturbation type key</div>\n'
            f'{chips}\n{indent}</div>')


def citation_cell(doi, doi_meta):
    """Title / authors · year / DOI, degrading to the bare DOI, then to a dash.

    A blank entry in _prose_dois.json means the DOI agent did not confidently
    recall the paper. That is a fact about our knowledge, so the cell drops the
    title line rather than sourcing one from anywhere else.
    """
    if not doi:
        return '<td class="sp-cite sp-cite-none">&mdash;</td>'

    meta = doi_meta.get(doi) or {}
    title = (meta.get("ti") or "").strip()
    byline = " &middot; ".join(
        p for p in ((meta.get("au") or "").strip(),
                    str(meta["yr"]) if meta.get("yr") else "") if p)

    parts = []
    if title:
        parts.append(f'<span class="sp-cite-title">{esc(title)}</span>')
    if byline:
        parts.append(f'<span class="sp-cite-meta">{byline}</span>')
    parts.append(f'<a class="sp-cite-doi" href="https://doi.org/{esc(doi)}" '
                 f'target="_blank" rel="noopener">doi:{esc(doi)}</a>')
    return '<td class="sp-cite">' + "".join(parts) + "</td>"


def group_by_source_species(perts):
    """[(species, tests)] ordered by test count desc, ties alphabetical.

    Tests whose record names no study species go last, under their own heading —
    an unattributed test is reported as unattributed, never folded into a guess.
    """
    groups = {}
    for p in perts:
        key = (p.get("sp") or "").strip() or NO_SPECIES
        groups.setdefault(key, []).append(p)
    order = sorted(groups, key=lambda s: (s == NO_SPECIES, -len(groups[s]), s))
    return [(s, groups[s]) for s in order]


def is_native_source(species, sp):
    """Is this source species the one the panel itself is about?

    Exact match, or a genus standing in for the binomial on either side —
    `perturbation_dataset.json` records Poplar's own tests as `Populus` while
    the network metadata may name a cultivar or hybrid. Two different binomials
    in the same genus (Malus domestica vs Malus sieversii) are NOT a match:
    that would bold transferred evidence as if it were direct.
    """
    own = (sp.get("species_scientific") or "").strip().lower()
    other = (species or "").strip().lower()
    if not own or not other:
        return False
    if own == other:
        return True
    genus_only, binomial = sorted((own, other), key=lambda n: len(n.split()))
    return " " not in genus_only and binomial.startswith(genus_only + " ")


def render_source_pane(sp, prose, doi_meta, warnings):
    """The <details> stack for one compared species' tab pane."""
    blocks = []
    for species, tests in group_by_source_species(sp.get("perturbations", [])):
        rows = "\n".join(
            f'          <tr><td>{esc(t.get("id", "")) or "&mdash;"}</td>'
            f'<td>{esc(t.get("g", "")) or "&mdash;"}</td>'
            f'<td class="tc"><code class="pt-code">'
            f'{esc(norm_pt(t.get("pt"))) or "&mdash;"}</code></td>'
            f'<td class="tc">{direction_span(norm_dir(t.get("ed")))}</td>'
            f'{citation_cell(t.get("d"), doi_meta)}</tr>'
            for t in tests)

        desc = (prose.get(species) or "").strip()
        if desc:
            body = f'          <p class="sp-rationale">{esc(desc)}</p>\n'
        else:
            body = ""
            if species != NO_SPECIES:
                warnings.append(
                    f"_prose_pert_sources.json has no description for "
                    f"'{species}' ({common_name(sp)} tab) — dropdown renders "
                    "without one")

        native = " sp-native" if is_native_source(species, sp) else ""
        blocks.append(
            '      <details class="sp-details">\n'
            '        <summary class="sp-summary">'
            f'<span class="sp-summary-left{native}">'
            '<span class="sp-arrow">&#9654;</span>'
            f'{esc(species)}</span>'
            f'<span class="sp-count">{len(tests)}</span></summary>\n'
            '        <div class="sp-body">\n'
            f'{body}'
            f'{pt_key_block("          ")}\n'
            '          <div class="table-wrap"><table class="sp-test-table">\n'
            '            <thead><tr><th>ID</th><th>Gene / Treatment</th>'
            '<th>Type</th><th>Expected</th>'
            '<th class="sp-cite">Citation</th></tr></thead>\n'
            '            <tbody>\n'
            f'{rows}\n'
            '            </tbody>\n'
            '          </table></div>\n'
            '        </div>\n'
            '      </details>'
        )

    if not blocks:
        return ('      <p style="color:var(--fg2);font-size:.85rem">'
                'No perturbation tests recorded.</p>')
    return "\n".join(blocks)


def render_pert_sources(cmp_data, prose, doi_meta, warnings):
    sp1, sp2 = cmp_data.get("sp1", {}), cmp_data.get("sp2", {})
    n1 = len(sp1.get("perturbations", []))
    n2 = len(sp2.get("perturbations", []))

    return (
        '<h3 id="sub-pert-sources" class="subsec-head" '
        'style="margin-top:28px">Perturbation test sources</h3>\n'
        '<div class="tab-group">\n'
        '  <div class="tabs">\n'
        '    <button class="tab-btn active" '
        f'onclick="switchTab(event,\'tab-sp1-pert\')">{esc(common_name(sp1))} '
        f'tests ({n1})</button>\n'
        '    <button class="tab-btn" '
        f'onclick="switchTab(event,\'tab-sp2-pert\')">{esc(common_name(sp2))} '
        f'tests ({n2})</button>\n'
        '  </div>\n'
        '  <div id="tab-sp1-pert" class="tab-pane active">\n'
        f'{render_source_pane(sp1, prose, doi_meta, warnings)}\n'
        '  </div>\n'
        '  <div id="tab-sp2-pert" class="tab-pane">\n'
        f'{render_source_pane(sp2, prose, doi_meta, warnings)}\n'
        '  </div>\n'
        '</div>\n'
    )


# ── rewiring cards (REWIRING slot) ───────────────────────────────
#
# The agent groups rewiring events into biological findings and writes a title
# and body for each; everything mechanical — card number, species accent, and
# the <code> edge list with each edge's sign — is derived here, so the only
# variation between reports is the biology.

def rewiring_key(ev):
    return f"{ev.get('s')}||{ev.get('t')}"


def rewiring_glyph(ev):
    """Arrow for a rewiring event, taken from whichever species carries it.

    An event is either a sign reversal (both signs present) or an edge one
    network has and the other does not (one side null), so the sign that
    exists is the one to draw.
    """
    sign = ev.get("sp1_sign")
    if sign is None:
        sign = ev.get("sp2_sign")
    return "&#8867;" if sign == -1 else "&rarr;"


def rewiring_owner(events):
    """Which species' accent a card carries, derived from its edges.

    A card whose edges all come from one network takes that species' colour;
    one spanning both takes the shared accent, because neither species alone
    owns the difference being described.
    """
    sides = set()
    for ev in events:
        if ev.get("sp1_sign") is not None:
            sides.add("sp1")
        if ev.get("sp2_sign") is not None:
            sides.add("sp2")
    if sides == {"sp1"}:
        return "sp1-diff"
    if sides == {"sp2"}:
        return "sp2-diff"
    return "both-diff"


def render_rewiring(cmp_data, prose, warnings=None):
    """The rewiring cards: skeleton from the merge, prose from the agent.

    Everything mechanical is derived — the card number, the species accent, and
    the <code> span for each edge with the arrow its sign implies — so the only
    variability left between reports is the biology being explained. Grouping is
    the agent's judgement; coverage is not, and an event in no group is reported
    here and blocked by the guard.
    """
    events = cmp_data.get("rewiring_events", [])
    by_key = {rewiring_key(e): e for e in events}
    groups = (prose or {}).get("groups") or []

    seen, cards = {}, []
    for idx, grp in enumerate(groups, 1):
        keys = [k for k in (grp.get("edges") or [])]
        unknown = [k for k in keys if k not in by_key]
        members = [by_key[k] for k in keys if k in by_key]
        for k in keys:
            seen.setdefault(k, []).append(idx)
        if warnings is not None and unknown:
            warnings.append(
                f"rewiring group {idx} ({grp.get('title', '?')!r}) names "
                f"{len(unknown)} edge(s) that are not rewiring events: "
                + ", ".join(unknown[:3]))
        if not members:
            continue
        spans = " ".join(
            f'<code>{esc(e["s"])}{rewiring_glyph(e)}{esc(e["t"])}</code>'
            for e in members)
        cards.append(
            f'  <div class="diff-card {rewiring_owner(members)}">\n'
            f'    <div class="diff-card-head">\n'
            f'      <div class="diff-card-num">{idx}</div>\n'
            f'      <div class="diff-card-title">{grp.get("title", "")}</div>\n'
            f'    </div>\n'
            f'    <div class="diff-card-body">\n'
            f'      {grp.get("body", "")}\n'
            f'      <div class="diff-card-edges">{spans}</div>\n'
            f'    </div>\n'
            f'  </div>')

    if warnings is not None:
        missing = [k for k in by_key if k not in seen]
        if missing:
            warnings.append(
                f"{len(missing)} rewiring event(s) belong to no group: "
                + ", ".join(missing[:4]))
        dupes = [k for k, hits in seen.items() if len(hits) > 1]
        if dupes:
            warnings.append(
                f"{len(dupes)} rewiring event(s) appear in more than one group: "
                + ", ".join(dupes[:4]))

    if not cards:
        return ('  <p style="color:var(--fg2);font-size:.85rem">No rewiring '
                'events were computed for this pair.</p>\n')
    return '<div class="diff-cards">\n' + "\n".join(cards) + "\n</div>\n"


# ── edge-sources table rows (EDGE_SOURCE_ROWS slot) ──────────────
#
# The <table>, <thead> and its four column headings are pinned in
# comparison_template.html; only the rows are generated here.
#
# Attribution rule: an edge belongs to a module when its TARGET is one of the
# module's nodes. That puts a boundary edge on the module it feeds (Auxin→D27
# counts as SL biosynthesis), which is how the module glosses read.

def module_edges(sp, nodes):
    """Edges of one species attributed to a module, by target membership."""
    members = set(nodes)
    return [e for e in sp.get("edges", []) if e.get("t") in members]


def applies_to(cmp_data, nodes):
    """Which compared species a module is actually present in — derived, never authored.

    Returns (label, sp_keys). An empty sp_keys means the module matched no edge
    in either network, which the caller surfaces as a warning.
    """
    hits = [k for k in ("sp1", "sp2")
            if module_edges(cmp_data.get(k, {}), nodes)]
    if len(hits) == 2:
        return "Both", hits
    if hits:
        return common_name(cmp_data.get(hits[0], {})), hits
    return "", []


def applies_class(sp_keys):
    """Species-colour modifier for the 'Applies to' cell — shared when it is both."""
    if len(sp_keys) == 2:
        return "applies-shared"
    return f"applies-{sp_keys[0]}" if sp_keys else ""


def evidence_species(cmp_data, nodes, sp_keys, species_gloss):
    """Study species behind a module's edges, ordered by how many edges each backs.

    Derived from each network's `doi_species` map (built in Phase 1 from the
    perturbation records, which carry both a DOI and a species). A DOI with no
    species record contributes nothing rather than a guess.
    """
    counts = {}
    for key in sp_keys:
        sp = cmp_data.get(key, {})
        lookup = sp.get("doi_species", {})
        for e in module_edges(sp, nodes):
            for name in lookup.get(e.get("d"), []):
                counts[name] = counts.get(name, 0) + 1
    if not counts:
        return '<span class="dash">&mdash;</span>'

    ordered = sorted(counts, key=lambda n: (-counts[n], n))
    parts = []
    for name in ordered:
        # Species names are set in bold italic (.ev-sp) — they are binomials, and
        # the column is unreadable when they run together with their glosses.
        tag = f'<span class="ev-sp">{esc(name)}</span>'
        # The gloss is prose and goes in as markup, like every other _prose_*
        # insert — escaping it renders "&rarr;" as literal text. The species
        # name above is escaped because the guard matches it back to the data.
        gloss = (species_gloss or {}).get(name, "").strip()
        parts.append(f"{tag} ({gloss})" if gloss else tag)
    return "; ".join(parts)


def species_unique_nodes(cmp_data, nodes):
    """Module nodes that exist in only one of the two networks, as {node: label}.

    Every edge into such a node can only ever belong to that one species, so a
    module containing them can always be split to yield a species-specific row.
    """
    present = {}
    for key in ("sp1", "sp2"):
        for n in cmp_data.get(key, {}).get("nodes", []):
            present.setdefault(n["id"], set()).add(key)
    out = {}
    for n in nodes:
        keys = present.get(n)
        if keys and len(keys) == 1:
            only = next(iter(keys))
            out[n] = common_name(cmp_data.get(only, {}))
    return out


def render_edge_source_rows(cmp_data, prose, warnings=None):
    modules = (prose or {}).get("modules", [])
    warnings = warnings if warnings is not None else []
    if not modules:
        warnings.append("_prose_edge_sources.json has no modules — "
                        "edge-sources table will be empty")
        return ('      <tr><td colspan="4" class="dash">'
                'No pathway modules supplied.</td></tr>')

    all_nodes = {n["id"] for k in ("sp1", "sp2")
                 for n in cmp_data.get(k, {}).get("nodes", [])}
    claimed, rows = set(), []

    for mod in modules:
        name = (mod.get("name") or "").strip()
        nodes = mod.get("nodes") or []
        label, sp_keys = applies_to(cmp_data, nodes)

        unknown = sorted(n for n in nodes if n not in all_nodes)
        if unknown:
            warnings.append(f"module '{name}': node(s) in neither network: "
                            + ", ".join(unknown))
        if not sp_keys:
            warnings.append(f"module '{name}': matched no edge in either "
                            "network — row omitted")
            continue

        # A "Both" row that contains species-unique nodes hides the one thing
        # this table exists to show. Every edge into such a node belongs to that
        # species alone, so splitting them out always yields a species-specific
        # row — and species-specific evidence is the most informative kind here.
        if len(sp_keys) == 2:
            unique = species_unique_nodes(cmp_data, nodes)
            if unique:
                detail = ", ".join(f"{n} ({sp}-only)"
                                   for n, sp in sorted(unique.items()))
                warnings.append(
                    f"module '{name}' renders as 'Applies to: Both' but contains "
                    f"species-unique node(s): {detail}. Split them into their own "
                    "module so the table shows a species-specific row.")

        for key in sp_keys:
            for e in module_edges(cmp_data.get(key, {}), nodes):
                claimed.add((key, e["s"], e["t"]))

        # `gloss` and `basis` are prose and go in as markup; only `name` is
        # escaped, because the guard matches it back against this file to derive
        # the *Applies to* column (APPLIES-TO-MISMATCH).
        gloss = (mod.get("gloss") or "").strip()
        desc = f'<span class="mod-desc">{gloss}</span>' if gloss else ""
        basis = (mod.get("basis") or "").strip()
        rows.append(
            "      <tr>"
            f'<td><strong class="mod-name">{esc(name)}</strong>{desc}</td>'
            f'<td>{evidence_species(cmp_data, nodes, sp_keys, mod.get("species_gloss"))}</td>'
            f'<td class="tc"><span class="applies {applies_class(sp_keys)}">'
            f'{esc(label)}</span></td>'
            f'<td>{basis if basis else "&mdash;"}</td>'
            "</tr>"
        )

    # Every edge should be described by some module; an unclaimed one is a
    # coverage hole in the prose file, not a rendering error.
    missed = [f"{k}:{e['s']}->{e['t']}"
              for k in ("sp1", "sp2")
              for e in cmp_data.get(k, {}).get("edges", [])
              if (k, e["s"], e["t"]) not in claimed]
    if missed:
        warnings.append(
            f"{len(missed)} edge(s) belong to no module, e.g. "
            + "; ".join(missed[:5]))

    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser(
        description="Render the deterministic comparison section files.")
    ap.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    ap.add_argument("--palette", type=int, default=0, choices=range(len(PALETTES)),
                    help="which built-in template palette to use (default: 0)")
    ap.add_argument("--stage", choices=("data", "prose", "all"), default="data",
                    help="'data' (Phase 2c): the eleven judgement-free files. "
                         "'prose' (Phase 3b): the five that need agent prose. "
                         "'all': both.")
    args = ap.parse_args()

    data_path = os.path.join(args.work_dir, "_comparison_data.json")
    if not os.path.exists(data_path):
        print(f"ERROR: {data_path} not found — run merge_comparison.py first.",
              file=sys.stderr)
        return 1
    with open(data_path, encoding="utf-8") as f:
        cmp_data = json.load(f)

    pal = PALETTES[args.palette]
    outputs = {}
    warnings = []

    if args.stage in ("data", "all"):
        outputs.update({
            "_sec_shared_tests.js": render_shared_tests(cmp_data),
            "_sec_sp1_net_header.html": render_net_header(cmp_data.get("sp1", {})),
            "_sec_sp2_net_header.html": render_net_header(cmp_data.get("sp2", {})),
            "_sec_footer.html": render_footer(cmp_data),
            "_sec_sp_colors.js": render_sp_colors_js(cmp_data, pal),
            "_sec_sp_colors_css.html": render_sp_colors_css(pal),
        })
        # Section preambles carry no judgement — every number in them is read
        # off the merge — so they belong to the deterministic stage, not to
        # Phase 3b, and need no _prose_* input.
        outputs.update(render_section_intros(cmp_data))

    if args.stage in ("prose", "all"):
        wd = args.work_dir
        # Read once: the DOI metadata feeds both the DOI_META constant and the
        # citation cells of the perturbation-sources tables. Entries resolved
        # from the registration agency (Phase 3a) win over the DOI agent's
        # recall — same shape, but looked up rather than remembered. Recall
        # still fills anything neither Crossref nor DataCite could identify.
        doi_meta = load_prose(wd, "_prose_dois.json", warnings)
        doi_meta.update(load_doi_meta(wd, cmp_data, warnings))
        outputs.update({
            "_sec_accuracy.html": render_accuracy(
                cmp_data, load_prose(wd, "_prose_accuracy.json", warnings)),
            "_sec_header.html": render_header(
                cmp_data, load_prose(wd, "_prose_header.json", warnings)),
            "_sec_perturbations.html": render_perturbations(
                cmp_data, load_prose(wd, "_prose_perturbations.json", warnings),
                doi_meta, warnings),
            "_sec_dois.js": render_dois(cmp_data, doi_meta),
            "_sec_provenance.html": render_pert_sources(
                cmp_data, load_prose(wd, "_prose_pert_sources.json", warnings),
                doi_meta, warnings),
            "_sec_edge_source_rows.html": render_edge_source_rows(
                cmp_data, load_prose(wd, "_prose_edge_sources.json", warnings),
                warnings),
            "_sec_rewiring.html": render_rewiring(
                cmp_data, load_prose(wd, "_prose_rewiring.json", warnings),
                warnings),
        })

    for name, content in outputs.items():
        with open(os.path.join(args.work_dir, name), "w", encoding="utf-8") as f:
            f.write(content)

    print(f"Rendered {len(outputs)} section file(s) into {args.work_dir} "
          f"(stage: {args.stage}):")
    for name in outputs:
        print(f"  {name}")
    if args.stage in ("data", "all"):
        sp1_n, sp1_e = panel_counts(cmp_data.get("sp1", {}))
        sp2_n, sp2_e = panel_counts(cmp_data.get("sp2", {}))
        print(f"  SHARED_TESTS rows: {len(cmp_data.get('shared_tests', []))}")
        print(f"  panel counts: sp1 {sp1_n}/{sp1_e}, sp2 {sp2_n}/{sp2_e}")
        print(f"  palette {args.palette}: sp1 {pal['sp1']}, sp2 {pal['sp2']}")
    if args.stage in ("prose", "all"):
        blank = sum(1 for m in json.loads(outputs["_sec_dois.js"].split(
            "const DOI_META = ")[1].rstrip(";\n")).values() if not m.get("au"))
        print(f"  DOIs without recalled metadata: {blank} "
              f"of {len(cmp_data.get('doi_union', []))}")
    for w in warnings:
        print(f"  WARNING: {w}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
