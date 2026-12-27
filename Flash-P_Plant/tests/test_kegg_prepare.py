"""kegg_prepare.py — candidate batches for the Haiku KEGG resolver, and the picks cache.

The network is test_kegg_ground's glucosinolate fixture (``_gsl_net``) plus, per test, a gene ->
hormone edge, a regulator with no KEGG hit and a non-compound trait. KEGG is served from
test_kegg_ground's ``GSL_KEGG`` dict; every ``find`` query outside it answers empty (no hit), and
the ``list/ko`` and ``conv/ath/ncbi-geneid`` lines are SYNTHETIC (the fixture's own is empty). No test touches the network.
"""
import json

import pytest

import kegg_ground as kg
import light_io
import kegg_prepare as kp
from kegg import GenomeChoice, KeggClient
from kegg.picks import append_picks, load_picks, pick_key
from test_kegg_ground import GSL_EDGES, GSL_KEGG, TRAIT, _gsl_net

PREP_KEGG = {**GSL_KEGG,
             "list/ko": "K11820\tUGT74B1; N-hydroxythioamide S-beta-glucosyltransferase",
             "conv/ath/ncbi-geneid": "ncbi-geneid:839235\tath:AT1G24100"}
EXTRA = [("G009", "CYP79F1", "Jasmonate", 1, True),      # gene -> hormone: only the gene
         ("G010", "NOHIT1", "Thiohydroximates", 1, True)]  # a gene KEGG has no hit for


def _client(tmp_path, served=None):
    cache = tmp_path / "kegg_cache"
    cache.mkdir(exist_ok=True)
    (cache / "ncbi_gene_info_3702.tsv").write_text("")   # route ncbi finds nothing
    served = PREP_KEGG if served is None else served

    def fetch(path):
        if path in served:
            return served[path]
        if path.startswith("find/"):
            return ""
        raise OSError(f"not in the test KEGG: {path}")

    return KeggClient(cache_dir=str(cache), fetch=fetch, min_interval=0)


def _unavailable(tmp_path):
    def fetch(path):
        raise OSError("connection refused")
    return KeggClient(cache_dir=str(tmp_path / "empty_cache"), fetch=fetch, min_interval=0)


def _net(tmp_path, **kwargs):
    net = _gsl_net(tmp_path, edges=list(GSL_EDGES) + EXTRA, **kwargs)
    curated = net / "data" / "curated_edges.json"
    data = light_io.load(str(curated))
    data["nodes"]["NOHIT1"] = "G"
    light_io.dump_slim(str(curated), data, "curated_edges")
    return net


def _batch_items(out_dir):
    items = []
    for path in sorted(out_dir.glob("batch_*.json")):
        items += json.loads(path.read_text())["items"]
    return items


def _prepare(tmp_path, net, client=None, out_dir=None):
    return kp.main([str(net)] + (["--out-dir", str(out_dir)] if out_dir else []),
                   client=client or _client(tmp_path))


def test_one_batch_with_the_in_scope_nodes(tmp_path, capsys):
    net = _net(tmp_path)
    assert _prepare(tmp_path, net) == 0
    out_dir = net / "data" / "kegg_batches"
    assert sorted(p.name for p in out_dir.glob("batch_*.json")) == ["batch_01.json"]
    batch = json.loads((out_dir / "batch_01.json").read_text())
    assert batch["genome"] == "ath" and batch["species"] == "Arabidopsis thaliana"
    items = {it["node"]: it for it in batch["items"]}
    # Jasmonate is a hormone (source out of scope, target by the hormone table);
    # MYB28 -> trait is in scope as a gene source; NOHIT1 has no candidate.
    assert set(items) == {"UGT74B1", "SOT17", "CYP79F1", "CYP79B2", "MYB28", "Desulfoglucosinolates",
                          "Thiohydroximates", "Aliphatic_Aldoximes", TRAIT}
    assert items[TRAIT]["node_type"] == "trait"
    assert items[TRAIT]["full_name"] == "Aliphatic Glucosinolate Content"
    assert items["UGT74B1"]["node_type"] == "gene"
    assert items["Thiohydroximates"]["node_type"] == "metabolite"
    assert "cpd:C17260" in [c["id"] for c in items[TRAIT]["candidates"]]
    assert all(set(c) == {"id", "kind", "label", "description", "sources"}
               for it in batch["items"] for c in it["candidates"])
    ids = [it["id"] for it in batch["items"]]
    assert len(set(ids)) == len(ids) and all(i.startswith("N") for i in ids)
    prepared = json.loads((out_dir / "prepared.json").read_text())
    assert prepared["genome"] == {"code": "ath", "level": "own", "relative": ""}
    progress = json.loads((net / "data" / "kegg_progress.json").read_text())
    assert progress == {"phase": "ready", "processed": 10, "total": 10, "current": ""}
    assert prepared["nodes"]["NOHIT1"]["candidates"] == []
    assert prepared["nodes"]["UGT74B1"]["key"] == pick_key("ath", "UGT74B1", "", "gene")
    assert prepared["nodes"]["UGT74B1"]["id"] == items["UGT74B1"]["id"]
    assert "Jasmonate" not in prepared["nodes"]
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == f"batches: {out_dir / 'batch_01.json'}"


def test_trait_node_only_when_its_gate_passes(tmp_path):
    net = _net(tmp_path, phenotype="Glucosinolate Profile", trait="Glucosinolate_Profile")
    assert _prepare(tmp_path, net) == 0
    nodes = {it["node"] for it in _batch_items(net / "data" / "kegg_batches")}
    assert "Glucosinolate_Profile" not in nodes and "SOT17" not in nodes   # SOT17 only -> trait
    assert "UGT74B1" in nodes


def test_scope_is_the_one_kegg_ground_uses(tmp_path):
    rows = [{"s": "A", "t": "B", "verification": "ungrounded"},
            {"s": "A", "t": "H1", "verification": "ungrounded"},
            {"s": "H1", "t": "B", "verification": "ungrounded"},
            {"s": "C", "t": "Seed_Oil_Content", "verification": "ungrounded"},
            {"s": "D", "t": "B", "verification": "co-mentioned"}]
    types = {"A": "G", "B": "M", "H1": "H", "C": "M", "D": "G", "Seed_Oil_Content": "P"}
    scope = kg.in_scope(rows, types, ("Seed_Oil_Content", ("Seed_Oil_Content",)))
    assert [i for i, _ in scope.rows] == [0, 1, 3]
    assert scope.nodes == {"A": "gene", "B": "metabolite", "C": "metabolite",
                           "Seed_Oil_Content": "trait"}
    assert scope.trait_full_name == "Seed Oil Content"
    no_gate = kg.in_scope(rows, types, ("Seed_Oil_Content", ("Seed_Oil_Content", "Seed Oil")))
    assert no_gate.trait_full_name == "Seed Oil Content"
    plain = kg.in_scope(rows, types, ("Oil_Profile", ("Oil_Profile",)))
    assert [i for i, _ in plain.rows] == [0, 1] and "C" not in plain.nodes


def test_changed_curated_edge_needs_no_pick(tmp_path):
    rows = [{"eid": "E1", "s": "A", "t": "B", "x": 1, "verification": "ungrounded"}]
    types = {"A": "G", "B": "M"}
    scope = kg.in_scope(rows, types, None, curated={"E1": ("A", "Z", 1)})
    assert [i for i, _ in scope.rows] == [0] and scope.nodes == {}


def test_cached_pick_leaves_the_node_out(tmp_path):
    net = _net(tmp_path)
    client = _client(tmp_path)
    key = pick_key("ath", "UGT74B1", "", "gene")
    assert _prepare(tmp_path, net, client) == 0
    cands = json.loads((net / "data" / "kegg_batches" / "prepared.json").read_text())[
        "nodes"]["UGT74B1"]["candidates"]
    append_picks(client.cache_dir, [{"key": key, "genome": "ath", "node": "UGT74B1",
                                     "full_name": "", "node_type": "gene", "candidates": cands,
                                     "pick": "ath:AT1G24100", "reason": "r",
                                     "confidence": "clear"}])
    assert _prepare(tmp_path, net, client) == 0
    nodes = {it["node"] for it in _batch_items(net / "data" / "kegg_batches")}
    assert "UGT74B1" not in nodes and "SOT17" in nodes
    prepared = json.loads((net / "data" / "kegg_batches" / "prepared.json").read_text())
    assert prepared["nodes"]["UGT74B1"]["cached"] is True
    assert prepared["nodes"]["UGT74B1"]["id"] is None


def test_cached_pick_from_another_candidate_list_asked_again(tmp_path):
    net = _net(tmp_path)
    client = _client(tmp_path)
    key = pick_key("ath", "UGT74B1", "", "gene")
    append_picks(client.cache_dir, [{"key": key, "genome": "ath", "node": "UGT74B1",
                                     "full_name": "", "node_type": "gene",
                                     "candidates": [{"id": "ath:AT9G99999"}], "pick": "none",
                                     "reason": "r", "confidence": "none"}])
    assert _prepare(tmp_path, net, client) == 0
    prepared = json.loads((net / "data" / "kegg_batches" / "prepared.json").read_text())
    assert prepared["nodes"]["UGT74B1"]["cached"] is False
    assert "UGT74B1" in {it["node"] for it in _batch_items(net / "data" / "kegg_batches")}


def test_zero_candidates_not_in_a_batch(tmp_path):
    net = _net(tmp_path)
    assert _prepare(tmp_path, net) == 0
    assert "NOHIT1" not in {it["node"] for it in _batch_items(net / "data" / "kegg_batches")}


def test_out_dir_respected_and_old_batches_cleared(tmp_path):
    net = _net(tmp_path)
    out_dir = tmp_path / "elsewhere"
    out_dir.mkdir()
    for stale in ("batch_07.json", "batch_07.out.json", "retry_01.json", "retry_01.out.json"):
        (out_dir / stale).write_text("[]")
    (out_dir / "notes.txt").write_text("keep")
    assert _prepare(tmp_path, net, out_dir=out_dir) == 0
    assert sorted(p.name for p in out_dir.iterdir()) == ["batch_01.json", "notes.txt",
                                                         "prepared.json"]
    assert not (net / "data" / "kegg_batches").exists()


def test_batches_hold_at_most_25_nodes(tmp_path, monkeypatch):
    assert kp.BATCH_SIZE == 25
    net = _net(tmp_path)
    monkeypatch.setattr(kp, "BATCH_SIZE", 4)
    assert _prepare(tmp_path, net) == 0
    sizes = [len(json.loads(p.read_text())["items"])
             for p in sorted((net / "data" / "kegg_batches").glob("batch_*.json"))]
    assert sizes == [4, 4, 1]


def test_all_picks_cached_no_batches(tmp_path, capsys):
    net = _net(tmp_path)
    client = _client(tmp_path)
    assert _prepare(tmp_path, net, client) == 0
    prepared = json.loads((net / "data" / "kegg_batches" / "prepared.json").read_text())
    append_picks(client.cache_dir, [
        {"key": v["key"], "genome": "ath", "node": n, "full_name": v["full_name"],
         "node_type": v["node_type"], "candidates": v["candidates"], "pick": "none",
         "reason": "r", "confidence": "none"} for n, v in prepared["nodes"].items()])
    capsys.readouterr()
    assert _prepare(tmp_path, net, client) == 0
    assert not list((net / "data" / "kegg_batches").glob("batch_*.json"))
    assert capsys.readouterr().out.splitlines()[-1] == "batches: none"


def test_kegg_unavailable_writes_nothing(tmp_path, capsys):
    net = _net(tmp_path)
    out_dir = net / "data" / "kegg_batches"
    out_dir.mkdir()
    (out_dir / "batch_01.json").write_text("old")
    assert _prepare(tmp_path, net, _unavailable(tmp_path)) == 0
    out = capsys.readouterr().out
    assert "KEGG unavailable: " in out
    assert sorted(p.name for p in out_dir.iterdir()) == ["batch_01.json"]
    assert (out_dir / "batch_01.json").read_text() == "old"


def test_ncbi_unavailable_writes_nothing(tmp_path, capsys, monkeypatch):
    net = _net(tmp_path)

    def down(species, client, lineage=None):
        from kegg import KeggUnavailable
        raise KeggUnavailable("NCBI taxonomy request failed")
    monkeypatch.setattr(kp, "choose_genome", down)
    assert _prepare(tmp_path, net) == 0
    assert "KEGG unavailable: NCBI taxonomy request failed" in capsys.readouterr().out
    assert not (net / "data" / "kegg_batches").exists()


def test_no_genome_own_or_relative_writes_no_batches(tmp_path, capsys, monkeypatch):
    net = _net(tmp_path)
    monkeypatch.setattr(kp, "choose_genome", lambda *a, **k: GenomeChoice(None, "none", ""))
    assert _prepare(tmp_path, net) == 0
    out = capsys.readouterr().out.splitlines()
    assert any("no KEGG genome (own or relative)" in line for line in out)
    assert out[-1] == "batches: none"
    assert not list((net / "data" / "kegg_batches").glob("batch_*.json"))


def test_borrowed_genome_recorded(tmp_path, monkeypatch):
    net = _net(tmp_path)
    monkeypatch.setattr(kp, "choose_genome",
                        lambda *a, **k: GenomeChoice("ath", "genus", "Arabidopsis thaliana"))
    assert _prepare(tmp_path, net) == 0
    out_dir = net / "data" / "kegg_batches"
    prepared = json.loads((out_dir / "prepared.json").read_text())
    assert prepared["genome"] == {"code": "ath", "level": "genus",
                                  "relative": "Arabidopsis thaliana"}
    batch = json.loads((out_dir / "batch_01.json").read_text())
    assert batch["genome_species"] == "Arabidopsis thaliana"


def test_cli_prints_exit_code_last(tmp_path, capsys, monkeypatch):
    net = _net(tmp_path)
    monkeypatch.setattr(kp, "KeggClient", lambda: _client(tmp_path))
    with pytest.raises(SystemExit) as exc:
        kp.cli([str(net)])
    assert exc.value.code == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-2].startswith("batches: ") and out[-1] == "exit code: 0"


def test_unreadable_network_exits_2(tmp_path):
    (tmp_path / "Bad" / "data").mkdir(parents=True)
    assert kp.main([str(tmp_path / "Bad")], client=_client(tmp_path)) == 2


# ------------------------------------------------------------------ picks cache

def test_pick_key_stable_and_distinct():
    k = pick_key("ath", "PAL", "phenylalanine ammonia-lyase", "gene")
    assert k == pick_key("ath", "PAL", "phenylalanine ammonia-lyase", "gene")
    assert len(k) == 40 and int(k, 16) >= 0
    assert k != pick_key("osa", "PAL", "phenylalanine ammonia-lyase", "gene")
    assert k != pick_key("ath", "PAL", "phenylalanine ammonia-lyase", "metabolite")
    # the separator keeps field boundaries: ("ab", "c") is not ("a", "bc")
    assert pick_key("ath", "ab", "c", "gene") != pick_key("ath", "a", "bc", "gene")


def test_resolver_version_from_the_agent_body(tmp_path):
    import hashlib
    from pathlib import Path
    import kegg.picks as picks
    protocol = Path(__file__).resolve().parent.parent / "Agent" / "KEGG_RESOLVER_AGENT.md"
    body = protocol.read_text(encoding="utf-8")
    assert picks.RESOLVER_VERSION == hashlib.sha1(body.encode("utf-8")).hexdigest()[:8]
    # the frontmatter is not part of the version; a missing file is "unversioned"
    other = tmp_path / "agent.md"
    other.write_text("---\nname: x\nmodel: sonnet\n---\n" + body, encoding="utf-8")
    assert picks.agent_version(other) == picks.RESOLVER_VERSION
    assert picks.agent_version(tmp_path / "missing.md") == "unversioned"


def test_pick_key_includes_the_resolver_version(monkeypatch):
    import kegg.picks as picks
    k = pick_key("ath", "PAL", "", "gene")
    monkeypatch.setattr(picks, "RESOLVER_VERSION", "deadbeef")
    assert pick_key("ath", "PAL", "", "gene") != k


def test_changed_resolver_version_asks_every_node_again(tmp_path, monkeypatch):
    import kegg.picks as picks
    net = _net(tmp_path)
    client = _client(tmp_path)
    assert _prepare(tmp_path, net, client) == 0
    prepared = json.loads((net / "data" / "kegg_batches" / "prepared.json").read_text())
    append_picks(client.cache_dir, [
        {"key": v["key"], "genome": "ath", "node": n, "full_name": v["full_name"],
         "node_type": v["node_type"], "candidates": v["candidates"], "pick": "none",
         "reason": "r", "confidence": "none", "resolver_version": picks.RESOLVER_VERSION}
        for n, v in prepared["nodes"].items()])
    assert _prepare(tmp_path, net, client) == 0
    assert not _batch_items(net / "data" / "kegg_batches")       # every pick cached
    monkeypatch.setattr(picks, "RESOLVER_VERSION", "deadbeef")   # the agent's prompt changed
    assert _prepare(tmp_path, net, client) == 0
    asked = {it["node"] for it in _batch_items(net / "data" / "kegg_batches")}
    assert asked == {n for n, v in prepared["nodes"].items() if v["candidates"]}


def test_append_and_load_picks(tmp_path):
    cache = tmp_path / "c"
    assert load_picks(str(cache)) == {}
    rec = {"key": "k1", "genome": "ath", "node": "PAL", "full_name": "", "node_type": "gene",
           "candidates": [], "pick": "ko:K10775", "reason": "r", "confidence": "clear"}
    append_picks(str(cache), [rec, {**rec, "key": "k2", "pick": "none"}])
    append_picks(str(cache), [{**rec, "pick": "ath:AT2G37040"}])   # a later record wins
    with open(cache / "resolver_picks.jsonl", "a", encoding="utf-8") as f:
        f.write('{"key": "k3", "pick"')                          # a torn last line is skipped
    picks = load_picks(str(cache))
    assert set(picks) == {"k1", "k2"}
    assert picks["k1"]["pick"] == "ath:AT2G37040" and picks["k2"]["pick"] == "none"
    lines = (cache / "resolver_picks.jsonl").read_text().splitlines()
    assert len(lines) == 4


def test_append_after_a_torn_line_keeps_the_new_record(tmp_path):
    cache = tmp_path / "c"
    cache.mkdir()
    (cache / "resolver_picks.jsonl").write_text('{"key": "k0", "pick": "none"}\n{"key": "k9", "pi')
    rec = {"key": "k1", "genome": "ath", "node": "PAL", "full_name": "", "node_type": "gene",
           "candidates": [], "pick": "ko:K10775", "reason": "r", "confidence": "clear",
           "broader": False}
    append_picks(str(cache), [rec])
    assert set(load_picks(str(cache))) == {"k0", "k1"}
    assert (cache / "resolver_picks.jsonl").read_text().endswith("\n")
    append_picks(str(cache), [{**rec, "key": "k2"}])   # file ends in a newline: no blank line
    assert "\n\n" not in (cache / "resolver_picks.jsonl").read_text()


def test_append_nothing_writes_nothing(tmp_path):
    append_picks(str(tmp_path / "c"), [])
    assert not (tmp_path / "c" / "resolver_picks.jsonl").exists()


# ------------------------------------------------------------------ agent file

def test_agent_frontmatter_and_length():
    from pathlib import Path
    agent = (Path(__file__).resolve().parent.parent / ".claude" / "agents"
             / "flashp-kegg-resolver.md").read_text(encoding="utf-8")
    head = agent.split("---")[1]
    assert "name: flashp-kegg-resolver" in head
    for line in ("model: haiku", "tools: Read, Write", "omitClaudeMd: true"):
        assert f"\n{line}\n" in head
    assert len(agent.splitlines()) < 60
    assert "Agent/KEGG_RESOLVER_AGENT.md" in agent
    protocol = (Path(__file__).resolve().parents[1] / "Agent/KEGG_RESOLVER_AGENT.md").read_text()
    assert len(protocol.splitlines()) < 60
    assert "checks the network's edges" not in protocol
    for word in ("`none`", "`clear`", "`probable`", ".out.json", "candidates", "`broader`",
                 '"broader": true'):
        assert word in protocol
