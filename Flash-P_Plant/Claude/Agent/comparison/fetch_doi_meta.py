#!/usr/bin/env python3
"""
Phase 3a — resolve every DOI this run cites to real citation metadata.

The Citation column of the perturbation-source tables and the DOI_META tooltips
both need a title, an author list and a year. Asking a model to recall them
gets partial coverage by design — the DOI agent is instructed to omit anything
it does not confidently remember, which is the correct rule for recall but
leaves most citations as a bare DOI string.

A DOI is a resolvable identifier, so the metadata does not have to be recalled
at all: it is dereferenced from the registration agency that issued it. This
script resolves each DOI against Crossref, falling back to DataCite, and writes
what it finds. Nothing is inferred — a DOI that neither agency knows is left
out, and the renderer falls back to the agent's recall for that one entry.

Results are cached in networks/_comparisons/_doi_cache.json, which sits outside
the scratch directory on purpose: a DOI's title is the same in every report, so
unlike section content it is safe — and useful — to carry between runs. The
cache means a re-run costs no network calls.

Usage:
    python Agent/comparison/fetch_doi_meta.py [--work-dir DIR] [--offline]
                                              [--mailto ADDRESS]

Crossref's polite pool wants a contact address. Set $FLASHP_MAILTO (or pass
--mailto) to use it; leave it unset and the requests go out anonymously on the
common pool, which resolves the same metadata a little more slowly.

Reads:
    networks/_comparisons/_work/_comparison_data.json   (doi_union)
    networks/_comparisons/_doi_cache.json               (if present)

Writes:
    networks/_comparisons/_work/_doi_meta.json          {doi: {au, ti, yr}}
    networks/_comparisons/_doi_cache.json               (updated)

Run it after merge_comparison.py and before render_sections.py --stage prose.
`--offline` skips the network entirely and emits whatever the cache holds,
which is what crash recovery and air-gapped re-runs need.
"""

import argparse
import html
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

COMPARISONS_DIR = os.path.join("networks", "_comparisons")
DEFAULT_WORK_DIR = os.path.join(COMPARISONS_DIR, "_work")
DEFAULT_CACHE = os.path.join(COMPARISONS_DIR, "_doi_cache.json")

# Crossref asks for a contact address so it can reach you about a misbehaving
# script; supplying one also routes the request through its faster ("polite")
# pool. It is optional — without one the request still resolves, just on the
# common pool — so it comes from whoever runs the pipeline rather than being
# baked into a shared script, and no address is sent unless they supply one.
MAILTO = os.environ.get("FLASHP_MAILTO", "").strip()
UA = "FLASH-P-comparison/1.0" + (f" (mailto:{MAILTO})" if MAILTO else "")
TIMEOUT = 20
WORKERS = 4
RETRIES = 3      # Crossref throttles bursts; a rejected request is not a missing DOI


# A python.org build on macOS ships no CA bundle, so urllib cannot verify TLS
# even though the machine's trust store is fine and curl works. Rather than add
# a certifi dependency to an otherwise stdlib-only pipeline, fall back to curl,
# which uses the OS trust store. Verification is never disabled: if neither can
# verify the certificate, the DOI is reported unresolved.
_USE_CURL = False


def _curl_json(url):
    if not shutil.which("curl"):
        raise RuntimeError("TLS verification failed and curl is unavailable")
    proc = subprocess.run(
        ["curl", "-sS", "--fail", "--max-time", str(TIMEOUT),
         "-H", f"User-Agent: {UA}", "-H", "Accept: application/json", url],
        capture_output=True, text=True)
    if proc.returncode == 22:                     # --fail: 4xx/5xx from server
        raise urllib.error.HTTPError(url, 404, "not found", None, None)
    if proc.returncode != 0:
        raise RuntimeError(f"curl exit {proc.returncode}: {proc.stderr.strip()[:120]}")
    return json.loads(proc.stdout)


def get_json(url):
    global _USE_CURL
    if _USE_CURL:
        return _curl_json(url)

    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/json",
    })
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        if not isinstance(getattr(exc, "reason", None), ssl.SSLError):
            raise
        _USE_CURL = True                          # decided once, not per DOI
        return _curl_json(url)


_TAG = re.compile(r"<[^>]*>")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([:;,.?!)\]])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[])\s+")


def clean_text(value):
    """Plain text from a registry field.

    Crossref returns JATS markup inside titles — `<i>Arabidopsis thaliana</i>`,
    `<sub>`, `<scp>` — and leaves a space either side of the tag it removed.
    The renderer escapes whatever it is handed, so a surviving tag would print
    as literal `<i>`. Strip the markup and repair the spacing here, once, so
    every consumer of the cache gets clean text.
    """
    text = html.unescape(_TAG.sub("", value or ""))
    text = " ".join(text.split())
    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    return _SPACE_AFTER_OPEN.sub(r"\1", text)


def format_authors(authors):
    """'Umehara, Hanada, Yoshida et al.' — family names, three then et al.

    Matches the house style already used in _prose_dois.json so resolved and
    recalled entries render identically.
    """
    names = []
    for a in authors or []:
        name = clean_text(a.get("family") or a.get("name") or "")
        if name:
            names.append(name)
    if not names:
        return ""
    if len(names) > 3:
        return ", ".join(names[:3]) + " et al."
    return ", ".join(names)


def first_year(*candidates):
    """The earliest sensible 4-digit year among the date fields offered."""
    for block in candidates:
        parts = (block or {}).get("date-parts") or []
        if parts and parts[0] and isinstance(parts[0][0], int):
            return parts[0][0]
    return 0


def from_crossref(doi):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="")
    if MAILTO:
        url += "?mailto=" + urllib.parse.quote(MAILTO)
    msg = get_json(url).get("message") or {}
    title = (msg.get("title") or [""])[0]
    if not title:
        return None
    return {
        "au": format_authors(msg.get("author")),
        "ti": clean_text(title),
        "yr": first_year(msg.get("issued"), msg.get("published-print"),
                         msg.get("published-online"), msg.get("created")),
    }


def from_datacite(doi):
    """Zenodo, Dryad and some preprint servers register with DataCite, not Crossref."""
    url = "https://api.datacite.org/dois/" + urllib.parse.quote(doi, safe="")
    attrs = (get_json(url).get("data") or {}).get("attributes") or {}
    titles = attrs.get("titles") or []
    title = (titles[0].get("title") if titles else "") or ""
    if not title:
        return None
    return {
        "au": format_authors(attrs.get("creators")),
        "ti": clean_text(title),
        "yr": attrs.get("publicationYear") or 0,
    }


def resolve(doi):
    """(doi, meta|None, note). None means no agency could identify it.

    A 404 is an answer — that agency does not have this DOI — so it moves on
    immediately. Anything else (throttling, a timeout, a truncated body) is a
    failure to ask, not a failure to find, and is retried with backoff. Getting
    that distinction wrong silently drops citations that do exist.
    """
    note = "not registered with Crossref or DataCite"
    for source, fn in (("crossref", from_crossref), ("datacite", from_datacite)):
        for attempt in range(RETRIES):
            try:
                meta = fn(doi)
                if meta:
                    return doi, meta, source
                break                                 # answered, but no title
            except urllib.error.HTTPError as exc:
                if exc.code in (404, 400):
                    break
                note = f"{source} HTTP {exc.code}"
            except Exception as exc:                  # network, JSON, timeout
                note = f"{source} {type(exc).__name__}"
            if attempt < RETRIES - 1:
                time.sleep(1.5 * (attempt + 1))
    return doi, None, note


def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return default


def main():
    ap = argparse.ArgumentParser(
        description="Resolve this run's DOIs to citation metadata.")
    ap.add_argument("--work-dir", default=DEFAULT_WORK_DIR)
    ap.add_argument("--cache", default=DEFAULT_CACHE)
    ap.add_argument("--offline", action="store_true",
                    help="use only the cache; make no network requests")
    ap.add_argument("--mailto", default=None,
                    help="contact address for Crossref's polite pool "
                         "(default: $FLASHP_MAILTO; omitted entirely if unset)")
    args = ap.parse_args()

    if args.mailto is not None:
        global MAILTO, UA
        MAILTO = args.mailto.strip()
        UA = "FLASH-P-comparison/1.0" + (f" (mailto:{MAILTO})" if MAILTO else "")

    data_path = os.path.join(args.work_dir, "_comparison_data.json")
    if not os.path.exists(data_path):
        print(f"ERROR: {data_path} not found — run merge_comparison.py first.",
              file=sys.stderr)
        return 1
    with open(data_path, encoding="utf-8") as f:
        dois = sorted(set(json.load(f).get("doi_union", [])))

    if not dois:
        print("No DOIs in doi_union — nothing to resolve.")
        return 0

    cache = load_json(args.cache, {})
    missing = [d for d in dois if d not in cache]

    failures = []
    if missing and not args.offline:
        print(f"Resolving {len(missing)} DOI(s) not in cache "
              f"({len(dois) - len(missing)} already cached)…")
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            for doi, meta, note in pool.map(resolve, missing):
                if meta:
                    cache[doi] = meta
                else:
                    failures.append((doi, note))
        os.makedirs(os.path.dirname(args.cache) or ".", exist_ok=True)
        with open(args.cache, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(cache.items())), f, indent=2,
                      ensure_ascii=False)
    elif missing:
        print(f"--offline: {len(missing)} DOI(s) absent from the cache will "
              "fall back to the DOI agent's recall.")

    out = {d: cache[d] for d in dois if d in cache}
    out_path = os.path.join(args.work_dir, "_doi_meta.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(dict(sorted(out.items())), f, indent=2, ensure_ascii=False)

    resolved = len(out)
    print(f"Written: {out_path}")
    print(f"  resolved {resolved} of {len(dois)} DOI(s) "
          f"({resolved * 100 // len(dois)}%)")
    no_author = [d for d, m in out.items() if not m.get("au")]
    if no_author:
        print(f"  {len(no_author)} resolved without an author list, e.g. "
              + ", ".join(no_author[:3]))
    for doi, note in failures[:10]:
        print(f"  UNRESOLVED {doi} — {note}")
    if len(failures) > 10:
        print(f"  … and {len(failures) - 10} more unresolved")
    return 0


if __name__ == "__main__":
    sys.exit(main())
