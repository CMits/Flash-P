#!/usr/bin/env python3
"""
================================================================================
ACCESSION BACKGROUND — genotype-specific test sets on ONE shared network
================================================================================

WHAT THIS DOES
--------------
Takes a validated FLASH-P network plus a table of accession backgrounds
(node -> multiplier relative to the reference accession) and emits, per
accession, a reconciled perturbation set in which every test is contrasted
against THAT accession's own background instead of the global WT = 1.0.

The network topology is shared and untouched: each accession directory
symlinks `network/` back to the parent. Only the baseline moves. That is the
point of the design — two accessions of one species have the same wiring in
the literature, so claiming two topologies would be claiming evidence that
does not exist. What differs is where each genotype sits on that wiring.

It reuses the pipeline's OWN encoding and simulator (`comparison_baseline:
"epistasis"` + `baseline_modifiers`, read by validation_common), so the
generated files run through `flashp_validator.py` / `ode_validator.py` /
`rwr_validator.py` unchanged and every number matches what FLASH-P would
produce for the same perturbation.

This is an ad-hoc analysis tool, not a numbered pipeline step. It lives in
Agent/shared/ for reuse but is intentionally OUTSIDE the Step 1-6 handoff flow.


WHY THE BASELINE MUST MOVE
--------------------------
An accession background shifts the phenotype on its own. Comparing a mutant in
accession CA against wild-type NQ confounds two things:

    P(gene, CA) / P(WT, NQ)  =  [accession main effect] x [gene effect]

The literature's expected direction ("ost1 KO raises conductance") is a
statement about the gene WITHIN a genotype, so the accession's own untreated
plant is the only baseline that can test it:

    P(gene, CA) / P(WT, CA)          <- what this tool encodes

The accession main effect is then a separate, reportable quantity
(P(WT, CA) / P(WT, reference)) rather than something smeared through every
test result. Same difference-of-differences logic as scan_gxe.py, with a
genotype in place of the environment lever.


BASELINE REWRITING (per source test)
------------------------------------
    cb = "WT"            baseline := BG                      (accession alone)
    cb = "mutant_alone"  baseline := BG + test modifiers     (rescue: mutant in
                         (no exogenous)                       this accession)
    cb = "epistasis"     baseline := BG + existing baseline  (GxE: keeps the
                         (exogenous unchanged)                environment anchor,
                                                              adds the genotype)

In all three the perturbed arm carries BG + the test's own modifiers, so the
background divides out and only the gene effect remains.

RESPONSE DIFFERENCES vs LEVEL DIFFERENCES
-----------------------------------------
`modifiers` encodes a LEVEL difference: this accession sits higher or lower on
some node, in every condition. That cancels out of both arms of a contrast, so
on its own it moves only the main effect and any test whose nodes interact with
it.

Many accession differences are not levels but RESPONSES — the accession fails to
induce something under stress. That needs `unresponsive`:

    "CA": {
      "modifiers": {},
      "unresponsive": [{
        "when_exogenous": ["Soil_Water_Deficit_Severe"],
        "nodes": ["MYB96"],
        "note": "why, + DOI"
      }]
    }

Read as: whenever this test supplies that lever, these nodes do not move — they
stay at their ambient WT value of 1.0 while the reference accession responds.
The pinning modifier is SOLVED by fixed-point iteration against the network
(see solve_unresponsive), not assumed, so it is a derived consequence of the
topology rather than a guess about effect size.

Pin the node the lever DRIVES, not the module's output. Pinning an output node
clamps the whole module, which makes every perturbation of its upstream genes
inert in that accession — asserting the pathway is non-functional rather than
merely unresponsive. Purely downstream nodes need no pin; they follow.

A node modifier cannot attenuate a single EDGE. Where a lever reaches a module
by more than one route, pinning the regulator leaves the direct route intact and
the accession stays partly responsive. That residual is a property of the base
network's wiring, and fixing it belongs in REFINEMENT, not here.

MODIFIER PRECEDENCE: when a test perturbs a node that also sits in the
background, the TEST wins in the perturbed arm and the BACKGROUND stands in the
baseline. A KO is absolute (0.0), not 0.0 x the accession level; an OE is
likewise driven to the absolute 2.0 rather than 2.0 x the accession level, on
the reasoning that a transgene sets its own expression level. If your OE lines
are dosage-sensitive to the endogenous allele, pass --relative-oe.


USAGE
-----
    # 1. write a template config next to the network's data files
    python Agent/shared/accession_background.py <NET> --init

    # 2. fill in the modifiers, then generate
    python Agent/shared/accession_background.py <NET>

    # 3. validate each accession like any other network dir
    python Agent/shared/flashp_validator.py <NET>/accessions/CA --csv

Config (<NET>/data/accession_backgrounds.json):

    {
      "species": "Nicotiana benthamiana",
      "reference": "NQ",
      "accessions": {
        "NQ": {"modifiers": {}, "note": "reference: every node at WT 1.0"},
        "CA": {"modifiers": {"NCED3": 1.4}, "note": "why, + DOI or dataset"}
      }
    }
================================================================================
"""
import sys
import json
import argparse
from pathlib import Path

# shared modules live next to this script
SHARED = Path(__file__).resolve().parent
sys.path.insert(0, str(SHARED))

from validation_common import load_equations                      # noqa: E402
from flashp_validator import FlashPSimulator, SimulationConfig     # noqa: E402

CONFIG_NAME = "accession_backgrounds.json"


def _resolve(net_dir: Path, filename: str) -> Path:
    """Find a network file under <NET>/network/ (canonical) or <NET>/ (flat)."""
    for cand in (net_dir / "network" / filename, net_dir / filename):
        if cand.exists():
            return cand
    raise FileNotFoundError(
        f"{filename} not found under {net_dir}/network/ or {net_dir}/")


def _load_json(p: Path):
    with open(p, encoding="utf-8") as fh:
        return json.load(fh)


def _write_json(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2)
        fh.write("\n")


def _rel(p: Path, base: Path) -> str:
    """Path relative to `base` when it sits underneath it, else absolute."""
    try:
        return str(p.relative_to(base))
    except ValueError:
        return str(p)


def write_template(net_dir: Path, node_ids, species: str) -> Path:
    """Write a config skeleton with empty backgrounds for the user to fill in."""
    out = net_dir / "data" / CONFIG_NAME
    if out.exists():
        print(f"Config already exists, not overwriting: {out}")
        return out
    tmpl = {
        "_help": (
            "modifiers map a network node to its level in this accession "
            "RELATIVE to the reference accession (1.0 = same as reference). "
            "Only list nodes that genuinely differ, and say why in `note`."
        ),
        "species": species,
        "reference": "REFERENCE_ACCESSION",
        "accessions": {
            "REFERENCE_ACCESSION": {
                "modifiers": {},
                "note": "reference: every node at WT 1.0",
            },
            "OTHER_ACCESSION": {
                "modifiers": {},
                "note": "LEVEL difference: node -> multiplier, plus evidence (DOI / dataset)",
                "unresponsive": [],
                "_unresponsive_help": (
                    "RESPONSE difference. One entry per rule: "
                    "{'when_exogenous': [lever nodes], 'nodes': [nodes that stay at 1.0], "
                    "'note': 'why + DOI'}. Pin the node the lever drives, not the "
                    "module output. Delete this key once filled in."
                ),
            },
        },
        "_valid_nodes": sorted(node_ids),
    }
    _write_json(out, tmpl)
    print(f"Wrote config template: {out}")
    print(f"  {len(node_ids)} valid node IDs listed under `_valid_nodes`.")
    print("  Fill in `reference`, the accession names, and their modifiers, "
          "then re-run without --init.")
    return out


def load_config(cfg_path: Path, node_ids):
    """Load + validate the accession config. Returns (reference, {acc: bg})."""
    cfg = _load_json(cfg_path)
    ref = cfg.get("reference")
    accs = cfg.get("accessions") or {}
    errors = []

    if not ref:
        errors.append("config has no `reference` accession")
    elif ref not in accs:
        errors.append(f"reference accession {ref!r} is not in `accessions`")
    if len(accs) < 2:
        errors.append("need at least 2 accessions (a reference and one other)")

    backgrounds, rulesets = {}, {}
    for name, spec in accs.items():
        mods = (spec or {}).get("modifiers") or {}
        if not isinstance(mods, dict):
            errors.append(f"{name}: `modifiers` must be an object, got {type(mods).__name__}")
            continue
        clean = {}
        for node, val in mods.items():
            if node not in node_ids:
                errors.append(f"{name}: node {node!r} is not in the network")
                continue
            try:
                fval = float(val)
            except (TypeError, ValueError):
                errors.append(f"{name}: modifier for {node!r} is not a number: {val!r}")
                continue
            if fval < 0:
                errors.append(f"{name}: modifier for {node!r} is negative: {fval}")
                continue
            clean[node] = fval
        backgrounds[name] = clean

        rules = (spec or {}).get("unresponsive") or []
        if isinstance(rules, dict):
            rules = [rules]
        for i, rule in enumerate(rules):
            levers = rule.get("when_exogenous") or []
            rnodes = rule.get("nodes") or []
            if not levers:
                errors.append(f"{name}: unresponsive[{i}] has no `when_exogenous` levers")
            if not rnodes:
                errors.append(f"{name}: unresponsive[{i}] has no `nodes`")
            for n in list(levers) + list(rnodes):
                if n not in node_ids:
                    errors.append(f"{name}: unresponsive[{i}] node {n!r} is not in the network")
        rulesets[name] = rules

    if ref in rulesets and rulesets[ref]:
        errors.append(
            f"reference accession {ref!r} must have no `unresponsive` rules "
            "— it defines the responsive baseline the others are compared against")
    if ref in backgrounds and backgrounds[ref]:
        errors.append(
            f"reference accession {ref!r} must have an EMPTY `modifiers` map "
            "— it defines the 1.0 scale that the others are relative to")

    non_ref_filled = [a for a in backgrounds
                      if a != ref and (backgrounds[a] or rulesets.get(a))]
    if not non_ref_filled:
        errors.append(
            "every non-reference accession is empty — nothing to generate. "
            "Give at least one accession a `modifiers` map (a level difference) "
            "or an `unresponsive` rule (a response difference).")

    if errors:
        print("Config errors:", file=sys.stderr)
        for e in errors:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)

    return ref, backgrounds, rulesets


def solve_unresponsive(sim, nodes, base_mods, exo, max_iter=40, tol=1e-9):
    """Find modifiers that hold `nodes` at their ambient WT value of 1.0.

    An accession that "does not respond" to a lever is not a level offset — it is
    the absence of an induction. Since WT baseline = 1.0 for every node, staying
    unresponsive means staying at 1.0 while the reference accession moves. A
    modifier is multiplicative on the computed value, so the pinning modifier is
    solved by fixed-point iteration rather than assumed: simulate, divide out
    however far the node drifted, repeat. The resulting number is DERIVED from
    the network, not a guess about effect size.

    Nodes already carried by the test's own modifiers are left alone — an
    explicit perturbation outranks the background.
    """
    m = dict(base_mods)
    pin = [n for n in nodes if n not in base_mods]
    for n in pin:
        m[n] = 1.0
    worst = float("inf")
    for _ in range(max_iter):
        vals, _conv, _it = sim.simulate(m, exo)
        worst = 0.0
        for n in pin:
            v = vals.get(n, 1.0)
            if v <= 0:
                continue
            worst = max(worst, abs(v - 1.0))
            m[n] = m[n] / v
        if worst < tol:
            break
    return m, pin, worst


def _lever_active(rule, exo) -> bool:
    """True when any lever this rule is conditioned on is supplied in this arm."""
    levers = rule.get("when_exogenous") or []
    return any(float(exo.get(l, 0.0)) > 0.0 for l in levers)


def apply_conditional(sim, rules, mods, exo):
    """Layer any triggered `unresponsive` rules onto one arm's modifiers."""
    nodes = []
    for rule in rules:
        if _lever_active(rule, exo):
            nodes.extend(rule.get("nodes") or [])
    if not nodes:
        return dict(mods), [], 0.0
    return solve_unresponsive(sim, sorted(set(nodes)), mods, exo)


def rebase_test(test: dict, bg: dict, relative_oe: bool, sim=None, rules=None):
    """Rewrite one reconciled test so it is contrasted against `bg`."""
    rules = rules or []
    out = dict(test)
    cb = test.get("cb", test.get("comparison_baseline", "WT"))
    mods = dict(test.get("m", test.get("gene_modifiers", {})) or {})
    exo = dict(test.get("exo", test.get("exogenous_supply", {})) or {})

    if relative_oe:
        mods = {n: (v * bg[n] if n in bg and v > 1.0 else v) for n, v in mods.items()}

    # perturbed arm: accession background, then the test's own modifiers on top
    pert_mods = {**bg, **mods}
    pinned = {"perturbed": [], "baseline": []}
    if rules and sim is not None:
        pert_mods, pins, _ = apply_conditional(sim, rules, pert_mods, exo)
        pinned["perturbed"] = pins
    out["m"] = pert_mods

    if cb == "epistasis":
        prev_bm = dict(test.get("baseline_modifiers",
                                test.get("network_baseline_modifiers", {})) or {})
        prev_be = dict(test.get("baseline_exogenous", {}) or {})
        base_mods, base_exo = {**bg, **prev_bm}, prev_be
        origin = "epistasis"
    elif cb in ("mutant_alone", "mutant"):
        # rescue: baseline is the mutant in THIS accession, no exogenous supply
        base_mods, base_exo = {**bg, **mods}, {}
        origin = "mutant_alone"
    else:
        base_mods, base_exo = dict(bg), {}
        origin = "WT"

    if rules and sim is not None:
        base_mods, pins, _ = apply_conditional(sim, rules, base_mods, base_exo)
        pinned["baseline"] = pins

    out["exo"] = exo
    out.pop("comparison_baseline", None)

    # Two loader behaviours force the baseline to be spelled out explicitly.
    #
    # 1. flashp_validator only takes the epistasis branch when `baseline_modifiers`
    #    is truthy, so an epistasis test carrying {} falls through to the rescue
    #    branch and is compared against its own mutant.
    # 2. validation_common reclassifies ANY test that has both exogenous supply and
    #    a non-1.0 gene modifier as `comparison_baseline: "mutant"`. A background or
    #    pin modifier trips that heuristic, and the baseline then gets simulated
    #    WITHOUT the lever — evaluating a drought-conditional pin in the ambient
    #    state, which is a plant that does not exist.
    #
    # So: if this accession contributes nothing to the test, hand it back exactly as
    # the reference encoded it. Otherwise always emit an explicit epistasis baseline,
    # seeding a neutral 1.0 entry when the baseline is genuinely the WT state — the
    # same convention the pipeline's own GxE tests use.
    touched = sorted(set(pert_mods) - set(mods))
    if not touched and not base_mods and not base_exo:
        out["cb"] = cb
        out.pop("baseline_modifiers", None)
        out.pop("baseline_exogenous", None)
        return out, origin, pinned

    if not base_mods:
        base_mods = {n: 1.0 for n in touched} or {n: 1.0 for n in mods}

    out["baseline_modifiers"] = base_mods
    out["baseline_exogenous"] = base_exo
    out["cb"] = "epistasis"
    return out, origin, pinned


def main():
    ap = argparse.ArgumentParser(
        description="Generate accession-specific perturbation sets on one shared network.")
    ap.add_argument("network_dir", help="<NET> directory (e.g. networks/Stomatal_Conductance_Watering_Nicotiana)")
    ap.add_argument("--config", default=None,
                    help=f"config path (default: <NET>/data/{CONFIG_NAME})")
    ap.add_argument("--init", action="store_true",
                    help="write a config template and exit")
    ap.add_argument("--relative-oe", action="store_true",
                    help="scale OE modifiers (>1.0) by the accession level instead of using them absolutely")
    ap.add_argument("--outdir", default="accessions",
                    help="subdirectory of <NET> to write into (default: accessions)")
    args = ap.parse_args()

    net_dir = Path(args.network_dir).resolve()
    if not net_dir.exists():
        sys.exit(f"Network directory not found: {net_dir}")

    net_json = _resolve(net_dir, "network.json")
    net = _load_json(net_json)
    node_ids = {n["id"] for n in net["nodes"]}
    meta = net.get("metadata", {})
    phenotype = meta.get("phenotype_node") or meta.get("phenotype")
    species = meta.get("species", "")

    if args.init:
        write_template(net_dir, node_ids, species)
        return

    cfg_path = Path(args.config) if args.config else net_dir / "data" / CONFIG_NAME
    if not cfg_path.exists():
        sys.exit(f"No config at {cfg_path}\n"
                 f"Run: python {Path(__file__).name} {args.network_dir} --init")
    reference, backgrounds, rulesets = load_config(cfg_path, node_ids)

    pert_path = net_dir / "data" / "reconciled_perturbation_dataset.json"
    if not pert_path.exists():
        sys.exit(f"No reconciled perturbation set at {pert_path} — run Step 3 first.")
    pert_file = _load_json(pert_path)
    tests = pert_file.get("perturbations", [])

    # simulator, for the accession main effects
    alg = FlashPSimulator(load_equations(str(_resolve(net_dir, "algebraic_equations.json"))),
                          SimulationConfig())
    wt = alg.get_wt_baseline().get(phenotype, 1.0)

    print(f"Network   : {net_dir.name}  ({len(node_ids)} nodes, {len(tests)} tests)")
    print(f"Phenotype : {phenotype}   WT = {wt:.4f}")
    print(f"Reference : {reference}")
    print()
    print(f"{'accession':<14}{'bg nodes':>9}{'main effect':>13}{'tests':>7}"
          f"{'cond':>6}   {'from WT/mut/epi':<16}")
    print("-" * 74)

    written = []
    for acc, bg in backgrounds.items():
        rules = rulesets.get(acc) or []
        vals, converged, _ = alg.simulate(bg, {})
        acc_phen = vals.get(phenotype, 1.0)
        main_effect = acc_phen / wt if wt else float("nan")

        if acc == reference or (not bg and not rules):
            print(f"{acc:<14}{len(bg):>9}{main_effect:>13.4f}{len(tests):>7}"
                  f"{0:>6}   {'(reference)':<16}")
            continue

        rebased, origins = [], {"WT": 0, "mutant_alone": 0, "epistasis": 0}
        n_conditional = 0
        for t in tests:
            rt, origin, pinned = rebase_test(t, bg, args.relative_oe, alg, rules)
            rebased.append(rt)
            origins[origin] += 1
            if pinned["perturbed"] or pinned["baseline"]:
                n_conditional += 1

        acc_dir = net_dir / args.outdir / acc
        (acc_dir / "data").mkdir(parents=True, exist_ok=True)

        # share the topology rather than copying it
        link = acc_dir / "network"
        if not link.exists():
            link.symlink_to(Path("..") / ".." / "network", target_is_directory=True)

        out_meta = dict(pert_file.get("metadata", {}))
        out_meta.update({
            "accession": acc,
            "reference_accession": reference,
            "background_modifiers": bg,
            "unresponsive_rules": rules,
            "conditional_tests": n_conditional,
            "background_source": _rel(cfg_path, net_dir.parent.parent),
            "shared_network": _rel(net_json, net_dir.parent.parent),
            "total_tested": len(rebased),
            "total_found": len(rebased),
        })
        _write_json(acc_dir / "data" / "reconciled_perturbation_dataset.json",
                    {"metadata": out_meta, "perturbations": rebased})

        _write_json(acc_dir / "accession_manifest.json", {
            "accession": acc,
            "reference_accession": reference,
            "phenotype_node": phenotype,
            "background_modifiers": bg,
            "unresponsive_rules": rules,
            "conditional_tests": n_conditional,
            "background_converged": converged,
            "phenotype_reference_WT": wt,
            "phenotype_accession_WT": acc_phen,
            "accession_main_effect": main_effect,
            "tests": len(rebased),
            "rebased_from": origins,
            "relative_oe": args.relative_oe,
        })

        origin_str = f"{origins['WT']}/{origins['mutant_alone']}/{origins['epistasis']}"
        flag = "" if converged else "  [!] background did not converge"
        print(f"{acc:<14}{len(bg):>9}{main_effect:>13.4f}{len(rebased):>7}"
              f"{n_conditional:>6}   {origin_str:<16}{flag}")
        written.append(acc_dir)

    print()
    if written:
        print("Wrote:")
        for d in written:
            print(f"  {d}")
        print("\nValidate each with:")
        for d in written:
            print(f"  python Agent/shared/flashp_validator.py {d} --csv")
    print("\n`main effect` = P(accession WT) / P(reference WT) — the genotype's own")
    print("shift in the phenotype, now held OUT of every individual test result.")


if __name__ == "__main__":
    main()
