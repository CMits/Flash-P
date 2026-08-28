#!/usr/bin/env python3
"""
Assemble a cross-species comparison HTML from comparison_template.html
and the section files written by sub-agents to networks/_comparisons/_work/.

Usage:
    python Agent/comparison/build_comparison.py <NET1> <NET2>

Example:
    python Agent/comparison/build_comparison.py networks/Bud_Outgrowth_Mango networks/Bud_Outgrowth_Macadamia

Reads:
    Agent/comparison/comparison_template.html      (the skeleton — pipeline source)
    networks/_comparisons/_work/_sp1_data.json     (for phenotype/species slugs)
    networks/_comparisons/_work/_sec_header.html
    networks/_comparisons/_work/_sec_canvas.js
    networks/_comparisons/_work/_sec_dois.js
    networks/_comparisons/_work/_sec_accuracy.html
    networks/_comparisons/_work/_sec_differences.html
    networks/_comparisons/_work/_sec_provenance.html
    networks/_comparisons/_work/_sec_perturbations.html
    networks/_comparisons/_work/_sec_sp_colors_css.html
    networks/_comparisons/_work/_sec_sp1_net_header.html
    networks/_comparisons/_work/_sec_sp2_net_header.html
    networks/_comparisons/_work/_sec_footer.html

Writes:
    networks/_comparisons/{Trait}_comparison_{SP1_Slug}_{SP2_Slug}.html
    (appends _v2, _v3, etc. if file already exists)

Before writing, this script runs Agent/comparison/comparison_guard.py to confirm
that every section belongs to THIS run and that the canvases follow the house
style. Assembly is refused if a section file is left over from an earlier
comparison, or if any DOI, node, test or accuracy figure in a section cannot be
traced back to the two networks named on the command line. Use --force only
when you have inspected a false positive yourself; the override is recorded in
the output HTML.
"""

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comparison_guard  # noqa: E402


DEFAULT_WORK_DIR = os.path.join('networks', '_comparisons', '_work')
# The skeleton is pipeline SOURCE, so it lives with the code rather than under
# networks/, which holds generated output and is not tracked.
TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'comparison_template.html')
OUTPUT_DIR = os.path.join('networks', '_comparisons')

# Map each SLOT name → section file (relative to WORK_DIR)
HTML_SLOTS = {
    'SP_COLORS_CSS':    '_sec_sp_colors_css.html',
    'HEADER_CONTENT':   '_sec_header.html',
    'SP1_NET_HEADER':   '_sec_sp1_net_header.html',
    'SP2_NET_HEADER':   '_sec_sp2_net_header.html',
    # One preamble paragraph per section, saying what the section contains and
    # how it was derived. Generated from the merge — see render_section_intros.
    'INTRO_NETWORKS':      '_sec_intro_networks.html',
    'INTRO_ACCURACY':      '_sec_intro_accuracy.html',
    'INTRO_DIFFERENCES':   '_sec_intro_differences.html',
    'INTRO_PROVENANCE':    '_sec_intro_provenance.html',
    'INTRO_PERTURBATIONS': '_sec_intro_perturbations.html',
    'ACCURACY':         '_sec_accuracy.html',
    'DIFFERENCES':      '_sec_differences.html',
    'REWIRING':         '_sec_rewiring.html',
    # Rows only — the edge-sources <table>/<thead> are pinned in the template.
    'EDGE_SOURCE_ROWS': '_sec_edge_source_rows.html',
    'PROVENANCE':       '_sec_provenance.html',
    'PERTURBATIONS':    '_sec_perturbations.html',
    'FOOTER':           '_sec_footer.html',
}
JS_SLOTS = {
    'SP_COLORS':          '_sec_sp_colors.js',
    'CANVAS_DATA':        '_sec_canvas.js',
    'SHARED_TESTS_DATA':  '_sec_shared_tests.js',
    'DOI_DATA':           '_sec_dois.js',
}


def load_section(filename, work_dir):
    """Return file content, or None if the file doesn't exist."""
    path = os.path.join(work_dir, filename)
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return f.read()


def replace_html_slot(html, slot_name, content):
    """Replace <!-- SLOT:START:NAME --> ... <!-- SLOT:END:NAME --> with content."""
    start_tag = f'<!-- SLOT:START:{slot_name} -->'
    end_tag   = f'<!-- SLOT:END:{slot_name} -->'
    pattern = re.compile(
        re.escape(start_tag) + r'.*?' + re.escape(end_tag),
        re.DOTALL
    )
    replacement = f'{start_tag}\n{content}\n{end_tag}'
    # Substitute via a function so the section is inserted LITERALLY. Passing it
    # as a replacement string makes re interpret backslash sequences inside it:
    # a `\u` escape in a JSON dump of an accented author name raised
    # "bad escape \u" and aborted assembly, and a `\g` would have silently
    # rewritten the section.
    result, n = pattern.subn(lambda _m: replacement, html)
    if n == 0:
        print(f'  WARNING: SLOT {slot_name} not found in template', file=sys.stderr)
    return result


def replace_js_slot(html, slot_name, content):
    """Replace // SLOT:START:NAME ... // SLOT:END:NAME with content."""
    start_tag = f'// SLOT:START:{slot_name}'
    end_tag   = f'// SLOT:END:{slot_name}'
    pattern = re.compile(
        re.escape(start_tag) + r'.*?' + re.escape(end_tag),
        re.DOTALL
    )
    replacement = f'{start_tag}\n{content}\n{end_tag}'
    result, n = pattern.subn(lambda _m: replacement, html)   # literal — see above
    if n == 0:
        print(f'  WARNING: JS SLOT {slot_name} not found in template', file=sys.stderr)
    return result


def pending_html(slot_name):
    return f'<!-- SLOT:{slot_name} — PENDING -->'


def pending_js(slot_name):
    return f'// SLOT:{slot_name} — PENDING'


def check_guard(net1_path, net2_path, work_dir):
    """Run the provenance/style guard. Returns True if it found blocking issues."""
    manifest_path = os.path.join(work_dir, comparison_guard.MANIFEST)
    if os.path.exists(manifest_path):
        with open(manifest_path, encoding='utf-8') as f:
            manifest = json.load(f)
        for label, given, pinned in (('NET1', net1_path, manifest.get('net1')),
                                     ('NET2', net2_path, manifest.get('net2'))):
            if pinned and os.path.basename(given.rstrip('/')) != os.path.basename(
                    pinned.rstrip('/')):
                print(f'  BLOCKED  [RUN-MISMATCH] {label} is "{given}" but the scratch '
                      f'directory is pinned to "{pinned}". These sections belong to a '
                      f'different comparison.')
                return True
    return comparison_guard.verify(work_dir) != 0


def derive_output_name(net1_path, net2_path, work_dir):
    """
    Derive output filename from sp1_data.json or from directory names.
    Returns (trait_slug, sp1_slug, sp2_slug, output_path).
    """
    sp1_data_path = os.path.join(work_dir, '_sp1_data.json')
    sp2_data_path = os.path.join(work_dir, '_sp2_data.json')

    trait_slug = 'Trait'
    sp1_slug = os.path.basename(net1_path.rstrip('/'))
    sp2_slug = os.path.basename(net2_path.rstrip('/'))

    if os.path.exists(sp1_data_path):
        try:
            with open(sp1_data_path, encoding='utf-8') as f:
                d = json.load(f)
            trait_slug = d.get('phenotype', trait_slug)
            sp1_slug   = d.get('species_slug', sp1_slug)
        except Exception:
            pass

    if os.path.exists(sp2_data_path):
        try:
            with open(sp2_data_path, encoding='utf-8') as f:
                d = json.load(f)
            sp2_slug = d.get('species_slug', sp2_slug)
        except Exception:
            pass

    base = f'{trait_slug}_comparison_{sp1_slug}_{sp2_slug}'
    out_path = os.path.join(OUTPUT_DIR, f'{base}.html')

    # No-overwrite: append _v2, _v3, ...
    if os.path.exists(out_path):
        v = 2
        while os.path.exists(os.path.join(OUTPUT_DIR, f'{base}_v{v}.html')):
            v += 1
        out_path = os.path.join(OUTPUT_DIR, f'{base}_v{v}.html')

    return trait_slug, sp1_slug, sp2_slug, out_path


def main():
    parser = argparse.ArgumentParser(
        description='Assemble FLASH-P cross-species comparison HTML from section files.'
    )
    parser.add_argument('net1', help='Path to species 1 network directory')
    parser.add_argument('net2', help='Path to species 2 network directory')
    parser.add_argument(
        '--work-dir',
        default=DEFAULT_WORK_DIR,
        help=f'Scratch directory containing section files (default: {DEFAULT_WORK_DIR})',
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help='Assemble despite guard violations. The overridden checks are '
             'recorded in the output HTML.',
    )
    args = parser.parse_args()
    net1_path = args.net1
    net2_path = args.net2
    work_dir  = args.work_dir

    if not os.path.exists(TEMPLATE):
        print(f'ERROR: template not found: {TEMPLATE}', file=sys.stderr)
        sys.exit(1)

    # ── Guard: does everything in the scratch dir belong to this run? ──────
    print('Provenance and style guard:')
    guard_failed = check_guard(net1_path, net2_path, work_dir)
    if guard_failed and not args.force:
        print('\nERROR: refusing to assemble — the sections above cannot be traced '
              'to this run.\n'
              '       Fix the flagged sections (or delete them and re-run the agent '
              'that\n'
              '       produces them), then build again. Never resolve this by copying '
              'from\n'
              '       an existing comparison report. Override with --force only after '
              'you\n'
              '       have confirmed a false positive yourself.', file=sys.stderr)
        sys.exit(2)

    with open(TEMPLATE, encoding='utf-8') as f:
        html = f.read()

    print('\nSlot assembly:')

    # Replace HTML slots
    for slot_name, filename in HTML_SLOTS.items():
        content = load_section(filename, work_dir)
        if content is None:
            print(f'  PENDING: {slot_name} ({filename} not found)')
            content = pending_html(slot_name)
        else:
            print(f'  OK:      {slot_name}')
        html = replace_html_slot(html, slot_name, content)

    # Replace JS slots
    for slot_name, filename in JS_SLOTS.items():
        content = load_section(filename, work_dir)
        if content is None:
            print(f'  PENDING: {slot_name} ({filename} not found)')
            content = pending_js(slot_name)
        else:
            print(f'  OK:      {slot_name}')
        html = replace_js_slot(html, slot_name, content)

    if guard_failed:
        html = ('<!-- PROVENANCE GUARD OVERRIDDEN with --force. Sections in this '
                'report failed a provenance or style check; see the build log. '
                'Do not publish without resolving them. -->\n') + html

    # Determine output path
    trait_slug, sp1_slug, sp2_slug, out_path = derive_output_name(net1_path, net2_path, work_dir)
    print(f'\nWriting: {out_path}')

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)

    if guard_failed:
        print('WARNING: written with --force despite guard violations; the output '
              'is stamped accordingly.')
    print(f'Done. Open in browser: {out_path}')
    return out_path


if __name__ == '__main__':
    main()
