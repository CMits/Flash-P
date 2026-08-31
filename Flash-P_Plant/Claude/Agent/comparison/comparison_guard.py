#!/usr/bin/env python3
"""
Provenance and style guardrails for the cross-species comparison pipeline.

Two failure modes this exists to stop:

1. CONTENT LEAKING IN FROM AN EARLIER COMPARISON DOCUMENT. The scratch
   directory is reused across runs, so a section file left behind by the
   previous pair of species will be assembled into the next report unnoticed;
   and an agent that opens an existing report to "see how it's done" can carry
   its DOIs, node coordinates, accuracy figures or prose across. Every fact in
   a comparison report must originate from the two networks named for THIS run.

2. THE CANVASES DRIFTING OFF THE HOUSE STYLE. The networks are drawn as a
   yFiles-style hierarchic layout with orthogonal routing, and the two panels
   are pixel-registered so conserved biology lines up. Hand-edited coordinates
   silently break that.

3. TABLES DRIFTING OFF THE HOUSE STYLE. Every <table> follows one formatting
   contract (table-wrap, badges instead of bare Pass/Fail text, arrows instead
   of the raw direction word, em dash instead of a blank or "N/A" cell) — see
   "Table formatting contract" in COMPARISON_AGENT.md. Freehand HTML drifts
   from it one cell at a time without anyone noticing until the report ships.

It also enforces that the comparison pipeline stays READ-ONLY over finished
networks. It never builds, completes, refines or repairs one — if a reference
is missing, ambiguous or points at an unfinished network, the run stops and the
question goes to the user. `preflight` refuses to resolve a vague reference by
guessing, and `verify` re-checks both networks against fingerprints taken at
preflight so a build started partway through cannot go unnoticed.

Usage:
    python Agent/comparison/comparison_guard.py preflight <NET1> <NET2> [--work-dir DIR]
    python Agent/comparison/comparison_guard.py verify [--work-dir DIR] [--strict]
    python Agent/comparison/comparison_guard.py list

`preflight` clears the scratch directory and pins the run to the two networks
by writing `_run_manifest.json`. `verify` re-checks the manifest, rejects
section files left over from an earlier run, and scans every section for
content that cannot be traced to this run's inputs. `build_comparison.py` runs
`verify` automatically and refuses to write the report on a hard violation.

Exit code 0 = clean, 1 = violations found.
"""

import argparse
import difflib
import glob
import json
import os
import re
import sys
import time

NETWORKS_DIR = "networks"
COMPARISONS_DIR = os.path.join(NETWORKS_DIR, "_comparisons")
DEFAULT_WORK_DIR = os.path.join(COMPARISONS_DIR, "_work")
MANIFEST = "_run_manifest.json"

# Section files whose job is to state WHICH species this report is about.
# Another species' name appearing here means identity was copied from
# elsewhere. Evidence sections are excluded on purpose — they legitimately
# cite findings from other species.
IDENTITY_SECTIONS = (
    "_sec_header.html",
    "_sec_sp1_net_header.html",
    "_sec_sp2_net_header.html",
    "_sec_footer.html",
)

SECTION_GLOBS = ("_sec_*.html", "_sec_*.js")

DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"'<>]+")
PCT_RE = re.compile(r"(\d{1,3}\.\d)\s*%")


def extract_dois(text):
    """DOIs in `text`. Handles DOIs containing brackets, e.g. 10.1016/S0304-4238(98)00114-7."""
    found = set()
    for raw in DOI_RE.findall(text):
        doi = raw.rstrip(".,;:")
        # Trim trailing closers that belong to the surrounding markup, not the DOI.
        while doi and doi[-1] in ")]}":
            opener = {")": "(", "]": "[", "}": "{"}[doi[-1]]
            if doi.count(opener) >= doi.count(doi[-1]):
                break
            doi = doi[:-1].rstrip(".,;:")
        if doi:
            found.add(doi)
    return found

# Style constants come from the layout module itself rather than being restated
# here. They used to be duplicated, which silently made this file the second
# opinion on the house geometry; the moment the layout grew its canvas the two
# disagreed and the gate rejected correct output. hierarchical_layout.py sits
# in this directory and, like every script here, runs as a script — so a plain
# import works, but resolve the path from __file__ so an odd cwd cannot break it.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hierarchical_layout as HL     # noqa: E402

X_MIN, X_MAX = HL.X_MIN, HL.X_MAX
Y_TOP = HL.Y_TOP
Y_BOTTOM_MAX = HL.Y_BOTTOM_MAX      # the y band is sized per run; see check_canvas_style
PORT_INSET = HL.PORT_INSET
AXIS_EPS = HL.AXIS_EPS              # a segment leg shorter than this counts as zero

# Bend budget. A single-hop edge between two nodes at different x cannot draw
# with fewer than two bends, so a mean near 2 is the floor an orthogonal layout
# can reach. Across every comparison in the archive the mean lands between 1.8
# and 2.5, so it is the reliable regression detector: it moves as soon as
# chains start staircasing again.
#
# One badly bent edge is NOT a regression. Some long edges genuinely cannot
# straighten — Gibberellin→Bud_Outgrowth crosses ten layers and every column it
# could occupy puts it on top of another edge or through a node glyph — so its
# bends are earned. What distinguishes a constrained edge from a broken router
# is how many there are: the archive runs 0–5 such edges out of 75–106 (under
# 5%), where a router that has stopped straightening chains would put most of
# its long edges over the line at once.
MAX_MEAN_BENDS = 3.0
MAX_EDGE_BENDS = 10        # above this, an edge is jogging most layers it crosses
MAX_JAGGED_SHARE = 0.10    # tolerated fraction of edges allowed to be that bent


class Report:
    def __init__(self):
        self.hard = []
        self.warn = []
        self.ok = []

    def fail(self, code, msg):
        self.hard.append((code, msg))

    def warning(self, code, msg):
        self.warn.append((code, msg))

    def passed(self, msg):
        self.ok.append(msg)

    def render(self, strict=False):
        for m in self.ok:
            print(f"  ok       {m}")
        for code, m in self.warn:
            print(f"  WARN     [{code}] {m}")
        for code, m in self.hard:
            print(f"  BLOCKED  [{code}] {m}")
        n_hard = len(self.hard) + (len(self.warn) if strict else 0)
        if n_hard:
            print(f"\nGuard: {len(self.hard)} blocking, {len(self.warn)} warning(s).")
        else:
            print(f"\nGuard: clean ({len(self.warn)} warning(s)).")
        return 1 if n_hard else 0


# ── preflight ─────────────────────────────────────────────────────────────

REQUIRED_INPUTS = (
    os.path.join("network", "network.json"),
    os.path.join("validation", "accuracy_metrics.json"),
    os.path.join("data", "reconciled_perturbation_dataset.json"),
    os.path.join("data", "curated_edges.json"),
)

# Printed whenever the run stops because the request was unclear. The
# comparison pipeline is read-only over finished networks: the answer to a
# missing or incomplete network is always a question to the user, never a
# FLASH-P build.
CLARIFY = (
    "STOP — ask the user before going further.\n"
    "  This pipeline compares networks that already exist. It never builds, "
    "completes,\n"
    "  refines or repairs one. Do not run /run-flashp or any BUILDER / "
    "LITERATURE_REVIEW /\n"
    "  REFINEMENT step to resolve this — put the question to the user and wait "
    "for an answer."
)


def existing_networks():
    """Every network directory available to compare."""
    if not os.path.isdir(NETWORKS_DIR):
        return []
    return sorted(
        name for name in os.listdir(NETWORKS_DIR)
        if os.path.isdir(os.path.join(NETWORKS_DIR, name))
        and not name.startswith("_")
    )


def resolve_network(arg):
    """
    Resolve a user-supplied network reference to exactly one existing directory.

    Returns (status, path, candidates). Anything other than status "ok" means
    the reference must be put back to the user — never guessed at, and never
    resolved by building the network.
    """
    raw = (arg or "").strip().rstrip("/")
    if not raw:
        return "not_found", None, []

    available = existing_networks()
    for candidate in (raw, os.path.join(NETWORKS_DIR, os.path.basename(raw))):
        if os.path.isdir(candidate) and os.path.basename(candidate) in available:
            return "ok", candidate.rstrip("/"), []

    base = os.path.basename(raw).lower()
    matches = [n for n in available
               if base in n.lower() or n.lower() in base]
    if not matches:
        matches = difflib.get_close_matches(os.path.basename(raw), available,
                                            n=5, cutoff=0.5)
        return "not_found", None, matches
    if len(matches) > 1:
        return "ambiguous", None, matches
    return "inexact", os.path.join(NETWORKS_DIR, matches[0]), matches


def normalise_trait(text):
    """Loose trait key — the same trait is spelled differently across networks."""
    text = re.sub(r"\([^)]*\)", " ", (text or ""))
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def network_metadata(path):
    try:
        with open(os.path.join(path, "network", "network.json"), encoding="utf-8") as f:
            return json.load(f).get("metadata", {})
    except Exception:
        return {}


def fingerprint(path):
    """Size+mtime of each required input, so we can prove nothing rebuilt it."""
    out = {}
    for rel in REQUIRED_INPUTS:
        full = os.path.join(path, rel)
        if os.path.exists(full):
            st = os.stat(full)
            out[rel] = [st.st_size, round(st.st_mtime, 3)]
    return out


ARCHIVE_DIR = os.path.join(COMPARISONS_DIR, "_archive")


def clear_scratch(work_dir, purge):
    """
    Empty the scratch directory so nothing from the previous pair of species can
    reach this run's report.

    By default the old files are moved to networks/_comparisons/_archive/<run>/
    rather than deleted — they are recoverable, and the archive sits outside the
    scratch directory so no section glob or agent input path reaches it. It is
    still another comparison's content: do not read from it.

    `_prose_*` is cleared for the same reason as `_sec_*`. It was previously
    left behind, which was the more dangerous leak of the two: a stale prose
    file is not a visibly foreign section, it is a plausible sentence about the
    wrong species that Phase 3b renders straight into the report if the agent
    that owns it does not happen to rewrite it.

    `_doi_meta.json` is scoped to this run's `doi_union`, so it goes too; it
    costs nothing to rebuild from _doi_cache.json, which lives outside the
    scratch directory and is deliberately kept — a DOI's title does not depend
    on which two species are being compared.
    """
    patterns = ("_sec_*", "_prose_*", "_doi_meta.json",
                "_sp1_data.json", "_sp2_data.json",
                "_comparison_data.json", "_layout_audit.json", MANIFEST)
    found = []
    for pattern in patterns:
        found.extend(sorted(glob.glob(os.path.join(work_dir, pattern))))
    if not found:
        return

    dest = None
    if not purge:
        label = "previous_run"
        old_manifest = os.path.join(work_dir, MANIFEST)
        if os.path.exists(old_manifest):
            try:
                with open(old_manifest, encoding="utf-8") as f:
                    prev = json.load(f)
                label = "__".join(os.path.basename(prev.get(k, "").rstrip("/"))
                                  for k in ("net1", "net2")) or label
            except Exception:
                pass
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dest = os.path.join(ARCHIVE_DIR, f"{label}_{stamp}")
        os.makedirs(dest, exist_ok=True)

    for path in found:
        if dest:
            os.replace(path, os.path.join(dest, os.path.basename(path)))
        else:
            os.remove(path)

    names = [os.path.basename(p) for p in found]
    where = f"archived to {dest}" if dest else "deleted"
    print(f"  {len(names)} file(s) from a previous run {where}: "
          f"{', '.join(names[:5])}{' …' if len(names) > 5 else ''}")


def preflight(net1, net2, work_dir, purge=False,
              confirm_different_traits=False, confirm_same_species=False):
    rep = Report()
    needs_user = False
    resolved = {}

    for label, arg in (("NET1", net1), ("NET2", net2)):
        status, path, candidates = resolve_network(arg)
        if status == "ok":
            resolved[label] = path
            continue
        needs_user = True
        listing = ", ".join(candidates) if candidates else "(none)"
        if status == "not_found":
            rep.fail("NETWORK-NOT-FOUND",
                     f"{label} '{arg}' does not match any network in "
                     f"{NETWORKS_DIR}/. Closest existing: {listing}. Ask the user "
                     "which existing network they meant.")
        elif status == "ambiguous":
            rep.fail("AMBIGUOUS-NETWORK",
                     f"{label} '{arg}' matches {len(candidates)} networks: "
                     f"{listing}. Ask the user which one to compare — do not pick "
                     "for them.")
        else:  # inexact
            rep.fail("INEXACT-NETWORK",
                     f"{label} '{arg}' is not a directory name. Did you mean "
                     f"'{candidates[0]}'? Confirm with the user, then re-run with "
                     "the full path.")

    if len(resolved) == 2:
        net1, net2 = resolved["NET1"], resolved["NET2"]

        if os.path.abspath(net1) == os.path.abspath(net2):
            needs_user = True
            rep.fail("SAME-NETWORK",
                     "NET1 and NET2 resolve to the same directory. Ask the user "
                     "which two networks they meant.")

        # An existing but unfinished network is a question for the user, not a
        # reason to run any part of the FLASH-P build pipeline.
        for label, net in (("NET1", net1), ("NET2", net2)):
            missing = [rel for rel in REQUIRED_INPUTS
                       if not os.path.exists(os.path.join(net, rel))]
            if missing:
                needs_user = True
                rep.fail("INCOMPLETE-NETWORK",
                         f"{label} '{net}' exists but has not been through the full "
                         f"pipeline — missing {', '.join(missing)}. This pipeline "
                         "cannot supply them. Ask the user whether to point at a "
                         "different network or to run FLASH-P separately first.")

        meta1, meta2 = network_metadata(net1), network_metadata(net2)
        t1, t2 = meta1.get("phenotype", ""), meta2.get("phenotype", "")
        if t1 and t2 and normalise_trait(t1) != normalise_trait(t2) \
                and not confirm_different_traits:
            needs_user = True
            rep.fail("TRAIT-MISMATCH",
                     f"the two networks track different traits — NET1 is '{t1}', "
                     f"NET2 is '{t2}'. A comparison report assumes one shared trait. "
                     "Confirm with the user that this is intended, then re-run with "
                     "--confirm-different-traits.")

        s1, s2 = meta1.get("species", ""), meta2.get("species", "")
        if s1 and s2 and s1 == s2 and not confirm_same_species:
            needs_user = True
            rep.fail("SAME-SPECIES",
                     f"both networks are {s1}. This is a cross-species report, so "
                     "this is usually two versions of one network rather than two "
                     "species. Confirm with the user, then re-run with "
                     "--confirm-same-species.")

    if rep.hard:
        code = rep.render()
        if needs_user:
            print("\n" + CLARIFY)
        return code

    os.makedirs(work_dir, exist_ok=True)

    # Clear anything an earlier run left behind. This is the single most
    # likely way another species' content reaches a new report.
    clear_scratch(work_dir, purge)

    started = time.time()
    manifest = {
        "net1": net1.rstrip("/"),
        "net2": net2.rstrip("/"),
        "started_epoch": started,
        "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)),
        "trait": network_metadata(net1).get("phenotype", ""),
        # Both networks are inputs and must be byte-identical at the end of the
        # run. `verify` re-checks these, so a network built or refined partway
        # through the comparison cannot go unnoticed.
        "inputs_read_only": {
            "net1": fingerprint(net1),
            "net2": fingerprint(net2),
        },
        "note": "Every fact in this run's report must come from net1 and net2. "
                "Both are read-only inputs: this pipeline never builds, completes "
                "or refines a network. Reading an existing comparison report is "
                "prohibited.",
    }
    with open(os.path.join(work_dir, MANIFEST), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    print(f"  scratch dir ready: {work_dir}")
    print(f"  run pinned to: {manifest['net1']}  vs  {manifest['net2']}")
    print(f"  trait: {manifest['trait'] or '(unset)'}")
    print("  both networks are read-only for the rest of this run")
    return rep.render()


# ── verify helpers ────────────────────────────────────────────────────────

def load_manifest(work_dir, rep):
    path = os.path.join(work_dir, MANIFEST)
    if not os.path.exists(path):
        rep.fail("NO-MANIFEST",
                 f"{path} missing — run `comparison_guard.py preflight` before Phase 1. "
                 "Without it there is no way to tell this run's files from the last run's.")
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def read_sections(work_dir):
    out = {}
    for pattern in SECTION_GLOBS:
        for path in sorted(glob.glob(os.path.join(work_dir, pattern))):
            with open(path, encoding="utf-8") as f:
                out[os.path.basename(path)] = f.read()
    return out


def check_freshness(work_dir, manifest, rep):
    """Any section older than the run start is a leftover from another pair."""
    started = manifest.get("started_epoch", 0)
    stale = []
    for pattern in SECTION_GLOBS + ("_sp1_data.json", "_sp2_data.json",
                                    "_comparison_data.json"):
        for path in sorted(glob.glob(os.path.join(work_dir, pattern))):
            if os.path.getmtime(path) < started - 1:
                stale.append(os.path.basename(path))
    if stale:
        rep.fail("STALE-SECTION",
                 "file(s) predate this run and would splice another comparison's "
                 f"content into the report: {', '.join(stale)}. Delete them and "
                 "re-run the agents that produce them.")
    else:
        rep.passed("no section files left over from an earlier run")


def check_networks_untouched(manifest, rep):
    """Both networks must be byte-identical to what preflight saw."""
    recorded = manifest.get("inputs_read_only")
    if not recorded:
        rep.warning("NO-FINGERPRINT",
                    "manifest predates read-only fingerprinting; cannot prove the "
                    "networks were untouched. Re-run preflight to enable this check.")
        return
    changed = []
    for key in ("net1", "net2"):
        net = manifest.get(key)
        if not net:
            continue
        before = recorded.get(key, {})
        after = fingerprint(net)
        for rel in sorted(set(before) | set(after)):
            if before.get(rel) != after.get(rel):
                if rel not in after:
                    changed.append(f"{net}/{rel} (removed)")
                elif rel not in before:
                    changed.append(f"{net}/{rel} (added)")
                else:
                    changed.append(f"{net}/{rel} (modified)")
    if changed:
        rep.fail("NETWORK-MODIFIED",
                 "network input(s) changed during this comparison: "
                 f"{', '.join(changed[:6])}{' …' if len(changed) > 6 else ''}. "
                 "The comparison pipeline is read-only — it must never build, "
                 "refine or repair a network. Re-run preflight and start the "
                 "comparison again from the settled networks.")
    else:
        rep.passed("both networks unchanged since preflight (read-only respected)")


def check_manifest_match(cmp_data, manifest, rep):
    for key, net in (("sp1", manifest.get("net1")), ("sp2", manifest.get("net2"))):
        if not net:
            continue
        slug = os.path.basename(net.rstrip("/"))
        got = cmp_data.get(key, {}).get("species_slug", "")
        if got and got not in slug and slug not in got:
            rep.fail("NET-MISMATCH",
                     f"{key} in _comparison_data.json is '{got}' but the run is "
                     f"pinned to '{slug}' — the merged data is from a different pair.")
    if not rep.hard:
        rep.passed("merged data matches the two networks this run is pinned to")


def other_network_slugs(manifest):
    """Slugs of every OTHER network folder, plus existing comparison filenames."""
    mine = {os.path.basename(manifest.get(k, "").rstrip("/")) for k in ("net1", "net2")}
    slugs = set()
    if os.path.isdir(NETWORKS_DIR):
        for name in os.listdir(NETWORKS_DIR):
            path = os.path.join(NETWORKS_DIR, name)
            if os.path.isdir(path) and not name.startswith("_") and name not in mine:
                slugs.add(name)
    reports = set()
    for path in glob.glob(os.path.join(COMPARISONS_DIR, "*comparison*.html")):
        base = os.path.basename(path)
        if base != "comparison_template.html":
            reports.add(base)
    return slugs, reports


def other_species_names(manifest, cmp_data):
    """Scientific/common names belonging to networks other than these two."""
    mine = set()
    for key in ("sp1", "sp2"):
        sp = cmp_data.get(key, {})
        for field in ("species_scientific", "species_common", "species_slug"):
            if sp.get(field):
                mine.add(sp[field])
    my_dirs = {os.path.basename(manifest.get(k, "").rstrip("/")) for k in ("net1", "net2")}

    names = set()
    if not os.path.isdir(NETWORKS_DIR):
        return names
    for name in sorted(os.listdir(NETWORKS_DIR)):
        path = os.path.join(NETWORKS_DIR, name, "network", "network.json")
        if name in my_dirs or not os.path.exists(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                meta = json.load(f).get("metadata", {})
        except Exception:
            continue
        for field in ("species", "species_scientific", "species_common"):
            val = meta.get(field)
            if val and val not in mine:
                names.add(val)
    return names


# ── verify: content provenance ────────────────────────────────────────────

def check_foreign_identity(sections, manifest, cmp_data, rep):
    slugs, reports = other_network_slugs(manifest)
    foreign_names = other_species_names(manifest, cmp_data)

    hits = []
    for fname, text in sections.items():
        for slug in slugs:
            if slug in text:
                hits.append((fname, f"network folder '{slug}'"))
        for base in reports:
            if base in text:
                hits.append((fname, f"existing report filename '{base}'"))
        if fname in IDENTITY_SECTIONS:
            for name in foreign_names:
                if re.search(rf"\b{re.escape(name)}\b", text):
                    hits.append((fname, f"another network's species '{name}' "
                                        "in an identity slot"))
    if hits:
        for fname, what in hits:
            rep.fail("FOREIGN-CONTENT",
                     f"{fname} references {what} — content appears to have been "
                     "taken from another comparison, not from this run's inputs.")
    else:
        rep.passed("no references to other networks or existing reports")


def check_dois(sections, cmp_data, rep):
    allowed = set(cmp_data.get("doi_union", []))
    if not allowed:
        rep.warning("NO-DOI-UNION", "_comparison_data.json has an empty doi_union; "
                                    "DOI provenance could not be checked")
        return
    offenders = {}
    for fname, text in sections.items():
        for doi in extract_dois(text):
            if doi not in allowed:
                offenders.setdefault(fname, set()).add(doi)
    if offenders:
        for fname, dois in sorted(offenders.items()):
            sample = ", ".join(sorted(dois)[:4])
            rep.fail("UNSOURCED-DOI",
                     f"{fname} cites {len(dois)} DOI(s) that are on no edge of either "
                     f"network in this run: {sample}"
                     f"{' …' if len(dois) > 4 else ''}. Every citation must come from "
                     "this run's curated edges — not from another report and not from "
                     "recall.")
    else:
        rep.passed("every DOI cited traces to an edge in one of the two networks")


def check_canvas_ids(sections, cmp_data, rep):
    canvas = sections.get("_sec_canvas.js")
    if canvas is None:
        rep.warning("NO-CANVAS", "_sec_canvas.js not present")
        return None
    panels = {}
    for var in ("SP1_DATA", "SP2_DATA"):
        m = re.search(re.escape(f"const {var}") + r"\s*=\s*(\{.*?\});\s*\n", canvas, re.S)
        if not m:
            rep.fail("CANVAS-PARSE", f"could not parse {var} out of _sec_canvas.js")
            continue
        try:
            panels[var] = json.loads(m.group(1))
        except json.JSONDecodeError as exc:
            rep.fail("CANVAS-PARSE", f"{var} is not valid JSON: {exc}")
    if len(panels) != 2:
        return None

    known = {n["id"] for key in ("sp1", "sp2")
             for n in cmp_data.get(key, {}).get("nodes", [])}
    for var, panel in panels.items():
        unknown = sorted({n["id"] for n in panel.get("nodes", [])} - known)
        if unknown:
            rep.fail("FOREIGN-NODE",
                     f"{var} contains node(s) present in neither network: "
                     f"{', '.join(unknown[:6])}{' …' if len(unknown) > 6 else ''}")
    if not any(c == "FOREIGN-NODE" for c, _ in rep.hard):
        rep.passed("every canvas node exists in one of the two networks")
    return panels


def check_shared_tests(sections, cmp_data, rep):
    js = sections.get("_sec_shared_tests.js")
    if js is None:
        rep.warning("NO-SHARED-TESTS", "_sec_shared_tests.js not present")
        return
    m = re.search(r"const SHARED_TESTS\s*=\s*(\[.*?\]);\s*\n", js, re.S)
    if not m:
        rep.fail("TESTS-PARSE", "could not parse SHARED_TESTS out of _sec_shared_tests.js")
        return
    try:
        rows = json.loads(m.group(1))
    except json.JSONDecodeError as exc:
        rep.fail("TESTS-PARSE", f"SHARED_TESTS is not valid JSON: {exc}")
        return
    allowed = {r.get("gene") for r in cmp_data.get("shared_tests", [])}
    unknown = sorted({r.get("gene") for r in rows} - allowed)
    if unknown:
        rep.fail("FOREIGN-TEST",
                 f"SHARED_TESTS contains {len(unknown)} perturbation(s) that are not in "
                 f"this run's shared test set: {', '.join(str(u) for u in unknown[:6])}"
                 f"{' …' if len(unknown) > 6 else ''}")
    elif len(rows) != len(cmp_data.get("shared_tests", [])):
        rep.warning("TEST-COUNT",
                    f"SHARED_TESTS has {len(rows)} rows but the merge computed "
                    f"{len(cmp_data.get('shared_tests', []))}")
    else:
        rep.passed("shared perturbation table matches the computed merge")


def check_direction_values(cmp_data, rep):
    """
    The report template keys its arrow rendering off the long-form direction
    words — dirSymbol() tests d==='increased' / 'decreased'. Anything else
    renders as "— no change", so a short code that merge_comparison.py failed to
    normalise turns every affected row into a silent wrong answer rather than a
    visible error.
    """
    allowed = {"increased", "decreased", "unchanged", None}
    stray = {}
    for row in cmp_data.get("shared_tests", []):
        for field in ("exp", "m_pred", "c_pred"):
            val = row.get(field)
            if val not in allowed:
                stray.setdefault(val, 0)
                stray[val] += 1
    if stray:
        listing = ", ".join(f"'{v}' ×{n}" for v, n in sorted(stray.items(),
                                                             key=lambda kv: str(kv[0])))
        rep.fail("UNNORMALISED-DIRECTION",
                 f"shared_tests carries direction value(s) the report cannot render: "
                 f"{listing}. The template only understands 'increased' / "
                 "'decreased' / 'unchanged'; anything else silently displays as "
                 "\"— no change\". Add the code to DIR_ALIASES in "
                 "merge_comparison.py and re-run the merge.")
    else:
        rep.passed("all direction values are in the long form the template renders")


def check_accuracy_numbers(sections, cmp_data, rep):
    html = sections.get("_sec_accuracy.html")
    if html is None:
        rep.warning("NO-ACCURACY", "_sec_accuracy.html not present")
        return
    allowed = set()
    for key in ("sp1", "sp2"):
        acc = cmp_data.get(key, {}).get("accuracy", {})
        for method, vals in acc.items():
            if isinstance(vals, dict) and "pct" in vals:
                try:
                    allowed.add(round(float(vals["pct"]), 1))
                except (TypeError, ValueError):
                    pass
    if not allowed:
        rep.warning("NO-ACCURACY-DATA", "no per-method accuracy found to check against")
        return
    quoted = {round(float(v), 1) for v in PCT_RE.findall(html)}
    stray = sorted(quoted - allowed)
    if stray:
        rep.fail("UNSOURCED-ACCURACY",
                 f"_sec_accuracy.html quotes percentage(s) that match no validation "
                 f"result in either network: {', '.join(f'{v}%' for v in stray)}. "
                 "Accuracy figures must be read from this run's accuracy_metrics.json.")
    else:
        rep.passed("every accuracy figure matches a validation result in this run")


# ── verify: table formatting ───────────────────────────────────────────────
#
# House style for every <table> the Accuracy, Provenance and Perturbations
# agents write — see "Table formatting contract" in COMPARISON_AGENT.md. Only
# the mechanical parts are checkable by regex; the rest (which column gets
# .dim, whether a row earns the ★ marker) is judgement the guard can't verify.

TABLE_OPEN_RE = re.compile(r"<table\b")
TABLE_WRAPPED_RE = re.compile(r'<div class="table-wrap">\s*<table\b')
BARE_BADGE_RE = re.compile(r"<td[^>]*>\s*(Pass|Fail|PASS|FAIL|pass|fail)\s*</td>")
BARE_DIRECTION_RE = re.compile(
    r"<td[^>]*>\s*(increased|decreased|unchanged|no_change)\s*</td>", re.IGNORECASE)
EMPTY_CELL_RE = re.compile(r"<td[^>]*>\s*</td>")
NA_TEXT_RE = re.compile(r"<td[^>]*>\s*(N/A|n/a)\s*</td>")


APPLIES_ROW_RE = re.compile(
    r'<strong class="mod-name">(.*?)</strong>.*?'
    r'<td class="tc">(.*?)</td>', re.S)
TAG_RE = re.compile(r"<[^>]+>")
APPLIES_CLASS_RE = re.compile(r'class="applies (applies-[\w-]+)"')


def check_applies_to(sections, cmp_data, work_dir, rep):
    """The 'Applies to' column is the one edge-source cell checkable against the data.

    render_sections.py derives it, so a mismatch means the rendered rows were
    hand-edited after the fact — which is exactly the failure this catches.
    """
    rows_html = sections.get("_sec_edge_source_rows.html")
    prose_path = os.path.join(work_dir, "_prose_edge_sources.json")
    if rows_html is None or not os.path.exists(prose_path):
        return
    try:
        with open(prose_path, encoding="utf-8") as f:
            modules = json.load(f).get("modules", [])
    except json.JSONDecodeError as exc:
        rep.fail("APPLIES-TO-MISMATCH",
                 f"_prose_edge_sources.json is not valid JSON ({exc})")
        return

    def common(key):
        sp = cmp_data.get(key, {})
        return (sp.get("species_common") or sp.get("species_slug")
                or (sp.get("species_scientific", "").split() or ["Species"])[0])

    expected, unknown_nodes = {}, []
    all_nodes = {n["id"] for k in ("sp1", "sp2")
                 for n in cmp_data.get(k, {}).get("nodes", [])}
    for mod in modules:
        members = set(mod.get("nodes") or [])
        unknown_nodes += [n for n in sorted(members) if n not in all_nodes]
        hits = [k for k in ("sp1", "sp2")
                if any(e.get("t") in members
                       for e in cmp_data.get(k, {}).get("edges", []))]
        if hits:
            expected[(mod.get("name") or "").strip()] = (
                "Both" if len(hits) == 2 else common(hits[0]),
                "applies-shared" if len(hits) == 2 else f"applies-{hits[0]}")

    bad = []
    for name, cell in APPLIES_ROW_RE.findall(rows_html):
        name = name.strip()
        claimed = TAG_RE.sub("", cell).strip()
        want = expected.get(name)
        if want is None:
            bad.append(f"row '{name}' has no module in _prose_edge_sources.json")
            continue
        if claimed != want[0]:
            bad.append(f"row '{name}' claims '{claimed}' but its edges are in "
                       f"'{want[0]}'")
        # The species tint must name the same species as the text, or the colour
        # tells the reader the opposite of the word next to it.
        tint = APPLIES_CLASS_RE.search(cell)
        if not tint:
            bad.append(f"row '{name}' has no species tint on its 'Applies to' cell")
        elif tint.group(1) != want[1]:
            bad.append(f"row '{name}' is tinted '{tint.group(1)}' but reads "
                       f"'{claimed}' ({want[1]})")
    if bad:
        rep.fail("APPLIES-TO-MISMATCH",
                 "_sec_edge_source_rows.html: " + "; ".join(bad[:4])
                 + ". 'Applies to' is derived from the two networks — re-run "
                   "render_sections.py --stage prose rather than editing rows.")
    else:
        rep.passed("every 'Applies to' cell matches the module's edges")
    if unknown_nodes:
        rep.warning("UNKNOWN-MODULE-NODE",
                    f"{len(unknown_nodes)} module node(s) exist in neither "
                    f"network, e.g. {', '.join(unknown_nodes[:5])}")


DIFF_COL_RE = re.compile(r'<div class="diff-col (sp1-col|shared-col|sp2-col)"')


def split_diff_columns(html):
    """The three .diff-col blocks of _sec_differences.html, keyed by modifier.

    Sliced between column markers rather than matched as balanced elements:
    each column nests .diff-item divs, so a regex for the closing </div> would
    stop at the first child. Anything after the last column (the rewiring
    .diff-cards block) is excluded — a node named only in a rewiring card is
    not represented in the table.
    """
    marks = [(m.start(), m.group(1)) for m in DIFF_COL_RE.finditer(html)]
    cols = {}
    for i, (start, name) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(html)
        cols[name] = html[start:end]
    if marks:
        tail = html.find('class="diff-cards"', marks[-1][0])
        if tail != -1:
            cols[marks[-1][1]] = html[marks[-1][0]:tail]
    return cols


def check_differences_coverage(sections, cmp_data, rep):
    """Every conserved and species-unique node must be named in the diff-grid.

    _sec_differences.html is the one hand-written section, so its coverage is a
    judgement call that silently degrades: an agent summarising "key hubs"
    leaves most of the conserved column unrepresented, and the reader cannot
    tell a node that was omitted for brevity from one the networks disagree on.
    Each node must appear in ITS OWN column, so a shared node listed under a
    species — or vice versa — does not count as covered.
    """
    html = sections.get("_sec_differences.html")
    if html is None:
        return
    cols = split_diff_columns(html)
    missing_cols = [c for c in ("sp1-col", "shared-col", "sp2-col") if c not in cols]
    if missing_cols:
        rep.fail("DIFF-GRID-SHAPE",
                 "_sec_differences.html is missing the "
                 f"{', '.join(missing_cols)} block(s) — the diff-grid needs all "
                 "three .diff-col children in the order sp1-col, shared-col, sp2-col.")
        return

    def named(col_html):
        return TAG_RE.sub(" ", col_html)

    wanted = (
        ("sp1-col", "sp1_only_nodes", f"{_common(cmp_data, 'sp1')}-only"),
        ("shared-col", "shared_nodes", "conserved"),
        ("sp2-col", "sp2_only_nodes", f"{_common(cmp_data, 'sp2')}-only"),
    )
    problems, covered, total = [], 0, 0
    for col, key, label in wanted:
        text = named(cols[col])
        nodes = cmp_data.get(key, [])
        total += len(nodes)
        gone = [n for n in nodes
                if not re.search(r"\b" + re.escape(n) + r"\b", text)]
        covered += len(nodes) - len(gone)
        if gone:
            shown = ", ".join(gone[:6])
            more = f" (+{len(gone) - 6} more)" if len(gone) > 6 else ""
            problems.append(f"{len(gone)} of {len(nodes)} {label} node(s) are "
                            f"not named in the {col} column: {shown}{more}")
    if problems:
        rep.fail("DIFF-NODE-MISSING",
                 "_sec_differences.html: " + "; ".join(problems)
                 + ". Every conserved and species-unique node must be "
                   "represented in the diff-grid — group them into themed "
                   ".diff-item rows rather than dropping them.")
    else:
        rep.passed(f"all {total} conserved and species-unique nodes are named "
                   "in the structural-differences table")


def check_rewiring_coverage(sections, cmp_data, work_dir, rep):
    """Every computed rewiring event lands in exactly one card.

    The cards are the reader's only account of how the two networks differ in
    wiring, so an event in no card is a difference the report silently denies,
    and one in two cards is double-counted against a numbered list. Grouping is
    the agent's judgement; coverage is arithmetic, so it is checked here.
    """
    if "_sec_rewiring.html" not in sections:
        return
    events = cmp_data.get("rewiring_events", [])
    if not events:
        rep.passed("no rewiring events to cover")
        return
    prose_path = os.path.join(work_dir, "_prose_rewiring.json")
    if not os.path.exists(prose_path):
        rep.fail("REWIRING-UNCOVERED",
                 f"_prose_rewiring.json is missing but the merge computed "
                 f"{len(events)} rewiring event(s) — every one must be "
                 f"explained in a card.")
        return
    try:
        with open(prose_path, encoding="utf-8") as f:
            groups = json.load(f).get("groups", [])
    except json.JSONDecodeError as exc:
        rep.fail("REWIRING-UNCOVERED",
                 f"_prose_rewiring.json is not valid JSON ({exc})")
        return

    keys = {f"{e.get('s')}||{e.get('t')}" for e in events}
    claimed = {}
    for i, grp in enumerate(groups, 1):
        for k in grp.get("edges") or []:
            claimed.setdefault(k, []).append(i)

    problems = []
    missing = sorted(keys - set(claimed))
    if missing:
        problems.append(f"{len(missing)} event(s) belong to no group: "
                        + ", ".join(missing[:4]))
    dupes = sorted(k for k, hits in claimed.items() if len(hits) > 1)
    if dupes:
        problems.append(f"{len(dupes)} event(s) claimed by more than one group: "
                        + ", ".join(dupes[:4]))
    unknown = sorted(set(claimed) - keys)
    if unknown:
        problems.append(f"{len(unknown)} group edge(s) are not rewiring events: "
                        + ", ".join(unknown[:4]))
    if problems:
        rep.fail("REWIRING-UNCOVERED",
                 "_prose_rewiring.json: " + "; ".join(problems)
                 + ". Every rewiring event in _comparison_data.json must appear "
                   "in exactly one group, then re-run "
                   "render_sections.py --stage prose.")
    else:
        rep.passed(f"all {len(keys)} rewiring events appear in exactly one card")


def _common(cmp_data, key):
    sp = cmp_data.get(key, {})
    return (sp.get("species_common") or sp.get("species_slug")
            or (sp.get("species_scientific", "").split() or ["Species"])[0])


def check_table_formatting(sections, rep):
    hit_any = False
    for fname, text in sections.items():
        # A section may ship rows only, with its <table>/<thead> pinned in the
        # template (EDGE_SOURCE_ROWS). Gating on "<table>" alone would skip the
        # cell-content checks for exactly those rows, so admit bare <tr> too.
        if not fname.endswith(".html") or ("<table" not in text and "<tr" not in text):
            continue
        hit_any = True

        total = len(TABLE_OPEN_RE.findall(text))
        wrapped = len(TABLE_WRAPPED_RE.findall(text))
        if total and wrapped < total:
            rep.fail("TABLE-NOT-WRAPPED",
                     f"{fname} has {total} <table> but only {wrapped} wrapped in "
                     '<div class="table-wrap">. Every table needs the wrapper so it '
                     "scrolls instead of overflowing on narrow viewports.")

        badge = BARE_BADGE_RE.findall(text)
        if badge:
            rep.fail("TABLE-BARE-BADGE-TEXT",
                     f'{fname} has {len(badge)} cell(s) with bare "{badge[0]}" text. '
                     'Pass/fail results must be a <span class="badge badge-pass|'
                     'badge-fail|badge-limit">, never plain cell text.')

        direction = BARE_DIRECTION_RE.findall(text)
        if direction:
            rep.fail("TABLE-BARE-DIRECTION-TEXT",
                     f'{fname} has {len(direction)} cell(s) with the raw word '
                     f'"{direction[0]}". Direction must render as ↑/↓/"— no change" '
                     'inside .direction-up / .direction-dn / .direction-nc, never the '
                     "enum word.")

        empty = EMPTY_CELL_RE.findall(text)
        if empty:
            rep.fail("TABLE-EMPTY-CELL",
                     f"{fname} has {len(empty)} empty <td> cell(s). A missing or "
                     "inapplicable value must render as an em dash —, never a "
                     "blank cell.")

        na = NA_TEXT_RE.findall(text)
        if na:
            rep.fail("TABLE-NA-TEXT",
                     f"{fname} has {len(na)} cell(s) reading \"N/A\". Use an em dash "
                     "—, not the text N/A.")

    if hit_any and not any(c.startswith("TABLE-") for c, _ in rep.hard):
        rep.passed("tables follow the house formatting contract")


# ── verify: no inline overrides of pinned layout ──────────────────────────

# Properties the template pins deliberately and a section must not re-set
# inline. `grid-template-columns` in particular: the .diff-grid ratio is fixed
# so the two species columns stay equal and content cannot reflow them, which
# is what makes the structural-differences panels comparable between reports.
PINNED_PROPS = ("grid-template-columns", "grid-template", "border-color")
INLINE_STYLE_RE = re.compile(r'style\s*=\s*"([^"]*)"', re.I)


def check_layout_overrides(sections, rep):
    offenders = {}
    for fname, text in sections.items():
        if not fname.endswith(".html"):
            continue
        for decl in INLINE_STYLE_RE.findall(text):
            low = decl.lower()
            for prop in PINNED_PROPS:
                if re.search(rf"(^|;)\s*{re.escape(prop)}\s*:", low):
                    offenders.setdefault(fname, set()).add(prop)
    if offenders:
        for fname, props in sorted(offenders.items()):
            rep.fail("PINNED-LAYOUT-OVERRIDE",
                     f"{fname} sets {', '.join(sorted(props))} in an inline style. "
                     "The template pins these so every report comes out the same "
                     "shape — a per-report override is how column widths and "
                     "species colours drift. Remove it, or change the rule in "
                     "comparison_template.html so it applies to all reports.")
    else:
        rep.passed("no inline overrides of the template's pinned layout")


# ── verify: CSS classes exist ─────────────────────────────────────────────

# Pipeline source, so it sits beside this file rather than under networks/,
# which is generated output. Resolved from __file__ so the guard works whatever
# the caller's working directory is.
TEMPLATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "comparison_template.html")
STYLE_BLOCK_RE = re.compile(r"<style\b[^>]*>(.*?)</style>", re.S | re.I)
CSS_CLASS_RE = re.compile(r"\.(-?[_a-zA-Z][\w-]*)")
CLASS_ATTR_RE = re.compile(r'class\s*=\s*"([^"]*)"')
# Classes the template's own JS attaches at runtime rather than in markup.
JS_CLASS_RE = re.compile(
    r"""classList\.(?:add|remove|toggle|contains)\(\s*['"]([\w-]+)['"]"""
    r"""|querySelectorAll?\(\s*['"]\.([\w-]+)""")


def template_known_classes():
    """Every class the template defines in CSS, uses in markup, or sets from JS."""
    if not os.path.exists(TEMPLATE_PATH):
        return None
    with open(TEMPLATE_PATH, encoding="utf-8") as f:
        tpl = f.read()

    known = set()
    for block in STYLE_BLOCK_RE.findall(tpl):
        known.update(CSS_CLASS_RE.findall(block))
    # The template's own markup is by definition house style, including any
    # structural class carried purely for JS hooks.
    for attr in CLASS_ATTR_RE.findall(tpl):
        known.update(attr.split())
    for a, b in JS_CLASS_RE.findall(tpl):
        known.add(a or b)
    known.discard("")
    return known


def check_css_classes(sections, rep):
    known = template_known_classes()
    if known is None:
        rep.warning("NO-TEMPLATE",
                    f"{TEMPLATE_PATH} not found; cannot check CSS classes")
        return

    offenders = {}
    for fname, text in sections.items():
        if not fname.endswith(".html"):
            continue
        used = set()
        for attr in CLASS_ATTR_RE.findall(text):
            used.update(attr.split())
        undefined = sorted(used - known)
        if undefined:
            offenders[fname] = undefined

    if offenders:
        for fname, classes in sorted(offenders.items()):
            listing = ", ".join(f".{c}" for c in classes[:8])
            rep.fail("CSS-UNDEFINED-CLASS",
                     f"{fname} uses {len(classes)} class(es) the template "
                     f"stylesheet does not define: {listing}"
                     f"{' …' if len(classes) > 8 else ''}. Those elements render "
                     "unstyled. Use an existing class, or add the rule to "
                     "comparison_template.html.")
    else:
        rep.passed("every CSS class used is defined in the template stylesheet")


# ── verify: canvas style ──────────────────────────────────────────────────

def check_canvas_style(panels, rep, band=None):
    """Orthogonality, port attachment and band containment.

    `band` is the extent hierarchical_layout.py recorded for THIS run. Neither
    edge of the drawing is a constant any more — the height has been an output
    of size_bands() for a while and the width is now an output of solve_width()
    — so checking against the module constants flagged every node below
    y=1400 on a normal 17-layer drawing, and would flag every node right of
    x=570 now. The constants remain the fallback for a run with no audit.
    """
    if not panels:
        return
    sp1, sp2 = panels["SP1_DATA"], panels["SP2_DATA"]
    bx = (band or {}).get("x") or [X_MIN, X_MAX]
    by = (band or {}).get("y") or [Y_TOP, Y_BOTTOM_MAX]

    diagonals = 0
    collisions = set()
    out_of_band = []
    bad_ports = 0
    for panel in (sp1, sp2):
        nodes = {n["id"]: n for n in panel.get("nodes", [])}
        for n in nodes.values():
            if not (bx[0] - 1 <= n["x"] <= bx[1] + 1
                    and by[0] - 1 <= n["y"] <= by[1] + 1):
                out_of_band.append(n["id"])
        for e in panel.get("edges", []):
            bp = e.get("bp") or []
            if len(bp) < 2:
                rep.fail("NO-WAYPOINTS", f"edge {e['s']}→{e['t']} has no bp polyline")
                continue
            # A port sits a fixed inset from the node centre — normally on the
            # top or bottom boundary, so the offset is in y; but a node with
            # more edges on one side than its glyph can hold sends the overflow
            # out of its left or right face, where the same inset is in x. Both
            # are attachments; what would not be one is a polyline end that is
            # near neither.
            for node, end, arriving in ((nodes.get(e["s"]), bp[0], False),
                                        (nodes.get(e["t"]), bp[-1], True)):
                if not node:
                    continue
                # Both coordinates matter. Checking only the inset lets an end
                # sit the right distance below its node and sixty px to the side
                # of it — still a detached edge, and one that reads as belonging
                # to whatever it happens to land on instead.
                #
                # The inset is not one number: it is whatever clears the shape
                # this node draws as, and a species-unique node draws larger.
                # The guard cannot see which panel owns a unique node, so accept
                # either size — the point is to catch ends nowhere near their
                # node, not to re-derive the layout's arithmetic.
                ty = node.get("ty", "GENE")
                dx, dy = abs(end[0] - node["x"]), abs(end[1] - node["y"])
                insets = {HL.glyph_metrics(ty, u)[1] for u in (False, True)}
                if not arriving:
                    insets.add(PORT_INSET)   # a leaving stub draws no symbol
                x_max = HL.glyph_metrics(ty)[2]
                on_face = (any(abs(dy - i) <= 1.5 for i in insets)
                           and dx <= x_max + 1.5)
                on_side = (any(abs(dx - i) <= 1.5 for i in insets)
                           and dy <= HL.SIDE_PORT_Y_MAX + 1.5)
                if not (on_face or on_side):
                    bad_ports += 1
            for a, b in zip(bp, bp[1:]):
                if abs(b[0] - a[0]) > AXIS_EPS and abs(b[1] - a[1]) > AXIS_EPS:
                    diagonals += 1
        # "Crosses an unrelated node" is defined once, in hierarchical_layout,
        # because simplify_bends consults it before it keeps a bend-removing
        # move. Two definitions would let the layout straighten an edge through
        # a glyph the gate then complains about.
        collisions |= HL.audit_node_hits(panel.get("nodes", []),
                                         panel.get("edges", []))

    if diagonals:
        rep.fail("NON-ORTHOGONAL",
                 f"{diagonals} edge segment(s) are diagonal. The house style is "
                 "orthogonal routing — regenerate with hierarchical_layout.py.")
    else:
        rep.passed("all edge segments are orthogonal")

    if bad_ports:
        rep.warning("PORT-OFFSET",
                    f"{bad_ports} polyline end(s) do not sit on the node boundary "
                    f"(±{PORT_INSET}px)")
    if out_of_band:
        rep.fail("OUT-OF-BAND",
                 f"{len(out_of_band)} node(s) fall outside the band this run "
                 f"recorded, x∈[{bx[0]},{bx[1]}] y∈[{by[0]},{by[1]}]: "
                 f"{', '.join(out_of_band[:6])}")
    if collisions:
        uniq = sorted(set(collisions))
        rep.warning("EDGE-THROUGH-NODE",
                    f"{len(uniq)} edge segment(s) pass through an unrelated node, e.g. "
                    + "; ".join(f"{s}→{t} over {n}" for s, t, n in uniq[:3]))

    # Registration: the whole point of laying both panels out together.
    n1 = {n["id"]: (n["x"], n["y"]) for n in sp1.get("nodes", [])}
    n2 = {n["id"]: (n["x"], n["y"]) for n in sp2.get("nodes", [])}
    shared = set(n1) & set(n2)
    misplaced = sorted(k for k in shared if n1[k] != n2[k])
    e1 = {(e["s"], e["t"]): e.get("bp") for e in sp1.get("edges", [])}
    e2 = {(e["s"], e["t"]): e.get("bp") for e in sp2.get("edges", [])}
    shared_e = set(e1) & set(e2)
    misrouted = sorted(k for k in shared_e if e1[k] != e2[k])

    if misplaced:
        rep.fail("UNREGISTERED-NODE",
                 f"{len(misplaced)} of {len(shared)} conserved node(s) sit at different "
                 f"coordinates in the two panels ({', '.join(misplaced[:6])}). The panels "
                 "must be pixel-registered so conserved biology lines up.")
    elif shared:
        rep.passed(f"all {len(shared)} conserved nodes are registered across panels")
    if misrouted:
        rep.fail("UNREGISTERED-EDGE",
                 f"{len(misrouted)} of {len(shared_e)} conserved edge(s) are routed "
                 "differently in the two panels.")
    elif shared_e:
        rep.passed(f"all {len(shared_e)} conserved edges are routed identically")


def check_edge_overlap(panels, rep):
    """Edges the reader cannot pick apart.

    Overlap is defined once, in hierarchical_layout.audit_overlaps, so the gate
    and the layout's own audit can never drift into two different notions of it.

    Coincident segments are a hard failure: they are the same ink, so no amount
    of zooming separates them and clicking one gives you the other's citation.
    Sub-threshold pairs out in open field are a routing bug and warn. Sub-
    threshold pairs against a node are the port fan — a high-degree node cannot
    spread its stubs across a 20px glyph, and the renderer's edge chooser is
    what resolves those — so they are not reported.
    """
    if not panels:
        return
    for name, panel in (("SP1", panels["SP1_DATA"]), ("SP2", panels["SP2_DATA"])):
        r = HL.audit_overlaps(panel.get("nodes", []), panel.get("edges", []))
        if r["collinear"]:
            detail = "; ".join(r["worst"][:3])
            rep.fail("EDGE-OVERLAP",
                     f"{name}: {r['collinear']} pair(s) of edge segments are drawn on top "
                     f"of each other ({detail}). Regenerate with hierarchical_layout.py.")
        elif r["segments"]:
            rep.passed(f"{name}: no coincident edge segments ({r['segments']} legs)")
        if r["open_field"]:
            rep.warning("EDGE-CROWDED",
                        f"{name}: {r['open_field']} edge-segment pair(s) sit closer than the "
                        f"{r['threshold_world']:.1f}-unit pick threshold away from any node "
                        f"(fit scale ≈ {r['fit_scale_estimate']}).")

        # Jaggedness is the other half of readability, and it moves against
        # overlap: the cheapest way to separate two edges is to bend one of
        # them. Warn rather than fail — a bend is always followable, unlike
        # coincident ink — but say so, because a drawing that has drifted back
        # to a staircase per layer is one nobody can trace by eye.
        edges = panel.get("edges", [])
        bends = [max(0, len(e.get("bp") or []) - 2) for e in edges]
        if bends:
            mean = sum(bends) / len(bends)
            jagged = sum(1 for b in bends if b > MAX_EDGE_BENDS)
            if mean > MAX_MEAN_BENDS or jagged > MAX_JAGGED_SHARE * len(bends):
                rep.warning("EDGE-JAGGED",
                            f"{name}: {sum(bends)} bends over {len(edges)} edges "
                            f"({mean:.1f} mean, {max(bends)} worst, {jagged} edge(s) over "
                            f"{MAX_EDGE_BENDS} bends; budget {MAX_MEAN_BENDS} mean and "
                            f"{MAX_JAGGED_SHARE:.0%} of edges). Long edges should read as "
                            "columns — check straighten_chains and simplify_bends in "
                            "hierarchical_layout.py.")


def load_layout_audit(work_dir):
    """`_layout_audit.json`, or None. The band and the label size are solved
    per run, so the checks that depend on them read the run's own record."""
    path = os.path.join(work_dir, "_layout_audit.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def check_labels_and_band(work_dir, panels, rep, audit=None):
    """Node names that collide, and rows squeezed past their own separations.

    Both are recorded by hierarchical_layout.py on every run and neither was
    gated. `layer_overflow` in particular only ever printed a WARNING to
    stdout, so a row compressed until its glyphs touched shipped silently.

    The label size is solved per run, so it is read back from the audit and the
    measurement redone here rather than trusted — same posture as the overlap
    gate, which recomputes instead of reading a number off the file.
    """
    if not panels:
        return
    if audit is None:
        audit = load_layout_audit(work_dir)
    if audit is None:
        rep.fail("LAYOUT-AUDIT-UNREADABLE",
                 "_layout_audit.json is missing or unparseable — re-run "
                 "hierarchical_layout.py.")
        return

    overflow = audit.get("layer_overflow") or {}
    if overflow:
        worst = max(overflow.values())
        rep.fail("LAYER-OVERFLOW",
                 f"{len(overflow)} layer(s) were compressed past their minimum "
                 f"separations to fit the x band (worst {worst:.0f} units over): "
                 f"{overflow}. Glyphs and names end up closer than they are drawn "
                 "wide. The band is solved from demand in hierarchical_layout.py — "
                 "an overflow here means it could not reach what the row needed.")
    else:
        band = audit.get("x_band") or {}
        rep.passed(f"no layer overflowed the x band "
                   f"(band {band.get('width', '?')} for a demand of "
                   f"{band.get('natural_demand', '?')})")

    size = (audit.get("label") or {}).get("world_size")
    if not size:
        return
    ids = [n["id"] for p in panels.values() for n in p.get("nodes", [])]
    HL.plan_labels(sorted(set(ids)), size)
    hits = sorted(set(HL.audit_label_overlaps(panels["SP1_DATA"].get("nodes", [])))
                  | set(HL.audit_label_overlaps(panels["SP2_DATA"].get("nodes", []))))
    if hits:
        rep.fail("LABEL-OVERLAP",
                 f"{len(hits)} pair(s) of node names are drawn on top of each other "
                 f"({'; '.join(hits[:4])}). A name overlapping its neighbour's reads "
                 "as neither. sep() reserves for this — regenerate with "
                 "hierarchical_layout.py.")
    else:
        rendered = (audit.get("label") or {}).get("rendered_px")
        rep.passed(f"no node names overlap (drawn at {size} world units, "
                   f"≈{rendered} px at the panel fit)")


# ── verify entry point ────────────────────────────────────────────────────

def verify(work_dir, strict=False):
    rep = Report()
    manifest = load_manifest(work_dir, rep)
    if manifest is None:
        return rep.render(strict)

    print(f"  run: {manifest.get('net1')}  vs  {manifest.get('net2')}"
          f"  (started {manifest.get('started')})")

    check_freshness(work_dir, manifest, rep)
    check_networks_untouched(manifest, rep)

    data_path = os.path.join(work_dir, "_comparison_data.json")
    if not os.path.exists(data_path):
        rep.fail("NO-MERGE", f"{data_path} missing — run merge_comparison.py first")
        return rep.render(strict)
    with open(data_path, encoding="utf-8") as f:
        cmp_data = json.load(f)

    check_manifest_match(cmp_data, manifest, rep)

    sections = read_sections(work_dir)
    if not sections:
        rep.warning("NO-SECTIONS", "no _sec_* files present yet")
        return rep.render(strict)

    check_foreign_identity(sections, manifest, cmp_data, rep)
    check_dois(sections, cmp_data, rep)
    check_shared_tests(sections, cmp_data, rep)
    check_direction_values(cmp_data, rep)
    check_accuracy_numbers(sections, cmp_data, rep)
    check_applies_to(sections, cmp_data, work_dir, rep)
    check_differences_coverage(sections, cmp_data, rep)
    check_rewiring_coverage(sections, cmp_data, work_dir, rep)
    check_table_formatting(sections, rep)
    check_css_classes(sections, rep)
    check_layout_overrides(sections, rep)
    panels = check_canvas_ids(sections, cmp_data, rep)
    layout_audit = load_layout_audit(work_dir)
    check_canvas_style(panels, rep, (layout_audit or {}).get("bounds"))
    check_edge_overlap(panels, rep)
    check_labels_and_band(work_dir, panels, rep, layout_audit)

    return rep.render(strict)


def list_networks():
    """Show what is actually available, so a request can be put to the user concretely."""
    names = existing_networks()
    if not names:
        print(f"No network directories in {NETWORKS_DIR}/.")
        return 0
    print(f"Networks available to compare ({len(names)}):\n")
    for name in names:
        path = os.path.join(NETWORKS_DIR, name)
        meta = network_metadata(path)
        missing = [rel for rel in REQUIRED_INPUTS
                   if not os.path.exists(os.path.join(path, rel))]
        state = "ready" if not missing else f"INCOMPLETE ({len(missing)} file(s) missing)"
        print(f"  {name}")
        print(f"      trait   : {meta.get('phenotype', '(unset)')}")
        print(f"      species : {meta.get('species', '(unset)')}")
        print(f"      status  : {state}")
    print("\nComparison runs on these as-is. An incomplete network is not something "
          "this\npipeline fixes — ask the user how they want to proceed.")
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("preflight", help="clear the scratch dir and pin the run")
    p.add_argument("net1")
    p.add_argument("net2")
    p.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    p.add_argument("--purge", action="store_true",
                   help="delete the previous run's scratch files instead of "
                        f"archiving them to {ARCHIVE_DIR}/")
    p.add_argument("--confirm-different-traits", action="store_true",
                   help="the user has confirmed the two networks track different "
                        "traits and wants the comparison anyway")
    p.add_argument("--confirm-same-species", action="store_true",
                   help="the user has confirmed both networks are the same species "
                        "and wants the comparison anyway")

    sub.add_parser("list", help="list the networks available to compare")

    v = sub.add_parser("verify", help="check provenance and canvas style")
    v.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    v.add_argument("--strict", action="store_true",
                   help="treat warnings as blocking")

    args = ap.parse_args()
    if args.cmd == "list":
        return list_networks()
    if args.cmd == "preflight":
        return preflight(args.net1, args.net2, args.work_dir, args.purge,
                         args.confirm_different_traits, args.confirm_same_species)
    return verify(args.work_dir, args.strict)


if __name__ == "__main__":
    sys.exit(main())
