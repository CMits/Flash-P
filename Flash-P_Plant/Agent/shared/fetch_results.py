"""
Step 1 *Results reading*, part 1 — the Results section and figure legends of every open-access
paper Step 1 cites, for the results readers.

    python Agent/shared/fetch_results.py <NET>
    python Agent/shared/fetch_results.py <NET> --max-papers 40     # cap the papers fetched

Reads the DOIs of ``data/curated_edges.json`` and ``data/perturbation_dataset.json``, asks
Europe PMC which are open access, tries official PMC OAI JATS with Europe PMC as fallback, and writes
``data/results_text/<doi_slug>.txt``: a ``DOI:``/``TITLE:``/``KIND:`` header, the Results section
(or, for a paper with no Results heading but body paragraphs, such as a Nature letter, its body
without Methods), then ``## Figure legends``. A paper whose sections include no Results heading
and no body paragraphs is a review and is skipped. ``data/results_text/_index.json`` records
every cited DOI and what happened to it. Files already written are not fetched again.

The paper's plain text, with its figure legends, also goes into the shared paper cache, so
Step 1.6 does not fetch it again and finds a ``qt`` taken from a legend.

Prints a summary and the files in batches of four, one batch per results reader.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Tuple

if __name__ == "__main__" and sys.flags.isolated:
    # `python3 -I` leaves this folder and the user's site-packages off sys.path; rerun without it.
    sys.exit(subprocess.call([sys.executable, *sys.argv]))

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import light_io                                        # noqa: E402
from provenance import litapi                          # noqa: E402
from provenance.litapi import _jats_to_text, _sec_to_lines, _xml_text, bare_doi, doi_slug  # noqa: E402
from provenance.store import Store, default_path       # noqa: E402

OUT_DIR = "results_text"
BATCH = 4
RESULTS = re.compile(r"^(\d+\.?\s*)?results(\s+and\s+discussion)?\.?$", re.I)
NOT_BODY = re.compile(r"^(\d+\.?\s*)?(online\s+)?(methods|materials|experimental procedures|"
                      r"discussion|conclusions?|data availability|acknowledg|author contributions?|"
                      r"supplementary|references)", re.I)


def _tag(el: ET.Element) -> str:
    return el.tag.split("}")[-1]


def _title(sec: ET.Element) -> str:
    t = sec.find("title")
    return _xml_text(t) if t is not None else ""


def _legends(root: ET.Element) -> List[str]:
    out = []
    for fig in root.iter():
        if _tag(fig) != "fig":
            continue
        label = fig.find("label")
        cap = fig.find("caption")
        parts = [_xml_text(label).rstrip(".") + "." if label is not None and _xml_text(label) else ""]
        if cap is not None:
            parts += [_xml_text(c) for c in cap if _tag(c) in ("title", "p")]
        text = " ".join(p for p in parts if p)
        if text:
            out.append(text)
    return out


def extract(xml_bytes: bytes) -> Tuple[str, str, List[str]]:
    """(kind, text, legends): kind is 'results', 'letter', 'review' or 'unreadable'."""
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return "unreadable", "", []
    for el in root.iter():
        el.tag = _tag(el)
    body = root.find(".//body")
    if body is None:
        return "unreadable", "", []
    legends = _legends(root)
    secs = [c for c in body if _tag(c) == "sec"]
    lines: List[str] = []
    for sec in secs:
        if RESULTS.match(_title(sec)) or sec.get("sec-type", "").lower() == "results":
            _sec_to_lines(sec, lines)
    if lines:
        return "results", "\n".join(lines), legends
    # Explicit review metadata is stronger than the absence of a Results heading.
    article = root if root.tag == "article" else root.find(".//article")
    article_type = article.get("article-type", "").lower() if article is not None else ""
    if article_type in ("review-article", "review") or (not article_type and not any(_tag(c) == "p" for c in body)):
        return "review", "", legends
    for child in body:
        if _tag(child) == "p":
            t = _xml_text(child)
            if t:
                lines.append(t)
        elif _tag(child) == "sec" and not NOT_BODY.match(_title(child)):
            _sec_to_lines(child, lines)
    return ("letter", "\n".join(lines), legends) if lines else ("unreadable", "", legends)


def cited_dois(net: str) -> List[str]:
    dois = set()
    for name, key in (("curated_edges.json", "edges"), ("perturbation_dataset.json", "perturbations")):
        path = os.path.join(net, "data", name)
        if os.path.isfile(path):
            for rec in light_io.load(path).get(key, []):
                d = bare_doi(light_io.get_doi(rec))
                if d:
                    dois.add(d)
    return sorted(dois)


def _fetch_one(rec: litapi.PaperRecord) -> Tuple[str, bytes, str]:
    doi, pmcid = rec["doi"], rec["pmcid"]
    # The official PMC archive was reliable in the previous saved-run recovery.
    # Validate both sources against the exact DOI and require an actual body.
    xml = litapi.pmc_oai_fulltext_xml(pmcid, doi)
    if xml:  # The native OAI helper has already validated the exact DOI and body.
        return doi, xml, "PMC OAI-PMH"
    xml = litapi.epmc_fulltext_xml(pmcid)
    return (doi, xml, "Europe PMC") if _valid_article(xml, doi) else (doi, b"", "")


def _valid_article(xml: bytes, doi: str) -> bool:
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return False
    for element in root.iter():
        element.tag = _tag(element)
    article = root if root.tag == "article" else root.find(".//article")
    if article is None or article.find("body") is None:
        return False
    return bare_doi(doi) in {
        bare_doi(element.text or "") for element in article.findall("./front/article-meta/article-id")
        if element.get("pub-id-type") == "doi"
    }


def _save_index(path: str, index: Dict[str, dict]) -> None:
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump([index[d] for d in sorted(index)], fh, indent=1)
    os.replace(path + ".tmp", path)


def _progress(entry: dict) -> None:
    if os.environ.get("FLASHP_DESKTOP_EVENT_LOG"):
        print("FLASHP_RETRIEVAL " + json.dumps(entry, ensure_ascii=False), flush=True)


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("net", help="the network folder, <NET>")
    ap.add_argument("--max-papers", type=int, default=0, help="fetch at most this many (0 = all)")
    ap.add_argument("--cache", default=None, help="path to the paper cache DB")
    args = ap.parse_args(argv)

    out_dir = os.path.join(args.net, "data", OUT_DIR)
    desktop_fulltext_dir = (os.path.join(args.net, "data", "desktop_fulltext")
                            if os.environ.get("FLASHP_DESKTOP_EVENT_LOG") else None)
    if not os.path.isdir(os.path.join(args.net, "data")):
        print(f"{args.net}/data does not exist: pass the network folder <NET>", file=sys.stderr)
        return 2
    os.makedirs(out_dir, exist_ok=True)
    index_path = os.path.join(out_dir, "_index.json")
    index: Dict[str, dict] = {}
    if os.path.isfile(index_path):
        index = {r["doi"]: r for r in json.load(open(index_path, encoding="utf-8"))}

    dois = cited_dois(args.net)
    todo = [d for d in dois if d not in index
            or index[d].get("kind") in ("no_full_text", "unreadable", "metadata_unavailable")
            or (index[d].get("file") and not os.path.isfile(os.path.join(out_dir, index[d]["file"])))]
    print(f"Looking up {len(todo)} cited articles in Europe PMC", flush=True)
    remaining = max(0, args.max_papers - sum(1 for r in index.values() if r.get("file"))) if args.max_papers else None

    # Process bounded metadata groups and save each group's articles before starting
    # the next lookup. This makes partial outcomes durable even during a slow API call.
    with ThreadPoolExecutor(max_workers=4) as pool, Store(args.cache or default_path()) as store:
        for offset in range(0, len(todo), 25):
            batch = todo[offset:offset + 25]
            print(f"FLASHP_LOOKUP {offset + 1}-{offset + len(batch)} of {len(todo)} cited DOIs", flush=True)
            recs = litapi.epmc_by_dois(batch)
            missing = [d for d in batch if d not in recs]
            if missing:
                print(f"FLASHP_LOOKUP Checking {len(missing)} unmatched DOIs individually", flush=True)
                lookups = {pool.submit(litapi.epmc_by_doi, d): d for d in missing}
                for lookup in as_completed(lookups):
                    record = lookup.result()
                    if record is not None:
                        recs[lookups[lookup]] = record
            oa = []
            for d in batch:
                rec = recs.get(d)
                if rec is None or not rec.get("pmcid"):
                    kind = "metadata_unavailable" if rec is None else ("no_full_text" if rec.get("oa_status") == "oa" else "not_open_access")
                    index[d] = {"doi": d, "kind": kind, "file": "", "title": rec.get("title", "") if rec else ""}
                    _save_index(index_path, index)
                    _progress(index[d])
                elif remaining is None or remaining > 0:
                    oa.append(rec)
                    if remaining is not None:
                        remaining -= 1
            print(f"FLASHP_LOOKUP Downloading {len(oa)} eligible articles from this group", flush=True)
            downloads = {pool.submit(_fetch_one, rec): rec for rec in oa}
            for download in as_completed(downloads):
                rec = downloads[download]
                doi, xml, source = download.result()
                kind, text, legends = extract(xml) if xml else ("no_full_text", "", [])
                entry = {"doi": doi, "kind": kind, "file": "", "chars": len(text), "legends": len(legends), "source": source, "title": rec.get("title", ""), "pmcid": rec["pmcid"]}
                if kind in ("results", "letter") and text:
                    title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", rec.get("title", ""))).strip()
                    body = f"DOI: {doi}\nTITLE: {title}\nKIND: {kind}\n\n## Results\n{text}\n"
                    if legends:
                        body += "\n## Figure legends\n" + "\n".join(legends) + "\n"
                    name = f"{doi_slug(doi)}.txt"
                    with open(os.path.join(out_dir, name + ".tmp"), "w", encoding="utf-8") as fh:
                        fh.write(body)
                    os.replace(os.path.join(out_dir, name + ".tmp"), os.path.join(out_dir, name))
                    entry["file"] = name
                if xml:
                    full = _jats_to_text(xml)
                    if full:
                        full += "\n## Figure legends\n" + "\n".join(legends) if legends else ""
                        store.put_fulltext(doi, full)
                        if desktop_fulltext_dir and kind in ("results", "letter", "review"):
                            # The desktop can render the same retrieved article without another network request.
                            # Publish atomically so the file watcher cannot see a partially written document.
                            try:
                                os.makedirs(desktop_fulltext_dir, exist_ok=True)
                                path = os.path.join(desktop_fulltext_dir, f"{doi_slug(doi)}.txt")
                                with open(path + ".tmp", "w", encoding="utf-8") as fh:
                                    fh.write(f"DOI: {doi}\n\n{full}\n")
                                os.replace(path + ".tmp", path)
                            except OSError as exc:
                                print(f"Desktop article snapshot unavailable for {doi}: {exc}", file=sys.stderr)
                index[doi] = entry
                _save_index(index_path, index)
                _progress(entry)

    rows = [index[d] for d in sorted(index)]
    _save_index(index_path, index)
    count = lambda k: sum(1 for r in rows if r["kind"] == k)   # noqa: E731
    files = [r["file"] for r in rows if r["file"]]
    print(f"cited papers {len(dois)}; not open access {count('not_open_access')}; "
          f"Results written {count('results')}, letters {count('letter')}; reviews skipped "
          f"{count('review')}; no full text {count('no_full_text') + count('unreadable')}; metadata unavailable {count('metadata_unavailable')}")
    for i in range(0, len(files), BATCH):
        print(f"batch {i // BATCH + 1}: " + " ".join(files[i:i + BATCH]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
