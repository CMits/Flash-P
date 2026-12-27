"""Task 8 — verify_evidence.py statuses, E4/E6, direction_ok, the opposite-class flag,
the raw-dataset checksum and --only-new. Offline: resolve_claim is replaced by a stub
and every run uses Config(offline=True), so no request is ever made."""
import json
from collections import Counter

import pytest

import light_io
import verify_evidence as ve
from provenance import (CO_MENTIONED, DATABASE, LEGACY_STATUS, SUBSTITUTED, UNGROUNDED, Config,
                        Store, normalise_status)
from provenance.litapi import PaperRecord
from provenance.resolve import Resolution
from provenance.sentence import Support

NET = "Bud_Outgrowth_In_Pea"
SUBSTITUTE = "10.9999/substituted"
RMS1_DOI = "10.1104/pp.109.135475"       # T001 RMS1 knockout
BRC1_DOI = "10.3389/fpls.2014.00741"     # T014 PsBRC1 overexpression


class StubResolver:
    """RMS1 and PsBRC1 claims co-mention, RMS5 claims are substituted, the rest are
    ungrounded. Records every claim it is asked about."""

    def __init__(self):
        self.calls = []

    def __call__(self, claim, doi, store, cfg=None, expected_title=""):
        self.calls.append(claim)
        if claim.entity_a in ("RMS1", "PsBRC1"):
            # direction_ok False for RMS1, True for PsBRC1 — both must be stored as-is
            return Resolution(doi=doi, status="verified",       # legacy name on purpose
                              support=Support("stub sentence", "abstract", 0.7,
                                              claim.entity_a != "RMS1"))
        if claim.entity_a == "RMS5":
            return Resolution(doi=SUBSTITUTE, status=SUBSTITUTED, previous_doi=doi,
                              support=Support("stub sentence", "abstract", 0.6, True))
        return Resolution(doi=doi, status=UNGROUNDED, reason="stub: not found")


@pytest.fixture
def stub(monkeypatch):
    s = StubResolver()
    monkeypatch.setattr(ve, "resolve_claim", s)
    return s


def _seed_cache(path):
    """Two cached abstracts: one whose only cue near PsBRC1 is loss-of-function (the
    T014 overexpression test must be flagged), one with a matching cue for RMS1."""
    with Store(str(path)) as st:
        for doi, abstract in (
            (BRC1_DOI, "Arabidopsis brc1 mutants and PsBRC1 knockout lines showed "
                       "increased branching."),
            (RMS1_DOI, "Pea rms1 mutants show increased branching."),
        ):
            rec = PaperRecord.empty(doi)
            rec.update({"title": "stub", "abstract": abstract, "year": 2010})
            st.put(rec)


def _rewrite_perts(net, edit):
    """Rewrite the raw dataset as long-key JSON after ``edit(list_of_records)``."""
    path = net / "data" / "perturbation_dataset.json"
    data = light_io.load(str(path))
    edit(data["perturbations"])
    path.write_text(json.dumps(data))
    return path


def _rows_by_id(ev, key="perturbations", idk="id"):
    return {r[idk]: r for r in ev[key]}


def test_normalise_status():
    assert normalise_status("verified") == CO_MENTIONED
    assert normalise_status("repaired") == SUBSTITUTED
    assert normalise_status("quarantine") == UNGROUNDED
    assert normalise_status("Quarantine") == UNGROUNDED
    assert normalise_status(CO_MENTIONED) == CO_MENTIONED
    assert normalise_status("") == ""
    assert set(LEGACY_STATUS.values()) == {CO_MENTIONED, SUBSTITUTED, UNGROUNDED}


def test_full_run_statuses_flags_species_and_checksum(net_copy, tmp_path, stub):
    net = net_copy(NET)
    cache = tmp_path / "papers.db"
    _seed_cache(cache)

    def drop_t001_species(perts):
        for p in perts:
            if p["test_id"] == "T001":
                p.pop("species", None)
    pert_path = _rewrite_perts(net, drop_t001_species)

    ev = ve.verify_network(str(net), Config(offline=True), apply=True, quiet=True,
                           cache=str(cache), workers=1)
    on_disk = json.loads((net / "data" / "evidence.json").read_text())
    assert on_disk["summary"] == ev["summary"]

    # statuses: only the new vocabulary is written, and only co-mentioned is grounded
    rows = ev["edges"] + ev["perturbations"]
    assert {r["verification"] for r in rows} <= {CO_MENTIONED, SUBSTITUTED, UNGROUNDED}
    n_co = sum(r["verification"] == CO_MENTIONED for r in rows)
    assert ev["summary"]["grounded"] == n_co
    assert ev["summary"]["claims"] == len(rows)
    assert set(ev["summary"]["edges"]) == {CO_MENTIONED, SUBSTITUTED, DATABASE, UNGROUNDED}

    tests = _rows_by_id(ev)
    # direction_ok stored per claim, None when ungrounded
    assert tests["T001"]["direction_ok"] is False
    assert tests["T014"]["direction_ok"] is True
    assert tests["T053"]["direction_ok"] is None
    # opposite-class flag: T014 is overexpression, the paper only knocks PsBRC1 out
    assert tests["T014"]["flags"] == ["opposite_class_cue"]
    assert tests["T001"]["flags"] == []
    assert tests["T013"]["flags"] == []
    assert ev["summary"]["opposite_class_cue"] == 1
    assert all(isinstance(r["flags"], list) for r in rows)

    # E6: a test without its own species stores none; the query still used the network's
    assert tests["T001"]["sp"] == ""
    assert tests["T001"]["species_source"] != "curated"
    t001_claim = next(c for c in stub.calls if c.entity_a == "RMS1" and "knockout" in c.label)
    assert t001_claim.species == "Pisum sativum"
    assert tests["T014"]["sp"] == "Arabidopsis thaliana"

    # --apply wrote the q flag but kept the cited DOI; the substitute lives in
    # evidence.json only; checksum is of the file after --apply
    raw = {p["test_id"]: p for p in light_io.load(str(pert_path))["perturbations"]}
    assert raw["T003"]["doi"] != SUBSTITUTE
    assert tests["T003"]["doi"] == SUBSTITUTE
    assert tests["T003"]["previous_doi"] == raw["T003"]["doi"]
    assert not raw["T003"].get("verification")        # substituted is not flagged q
    assert raw["T053"].get("verification") == "q"
    assert not raw["T001"].get("verification")
    assert ev["metadata"]["perturbation_dataset_sha256"] == light_io.sha256_file(str(pert_path))


def test_apply_flags_keys_edges_on_eid_and_never_replaces_a_doi(tmp_path):
    net = tmp_path / "Dup"
    (net / "data").mkdir(parents=True)
    cur = net / "data" / "curated_edges.json"
    cur.write_text(json.dumps({
        "metadata": {"phenotype": "X", "species": "Pisum sativum"},
        "nodes": {"A": "G", "B": "G"},
        "edges": [{"eid": "E1", "s": "A", "t": "B", "x": 1, "d": "10.1111/old1"},
                  {"eid": "E2", "s": "A", "t": "B", "x": 1, "d": "10.1111/old2"}]}))
    rows = [{"eid": "E1", "s": "A", "t": "B", "x": 1, "doi": "10.1111/new1",
             "verification": SUBSTITUTED},
            {"eid": "E2", "s": "A", "t": "B", "x": 1, "doi": "10.1111/old2",
             "verification": UNGROUNDED}]
    flagged = ve.apply_flags(str(net), rows, [])
    edges = {e["edge_id"]: e for e in light_io.load(str(cur))["edges"]}
    assert flagged == 1
    assert edges["E1"]["doi"] == "10.1111/old1"
    assert not edges["E1"].get("verification")
    assert edges["E2"]["doi"] == "10.1111/old2"
    assert edges["E2"]["verification"] == "q"


def test_only_new_on_legacy_evidence_reverifies_nothing(net_copy, tmp_path, stub):
    net = net_copy(NET)
    before = json.loads((net / "data" / "evidence.json").read_text())
    ev = ve.verify_network(str(net), Config(offline=True), quiet=True,
                           cache=str(tmp_path / "papers.db"), only_new=True)
    assert stub.calls == []
    for kind in ("edges", "perturbations"):
        # Counted from the rows: the fixture's own summary block is stale for tests.
        legacy = Counter(r["verification"] for r in before[kind])
        assert ev["summary"][kind] == {DATABASE: 0,
                                       **{LEGACY_STATUS[k]: v for k, v in legacy.items()}}
        assert len(ev[kind]) == len(before[kind])
    t = _rows_by_id(ev)
    old = _rows_by_id(before)
    assert t["T001"]["evidence"] == old["T001"]["evidence"]
    assert t["T001"]["verification"] == normalise_status(old["T001"]["verification"])
    assert all("direction_ok" in r and "flags" in r for r in ev["edges"] + ev["perturbations"])
    assert ev["metadata"]["perturbation_dataset_sha256"] == light_io.sha256_file(
        str(net / "data" / "perturbation_dataset.json"))


def test_only_new_cli_verifies_only_the_added_test(net_copy, tmp_path, stub):
    net = net_copy(NET)
    before = json.loads((net / "data" / "evidence.json").read_text())

    def add_test(perts):
        perts.append({"test_id": "T999", "gene": "RMS1", "perturbation_type": "knockout",
                      "expected_direction": "increased", "species": "Pisum sativum",
                      "doi": RMS1_DOI})
    _rewrite_perts(net, add_test)

    rc = ve.main([str(net), "--only-new", "--offline", "--quiet", "--workers", "1",
                  "--cache", str(tmp_path / "papers.db")])
    assert rc == 1                                   # ungrounded claims remain
    assert [c.entity_a for c in stub.calls] == ["RMS1"]
    ev = json.loads((net / "data" / "evidence.json").read_text())
    t = _rows_by_id(ev)
    assert len(ev["perturbations"]) == len(before["perturbations"]) + 1
    assert t["T999"]["verification"] == CO_MENTIONED
    assert t["T002"]["evidence"] == _rows_by_id(before)["T002"]["evidence"]


def test_only_new_reverifies_a_renumbered_id(net_copy, tmp_path, stub):
    net = net_copy(NET)

    def renumber(perts):
        for p in perts:
            if p["test_id"] == "T002":
                p["gene"] = "RMS4"                   # same id, different claim
    _rewrite_perts(net, renumber)
    ve.verify_network(str(net), Config(offline=True), quiet=True,
                      cache=str(tmp_path / "papers.db"), only_new=True)
    assert [c.entity_a for c in stub.calls] == ["RMS4"]


# --- Ruling R9: an edited claim that keeps its id must not keep its old verdict -------
def test_only_new_reverifies_a_doi_correction(net_copy, tmp_path, stub):
    """A curator's DOI correction on T002 (id unchanged) must be re-verified, not
    silently inherit the old row's verdict/direction_ok — the old DOI is neither the
    row's current DOI nor its previous_doi, so it cannot be "the same claim"."""
    net = net_copy(NET)

    def correct_doi(perts):
        for p in perts:
            if p["test_id"] == "T002":
                p["doi"] = SUBSTITUTE
    _rewrite_perts(net, correct_doi)
    ve.verify_network(str(net), Config(offline=True), quiet=True,
                      cache=str(tmp_path / "papers.db"), only_new=True)
    # Only the edited claim (T002, gene RMS1) was sent to the resolver — every other
    # claim's DOI still matches its stored row (doi or previous_doi) and was reused.
    assert [c.entity_a for c in stub.calls] == ["RMS1"]


def test_only_new_reverifies_a_flipped_direction(net_copy, tmp_path, stub):
    """Flipping T002's expected_direction (id and DOI unchanged) must also force
    re-verification: the old row's direction_ok was computed against the old claim."""
    net = net_copy(NET)

    def flip_direction(perts):
        for p in perts:
            if p["test_id"] == "T002":
                assert p["expected_direction"] == "increased"
                p["expected_direction"] = "decreased"
    _rewrite_perts(net, flip_direction)
    ve.verify_network(str(net), Config(offline=True), quiet=True,
                      cache=str(tmp_path / "papers.db"), only_new=True)
    assert [c.entity_a for c in stub.calls] == ["RMS1"]


# --- E10: atlas rows carry each row's own species and status ---------------------------
def test_atlas_rows_use_per_row_species_and_status(tmp_path):
    from provenance.atlas_out import export_atlas

    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    ev = {
        "metadata": {"phenotype": "Bud Outgrowth", "species": "Pisum sativum"},
        "summary": {"papers": 2},
        "papers": {"10.1111/a": {"title": "A", "year": 2001, "journal": "J",
                                 "abstract": "x", "oa_status": ""},
                   "10.1111/b": {"title": "B", "year": 2002, "journal": "J",
                                 "abstract": "y", "oa_status": ""}},
        "edges": [
            {"eid": "E1", "s": "RMS1", "t": "Strigolactone", "x": 1, "doi": "10.1111/a",
             "species": "Arabidopsis thaliana", "evidence": "s1", "confidence": 0.7,
             "source_locator": "abstract", "verification": "co-mentioned",
             "verification_reason": ""},
            {"eid": "E2", "s": "RMS5", "t": "Strigolactone", "x": 1, "doi": "10.1111/b",
             "species": "", "evidence": "s2", "confidence": 0.6,
             "source_locator": "full_text:Results", "verification": "repaired",
             "verification_reason": "replaced from europepmc"},
            {"eid": "E3", "s": "D27", "t": "Strigolactone", "x": 1, "doi": "10.1111/c",
             "verification": "ungrounded"},
        ],
        "perturbations": [
            {"id": "T1", "g": "RMS1", "pt": "knockout", "ed": "increased",
             "doi": "10.1111/b", "sp": "", "species": "Oryza sativa",
             "source_locator": "full_text:Results", "verification": "substituted",
             "verification_reason": "replaced"},
        ],
    }
    (net / "data" / "evidence.json").write_text(json.dumps(ev))
    out = export_atlas(str(net), out_dir=str(tmp_path / "atlas"))
    rows = [json.loads(line) for line in
            (tmp_path / "atlas" / "rows.jsonl").read_text().splitlines()]
    edge_rows = {r["source"]: r for r in rows if r["_table"] == "edge"}
    pert = next(r for r in rows if r["_table"] == "perturbation")

    assert set(edge_rows) == {"RMS1", "RMS5"}               # ungrounded E3 not exported
    assert out["excluded"] == {"edges": 1, "perturbations": 0}
    assert edge_rows["RMS1"]["species"] == "Arabidopsis thaliana"
    assert edge_rows["RMS1"]["verification_status"] == "verified"
    assert edge_rows["RMS5"]["species"] == ""               # not the network species
    assert edge_rows["RMS5"]["verification_status"] == "repaired"
    assert edge_rows["RMS5"]["verification_reason"] == "replaced from europepmc"
    assert edge_rows["RMS5"]["prov_source"] == "full_text"
    assert pert["species"] == "Oryza sativa"
    assert pert["verification_status"] == "repaired"
    assert pert["verified"] == 0
    assert pert["source_type"] == "oa"


def test_studio_embed_accepts_both_status_vocabularies(tmp_path):
    from pathlib import Path

    import network_to_studio as studio

    net = tmp_path / "Net"
    (net / "data").mkdir(parents=True)
    (net / "data" / "evidence.json").write_text(json.dumps({
        "summary": {"edges": {"co-mentioned": 2, "substituted": 1, "ungrounded": 3},
                    "perturbations": {"verified": 1, "quarantine": 1}},
        "papers": {},
        "edges": [{"s": "A", "t": "B", "x": 1, "verification": "co-mentioned"},
                  {"s": "A", "t": "C", "x": 1, "verification": "substituted"}],
        "perturbations": [{"id": "T1", "g": "A", "verification": "quarantine"},
                          {"id": "T2", "g": "A", "verification": "ungrounded"}]}))
    ev = studio._evidence_inputs(Path(net), {}, {}, with_fulltext=False)
    assert [r["verification"] for r in ev["edges"]] == ["verified", "repaired"]
    assert [r["verification"] for r in ev["perts"]] == ["quarantine", "quarantine"]
    assert ev["summary"]["edges"] == {"verified": 2, "repaired": 1, "quarantine": 3}
    assert ev["summary"]["perturbations"] == {"verified": 1, "quarantine": 1}


# --- Ruling R10: Studio evidence downloads must not leak the internal legacy key ------
def _js_function_body(html: str, name: str) -> str:
    """The source text of one top-level ``    function <name>(...) {`` in the template,
    up to its closing brace at the same (4-space) indent."""
    start = html.index(f"\n    function {name}(")
    end = html.index("\n    }\n", start)
    return html[start:end]


def test_studio_downloads_translate_status_through_the_reverse_map(shared_dir):
    """Rows embedded in the Studio carry the internal legacy status key
    (network_to_studio.py._studio_status translates on embed, so the template's own
    CSS/badges/filters can stay keyed on it). A file the Studio lets someone download is
    read outside the Studio and must say what evidence.json itself says — so both
    download functions must translate through the honest-name reverse map, not export
    the raw legacy key."""
    html = (shared_dir / "visual" / "studio_template.html").read_text(encoding="utf-8")

    # The reverse map itself: legacy key -> the honest evidence.json vocabulary.
    assert "verified: 'co-mentioned'" in html
    assert "repaired: 'substituted'" in html
    assert "quarantine: 'ungrounded'" in html

    json_fn = _js_function_body(html, "downloadEvidenceJson")
    csv_fn = _js_function_body(html, "downloadEvidenceCsv")
    assert "exportStatus" in json_fn
    assert "exportStatus" in csv_fn
    # Neither function may hand the raw, untranslated field straight to the output.
    assert "r.verification," not in csv_fn


# --- Final-review fix wave -------------------------------------------------------
# I2: --only-new must carry the recorded checksum forward, never recompute it from
# the (possibly just-edited) current file.
def test_only_new_carries_forward_checksum_and_flags_a_raw_dataset_edit(net_copy, tmp_path, stub):
    """A raw-dataset edit made outside Step 1.6 must not be silently absorbed by
    --only-new recomputing the checksum from the already-edited current file. The
    checksum in evidence.json must stay the one from the last full verify, so check 7
    (check_network_structure.check_raw_checksum) still catches the edit, and the run
    itself exits harder than the routine "some claims ungrounded" case."""
    import check_network_structure as cns

    net = net_copy(NET)
    cache = str(tmp_path / "papers.db")

    ve.verify_network(str(net), Config(offline=True), quiet=True, cache=cache, workers=1)
    ev0 = json.loads((net / "data" / "evidence.json").read_text())
    baseline_sha = ev0["metadata"]["perturbation_dataset_sha256"]
    assert baseline_sha
    assert cns.check_raw_checksum(net)["passed"]

    def flip_ed(perts):
        for p in perts:
            if p["test_id"] == "T002":
                assert p["expected_direction"] == "increased"
                p["expected_direction"] = "decreased"
    pert_path = _rewrite_perts(net, flip_ed)
    edited_sha = light_io.sha256_file(str(pert_path))
    assert edited_sha != baseline_sha

    rc = ve.main([str(net), "--only-new", "--offline", "--quiet", "--workers", "1",
                  "--cache", cache])
    assert rc == 2                                 # harder than "some claims ungrounded" (1)

    ev1 = json.loads((net / "data" / "evidence.json").read_text())
    assert ev1["metadata"]["perturbation_dataset_sha256"] == baseline_sha   # carried forward

    check7 = cns.check_raw_checksum(net)
    assert check7["checked"] and not check7["passed"]                      # edit now visible


def test_only_new_does_not_let_apply_rewrite_the_raw_dataset(net_copy, tmp_path, stub):
    """--apply under --only-new may still repair curated_edges.json, but must never
    touch perturbation_dataset.json — the raw dataset stays read-only (spec D4)."""
    net = net_copy(NET)
    cache = str(tmp_path / "papers.db")
    pert_path = net / "data" / "perturbation_dataset.json"
    before = pert_path.read_bytes()

    ve.verify_network(str(net), Config(offline=True), apply=True, quiet=True,
                      cache=cache, workers=1, only_new=True)
    assert pert_path.read_bytes() == before


# I3: evidence.json is written before --apply, so a write-back failure doesn't lose
# the whole run.
def test_apply_failure_leaves_evidence_json_written_with_rows(net_copy, tmp_path, stub, monkeypatch):
    """A failure inside apply_flags (a URL-form DOI dump_slim's schema rejects,
    simulated here by making dump_slim raise) must not lose evidence.json — it was
    written before --apply ran — and must exit harder than the routine case."""
    net = net_copy(NET)
    cache = str(tmp_path / "papers.db")

    def _boom(*a, **kw):
        raise ValueError("simulated dump_slim failure")
    monkeypatch.setattr(ve.light_io, "dump_slim", _boom)

    rc = ve.main([str(net), "--apply", "--offline", "--quiet", "--workers", "1",
                  "--cache", cache])
    assert rc == 2

    on_disk = json.loads((net / "data" / "evidence.json").read_text())
    assert on_disk["edges"]
    assert on_disk["perturbations"]
    assert on_disk["summary"]["claims"] == len(on_disk["edges"]) + len(on_disk["perturbations"])


# M7: second_pass / print_report report co-mentioned and substituted separately.
def test_second_pass_splits_recovered_by_status(monkeypatch):
    rows = [{"verification": UNGROUNDED, "tried": []},
            {"verification": UNGROUNDED, "tried": []}]
    records = [{}, {}]

    def fake_verify_records(recs, store, cfg, kind, quiet, workers):
        return [{"verification": CO_MENTIONED, "tried": []},
                {"verification": SUBSTITUTED, "tried": []}]

    monkeypatch.setattr(ve, "verify_records", fake_verify_records)
    new_rows, co, sub, attempted = ve.second_pass(
        records, rows, store=None, cfg=Config(offline=False), kind="edge",
        quiet=True, workers=1)

    assert (co, sub, attempted) == (1, 1, 2)
    assert new_rows[0]["verification"] == CO_MENTIONED
    assert new_rows[1]["verification"] == SUBSTITUTED


def test_print_report_second_pass_message_breaks_out_status(capsys):
    ve.print_report("Net", [], [], {}, 1.0, retry=(2, 3, 7))
    out = capsys.readouterr().out
    assert "second pass: 2 co-mentioned, 3 substituted of 7 previously ungrounded" in out
    assert "recovered" not in out


def test_substitution_survives_apply_and_a_full_rerun(net_copy, tmp_path, stub):
    """The cited DOI stays on the record, so every later run checks the paper Step 1
    cited — a substitution can no longer be promoted to co-mentioned by re-running."""
    net = net_copy(NET)
    cache = str(tmp_path / "papers.db")
    ve.verify_network(str(net), Config(offline=True), apply=True, quiet=True, cache=cache)
    raw = {p["test_id"]: p for p in
           light_io.load(str(net / "data" / "perturbation_dataset.json"))["perturbations"]}
    cited = raw["T003"]["doi"]
    assert cited != SUBSTITUTE
    stub.calls.clear()
    ev = ve.verify_network(str(net), Config(offline=True), apply=True, quiet=True, cache=cache)
    t003_calls = [c for c in stub.calls if c.entity_a == "RMS5"]
    assert t003_calls, "a full re-run re-checks T003"
    row = _rows_by_id(ev)["T003"]
    assert row["verification"] == SUBSTITUTED
    assert (row["doi"], row["previous_doi"]) == (SUBSTITUTE, cited)

    # --only-new treats the cited DOI (the row's previous_doi) as the same claim
    stub.calls.clear()
    ve.verify_network(str(net), Config(offline=True), quiet=True, cache=cache, only_new=True)
    assert stub.calls == []
