#!/usr/bin/env python3
"""
Assemble a cross-species comparison HTML from comparison_template.html
and the section files written by sub-agents to networks/_comparison_work/.

Usage:
    python Agent/shared/build_comparison.py <NET1> <NET2>

Example:
    python Agent/shared/build_comparison.py networks/Bud_Outgrowth_Mango networks/Bud_Outgrowth_Macadamia

Reads:
    networks/comparison_template.html
    networks/_comparison_work/_sp1_data.json     (for phenotype/species slugs)
    networks/_comparison_work/_sec_header.html
    networks/_comparison_work/_sec_canvas.js
    networks/_comparison_work/_sec_dois.js
    networks/_comparison_work/_sec_accuracy.html
    networks/_comparison_work/_sec_differences.html
    networks/_comparison_work/_sec_provenance.html
    networks/_comparison_work/_sec_perturbations.html
    networks/_comparison_work/_sec_sp_colors_css.html
    networks/_comparison_work/_sec_sp1_net_header.html
    networks/_comparison_work/_sec_sp2_net_header.html
    networks/_comparison_work/_sec_footer.html

Writes:
    networks/{Trait}_comparison_{SP1_Slug}_{SP2_Slug}.html
    (appends _v2, _v3, etc. if file already exists)
"""

import argparse
import json
import os
import re
import sys


DEFAULT_WORK_DIR = os.path.join('networks', '_comparison_work')
TEMPLATE = os.path.join('networks', 'comparison_template.html')

# Map each SLOT name → section file (relative to WORK_DIR)
HTML_SLOTS = {
    'SP_COLORS_CSS':    '_sec_sp_colors_css.html',
    'HEADER_CONTENT':   '_sec_header.html',
    'SP1_NET_HEADER':   '_sec_sp1_net_header.html',
    'SP2_NET_HEADER':   '_sec_sp2_net_header.html',
    'ACCURACY':         '_sec_accuracy.html',
    'DIFFERENCES':      '_sec_differences.html',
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
    result, n = pattern.subn(replacement, html)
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
    result, n = pattern.subn(replacement, html)
    if n == 0:
        print(f'  WARNING: JS SLOT {slot_name} not found in template', file=sys.stderr)
    return result


def pending_html(slot_name):
    return f'<!-- SLOT:{slot_name} — PENDING -->'


def pending_js(slot_name):
    return f'// SLOT:{slot_name} — PENDING'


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
    out_path = os.path.join('networks', f'{base}.html')

    # No-overwrite: append _v2, _v3, ...
    if os.path.exists(out_path):
        v = 2
        while os.path.exists(os.path.join('networks', f'{base}_v{v}.html')):
            v += 1
        out_path = os.path.join('networks', f'{base}_v{v}.html')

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
    args = parser.parse_args()
    net1_path = args.net1
    net2_path = args.net2
    work_dir  = args.work_dir

    if not os.path.exists(TEMPLATE):
        print(f'ERROR: template not found: {TEMPLATE}', file=sys.stderr)
        sys.exit(1)

    with open(TEMPLATE, encoding='utf-8') as f:
        html = f.read()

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

    # Determine output path
    trait_slug, sp1_slug, sp2_slug, out_path = derive_output_name(net1_path, net2_path, work_dir)
    print(f'\nWriting: {out_path}')

    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)

    print(f'Done. Open in browser: {out_path}')
    return out_path


if __name__ == '__main__':
    main()
