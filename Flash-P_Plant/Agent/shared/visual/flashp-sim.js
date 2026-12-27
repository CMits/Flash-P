/*
 * flashp-sim.js — in-browser perturbation engine for the FLASH-P Studio.
 *
 * A faithful vanilla-JS port of the website's client-side propagation engine
 *   FLASHP_WEBSITE/Flash-P-AI/src/lib/traits/propagation/{algebraic,rwr,ode,common}.ts
 * which themselves port the Python validators (flashp_validator / rwr_validator /
 * ode_validator). All three methods are pure arithmetic loops — no backend, no deps.
 *
 * Every node is normalised so the wild-type steady state is 1 (RWR signals are 0 at
 * WT); a perturbation is read as a fold change (RWR: a signed Δ) against that baseline.
 *
 * Data shapes (embedded by network_to_studio.py, matching the website types):
 *   net      = { nodes:[{id, ty, fn?, src?}], edges:[{s, t, x}] }   // ty = FULL type
 *   algEq    = { equations:[{n, a:[...], inh:[...]}] } | null
 *   perturb  = { geneModifiers:{id:mult}, exogenous:{id:value} }
 *   params   = { alpha?, K?, n? }  (best-of-sweep from accuracy_metrics.json)
 *
 * Usage:
 *   var res = FLASHPSIM.runSimulation('algebraic', { net, algEq, perturbation, baseline, params });
 *   // res = { method, iterations:[{step,values}], baselineIterations, wtValues,
 *   //         baselineLabel, phenotype, phenotypeValue, wtPhenotypeValue, ratio,
 *   //         predictedDirection, converged, convergedAt }
 */
(function (global) {
  'use strict';

  var METHOD_LABELS = {
    algebraic: 'Algebraic (Flash-P)',
    rwr: 'RWR',
    loglinear: 'ODE (log-linear, reported)',
    ode: 'ODE (Hill)',
  };

  // Gene perturbation modifiers (match the GUI / validators).
  var MODIFIERS = { KO: 0, KD: 0.5, WT: 1, OE: 2 };
  var MODIFIER_LABELS = [
    { value: 0, label: 'KO (knockout)' },
    { value: 0.5, label: 'KD (knockdown)' },
    { value: 2, label: 'OE (overexpression)' },
  ];

  var EMPTY = { geneModifiers: {}, exogenous: {} };

  // ---- shared helpers (common.ts) ----------------------------------------

  function nodeTypes(net) {
    var m = {};
    for (var i = 0; i < net.nodes.length; i++) m[net.nodes[i].id] = net.nodes[i].ty || 'GENE';
    return m;
  }

  /** The phenotype node (simulation target): the PHENOTYPE node, else the last node. */
  function phenotypeNode(net) {
    for (var i = 0; i < net.nodes.length; i++) {
      if ((net.nodes[i].ty || '') === 'PHENOTYPE') return net.nodes[i].id;
    }
    return net.nodes.length ? net.nodes[net.nodes.length - 1].id : null;
  }

  /**
   * Per-node activator/inhibitor lists. Prefers the validated equation file
   * (faithful to FlashP); falls back to deriving them from the signed edges.
   */
  function buildEquations(net, file) {
    var types = nodeTypes(net);
    var eqs = {};
    for (var i = 0; i < net.nodes.length; i++) {
      var id = net.nodes[i].id;
      eqs[id] = { nodeType: types[id] || 'GENE', activators: [], inhibitors: [] };
    }
    var rows = file && file.equations;
    if (rows && rows.length) {
      for (var r = 0; r < rows.length; r++) {
        var row = rows[r];
        var nid = row.n != null ? row.n : row.node;
        if (nid == null || !eqs[nid]) continue;
        eqs[nid].activators = row.a || row.activators || [];
        eqs[nid].inhibitors = row.inh || row.inhibitors || [];
      }
    } else {
      for (var e = 0; e < net.edges.length; e++) {
        var ed = net.edges[e];
        if (!eqs[ed.t]) continue;
        (ed.x > 0 ? eqs[ed.t].activators : eqs[ed.t].inhibitors).push(ed.s);
      }
    }
    return eqs;
  }

  /* = DIRECTION_THRESHOLD in Agent/shared/validation_common.py (Decision D8). */
  var DIRECTION_THRESHOLD = 0.01;

  function classifyDirection(ratio, threshold) {
    threshold = threshold == null ? DIRECTION_THRESHOLD : threshold;
    if (ratio > 1 + threshold) return 'increased';
    if (ratio < 1 - threshold) return 'decreased';
    return 'unchanged';
  }

  /** Nodes a user can perturb / treat, sorted by id (for the builder UI). */
  function perturbableNodes(net) {
    return net.nodes
      .map(function (n) { return { id: n.id, ty: n.ty || 'GENE', fn: n.fn }; })
      .sort(function (a, b) { return a.id < b.id ? -1 : a.id > b.id ? 1 : 0; });
  }

  // ---- Algebraic (Flash-P): geometric activation, bounded inhibition -------

  var ALG = {
    epsilon: 0.1, K: 10, activatorFloor: 0.01,
    damping: 0.7, maxIter: 100, tol: 1e-4, directionThreshold: DIRECTION_THRESHOLD,
  };

  function runAlgebraic(net, file, perturbation, baseline, baselineLabel) {
    baseline = baseline || EMPTY;
    baselineLabel = baselineLabel || 'Wild type';
    var eqs = buildEquations(net, file);
    var ids = net.nodes.map(function (n) { return n.id; });
    var sourceNodes = {};
    for (var i = 0; i < ids.length; i++) {
      var id = ids[i];
      if (eqs[id].activators.length === 0 && eqs[id].inhibitors.length === 0) sourceNodes[id] = true;
    }
    var order = ids.filter(function (id) { return sourceNodes[id]; })
      .concat(ids.filter(function (id) { return !sourceNodes[id]; }));

    // value = activation × inhibition × gene_modifier + exogenous_supply (all node types alike).
    function computeNode(id, eq, values, gm, exo) {
      var geneMod = gm[id] != null ? gm[id] : 1;
      var activation = 1, inhibition = 1, k;
      if (eq.activators.length) {
        var prod = 1;
        for (k = 0; k < eq.activators.length; k++) {
          prod *= Math.max(values[eq.activators[k]] != null ? values[eq.activators[k]] : 1, ALG.activatorFloor);
        }
        activation = Math.pow(prod, 1 / eq.activators.length);
      }
      if (eq.inhibitors.length) {
        var iprod = 1;
        for (k = 0; k < eq.inhibitors.length; k++) {
          iprod *= values[eq.inhibitors[k]] != null ? values[eq.inhibitors[k]] : 1;
        }
        inhibition = Math.min(1 / Math.max(iprod, ALG.epsilon), ALG.K);
      }
      return Math.max(activation * inhibition * geneMod + (exo[id] != null ? exo[id] : 0), 0);
    }

    function simulate(gm, exo) {
      var values = {}, id, it;
      for (id in eqs) values[id] = 1;
      for (id in sourceNodes) values[id] = computeNode(id, eqs[id], values, gm, exo);
      var trace = [{ step: 0, values: copy(values), maxChange: null }];
      var cur = values, converged = false, convergedAt = ALG.maxIter;
      for (it = 0; it < ALG.maxIter; it++) {
        var next = {}, maxChange = 0;
        for (var o = 0; o < order.length; o++) {
          id = order[o];
          var computed = computeNode(id, eqs[id], cur, gm, exo);
          if (sourceNodes[id]) {
            next[id] = computed;
            maxChange = Math.max(maxChange, Math.abs(computed - cur[id]));
          } else {
            var old = cur[id];
            var nv = (1 - ALG.damping) * computed + ALG.damping * old;
            next[id] = nv;
            maxChange = Math.max(maxChange, Math.abs(nv - old));
          }
        }
        cur = next;
        trace.push({ step: it + 1, values: copy(cur), maxChange: maxChange });
        if (maxChange < ALG.tol) { converged = true; convergedAt = it + 1; break; }
      }
      return { values: cur, trace: trace, converged: converged, convergedAt: convergedAt };
    }

    var base = simulate(baseline.geneModifiers, baseline.exogenous);
    var pert = simulate(perturbation.geneModifiers, perturbation.exogenous);
    return finishRatio('algebraic', net, pert, base, baselineLabel, ALG.directionThreshold);
  }

  // ---- RWR: signed signal propagation -------------------------------------

  var RWR = { defaultAlpha: 0.85, maxIter: 50, tol: 1e-4, dirThreshold: 1e-5 };

  function modifierToInitialSignal(m) {
    return m === 0 ? -1 : m === 0.5 ? -0.5 : m >= 2 ? 1 : m - 1;
  }

  function runRWR(net, perturbation, baseline, baselineLabel, params) {
    baseline = baseline || EMPTY;
    baselineLabel = baselineLabel || 'Wild type';
    var ALPHA = params && params.alpha != null ? params.alpha : RWR.defaultAlpha;
    var ids = net.nodes.map(function (n) { return n.id; });
    var idSet = {};
    for (var i = 0; i < ids.length; i++) idSet[ids[i]] = true;

    var regulatorsOf = {};
    for (i = 0; i < ids.length; i++) regulatorsOf[ids[i]] = [];
    for (var e = 0; e < net.edges.length; e++) {
      var ed = net.edges[e];
      if (regulatorsOf[ed.t]) regulatorsOf[ed.t].push([ed.s, ed.x > 0 ? 1 : -1]);
    }

    function initialFrom(p) {
      var init = {}, g, v;
      for (g in p.geneModifiers) { if (idSet[g]) init[g] = modifierToInitialSignal(p.geneModifiers[g]); }
      for (v in p.exogenous) { if (idSet[v]) init[v] = (init[v] || 0) + Math.min(p.exogenous[v], 1); }
      return init;
    }

    function run(init) {
      var signals = {}, id;
      for (var j = 0; j < ids.length; j++) signals[ids[j]] = init[ids[j]] != null ? init[ids[j]] : 0;
      var trace = [{ step: 0, values: copy(signals), maxChange: null }];
      var converged = false, convergedAt = RWR.maxIter;
      for (var it = 0; it < RWR.maxIter; it++) {
        var next = {}, maxChange = 0;
        for (var k = 0; k < ids.length; k++) {
          id = ids[k];
          var regs = regulatorsOf[id];
          if (regs.length === 0) {
            next[id] = init[id] != null ? init[id] : 0;
          } else {
            var sum = 0;
            for (var rr = 0; rr < regs.length; rr++) sum += regs[rr][1] * (signals[regs[rr][0]] || 0);
            var mean = sum / regs.length;
            next[id] = ALPHA * mean + (1 - ALPHA) * (init[id] != null ? init[id] : 0);
          }
          maxChange = Math.max(maxChange, Math.abs(next[id] - signals[id]));
        }
        signals = next;
        trace.push({ step: it + 1, values: copy(signals), maxChange: maxChange });
        if (maxChange < RWR.tol) { converged = true; convergedAt = it + 1; break; }
      }
      return { values: signals, trace: trace, converged: converged, convergedAt: convergedAt };
    }

    var base = run(initialFrom(baseline));
    var pert = run(initialFrom(perturbation));

    var phenotype = phenotypeNode(net);
    var phenotypeValue = phenotype ? (pert.values[phenotype] || 0) : 0;
    var basePhenotype = phenotype ? (base.values[phenotype] || 0) : 0;
    var diff = phenotypeValue - basePhenotype;
    var direction = diff > RWR.dirThreshold ? 'increased' : diff < -RWR.dirThreshold ? 'decreased' : 'unchanged';
    return {
      method: 'rwr', iterations: pert.trace, baselineIterations: base.trace,
      wtValues: base.values, baselineLabel: baselineLabel, phenotype: phenotype,
      phenotypeValue: phenotypeValue, wtPhenotypeValue: basePhenotype, ratio: diff,
      predictedDirection: direction, converged: pert.converged, convergedAt: pert.convergedAt,
    };
  }

  // ---- ODE: Hill-function dynamics, explicit Euler ------------------------

  var ODE = { K: 1.0, n: 2, activatorFloor: 0.01, dt: 0.1, maxTime: 50, tol: 1e-4, directionThreshold: DIRECTION_THRESHOLD };

  function hillActivation(x, K, n) {
    if (x <= 0) return 0;
    var Kn = Math.pow(K, n), xn = Math.pow(x, n);
    return (xn * (Kn + 1)) / (Kn + xn);
  }
  function hillInhibition(x, K, n) {
    var Kn = Math.pow(K, n);
    if (x <= 0) return (Kn + 1) / Kn;
    var xn = Math.pow(x, n);
    return (Kn + 1) / (Kn + xn);
  }

  function runODE(net, file, perturbation, baseline, baselineLabel, params) {
    baseline = baseline || EMPTY;
    baselineLabel = baselineLabel || 'Wild type';
    var K = params && params.K != null ? params.K : ODE.K;
    var n = params && params.n != null ? params.n : ODE.n;
    var eqs = buildEquations(net, file);
    var ids = net.nodes.map(function (nd) { return nd.id; });
    var sourceNodes = {};
    for (var i = 0; i < ids.length; i++) {
      var id = ids[i];
      if (eqs[id].activators.length === 0 && eqs[id].inhibitors.length === 0) sourceNodes[id] = true;
    }

    function production(id, eq, values, gm, exo) {
      var geneMod = gm[id] != null ? gm[id] : 1, k;
      var activation = 1;
      for (k = 0; k < eq.activators.length; k++) {
        var v = Math.max(values[eq.activators[k]] != null ? values[eq.activators[k]] : 1, ODE.activatorFloor);
        activation *= hillActivation(v, K, n);
      }
      var inhibition = 1;
      for (k = 0; k < eq.inhibitors.length; k++) {
        inhibition *= hillInhibition(values[eq.inhibitors[k]] != null ? values[eq.inhibitors[k]] : 1, K, n);
      }
      return Math.max(activation * inhibition * geneMod + (exo[id] != null ? exo[id] : 0), 0);
    }

    function simulate(gm, exo) {
      var values = {}, id;
      for (id in eqs) values[id] = 1;
      for (id in sourceNodes) values[id] = production(id, eqs[id], values, gm, exo);
      var trace = [{ step: 0, values: copy(values), maxChange: null }];
      var cur = values, converged = false;
      var numSteps = Math.round(ODE.maxTime / ODE.dt), convergedAt = numSteps;
      for (var step = 0; step < numSteps; step++) {
        var next = {}, maxChange = 0;
        for (var k = 0; k < ids.length; k++) {
          id = ids[k];
          var prod = production(id, eqs[id], cur, gm, exo), nv;
          if (sourceNodes[id]) {
            nv = prod;
          } else {
            var x = cur[id];
            nv = Math.max(0, x + (prod - x) * ODE.dt);
          }
          next[id] = nv;
          maxChange = Math.max(maxChange, Math.abs(nv - cur[id]));
        }
        cur = next;
        trace.push({ step: step + 1, values: copy(cur), maxChange: maxChange });
        if (maxChange < ODE.tol) { converged = true; convergedAt = step + 1; break; }
      }
      return { values: cur, trace: trace, converged: converged, convergedAt: convergedAt };
    }

    var base = simulate(baseline.geneModifiers, baseline.exogenous);
    var pert = simulate(perturbation.geneModifiers, perturbation.exogenous);
    return finishRatio('ode', net, pert, base, baselineLabel, ODE.directionThreshold);
  }


  // ---- ODE, log-linear response (the reported model) ----------------------
  /*
   * A port of LogLinearSimulator in Agent/shared/ode_validator.py:
   *   log x = A log x + log(max(modifier, 0.01)) + log(max(1 + supply, 0.01)),
   * A[i][j] = n K^n / (K^n + 1) for an activator, -n / (K^n + 1) for an inhibitor.
   * A knocked-out node (modifier exactly 0) loses its inputs (the knockout clamp), so a change
   * reaching the trait only through it has no effect. The answer is one exact linear solve;
   * the trace the Visual Propagation view replays is a Jacobi iteration in log space from wild
   * type (y <- A y + u), and its last step is always the exact answer.
   */
  var LL = { activatorFloor: 0.01, koLevel: 0, maxSteps: 200, tol: 1e-9, exactTol: 1e-6,
             logCap: 50, directionThreshold: DIRECTION_THRESHOLD };

  /** The log-space system for one network: equation rows when present (like Python), else edges. */
  function logLinearSystem(net, algEq, K, n) {
    var rows = algEq && algEq.equations && algEq.equations.length ? algEq.equations : null;
    var ids = [], eqs = {}, i, j;
    if (rows) {
      for (i = 0; i < rows.length; i++) {
        var row = rows[i];
        var nid = row.n != null ? row.n : row.node;
        if (nid == null || eqs[nid]) continue;
        ids.push(nid);
        eqs[nid] = { a: row.a || row.activators || [], inh: row.inh || row.inhibitors || [],
                     ep: row.exogenous_positive || [], en: row.exogenous_negative || [] };
      }
    } else {
      for (i = 0; i < net.nodes.length; i++) {
        ids.push(net.nodes[i].id);
        eqs[net.nodes[i].id] = { a: [], inh: [], ep: [], en: [] };
      }
      for (j = 0; j < net.edges.length; j++) {
        var ed = net.edges[j];
        if (!eqs[ed.t]) continue;
        (ed.x > 0 ? eqs[ed.t].a : eqs[ed.t].inh).push(ed.s);
      }
    }
    var index = {};
    for (i = 0; i < ids.length; i++) index[ids[i]] = i;
    var Kn = Math.pow(K, n);
    var act = n * Kn / (Kn + 1), inh = -n / (Kn + 1);
    var inputs = ids.map(function () { return {}; });
    for (i = 0; i < ids.length; i++) {
      var eq = eqs[ids[i]];
      for (j = 0; j < eq.a.length; j++) {
        if (index[eq.a[j]] == null) continue;
        var c = index[eq.a[j]];
        inputs[i][c] = (inputs[i][c] || 0) + act;
      }
      for (j = 0; j < eq.inh.length; j++) {
        if (index[eq.inh[j]] == null) continue;
        var h = index[eq.inh[j]];
        inputs[i][h] = (inputs[i][h] || 0) + inh;
      }
    }
    return { ids: ids, index: index, inputs: inputs, eqs: eqs, act: act, inh: inh, K: K, n: n };
  }

  /** Each node's own log-space input u (modifier and supply) for a run. */
  function logInputs(sys, gm, exo) {
    var floor = Math.max(LL.koLevel, LL.activatorFloor);
    return sys.ids.map(function (id) {
      var eq = sys.eqs[id], k;
      var mod = gm[id] != null ? gm[id] : 1;
      var supply = exo[id] != null ? exo[id] : 0;
      for (k = 0; k < eq.ep.length; k++) supply += exo[eq.ep[k]] || 0;
      for (k = 0; k < eq.en.length; k++) supply -= exo[eq.en[k]] || 0;
      return Math.log(Math.max(mod, floor)) + Math.log(Math.max(1 + supply, LL.activatorFloor));
    });
  }

  /** Slope of edge j -> i after gate scales (scale keys are "source\u0000target"). */
  function slopeOf(sys, i, j, scale) {
    var w = sys.inputs[i][j];
    if (scale) {
      var key = sys.ids[j] + '\u0000' + sys.ids[i];
      if (scale[key] != null) w *= scale[key];
    }
    return w;
  }

  /**
   * Exact solve of (I - A) y = u + offsets, clamped rows set to unit rows (no inputs) and
   * no offset. Gaussian elimination with partial pivoting; a pivot below 1e-12 is nudged to
   * 1e-12, as in Python (a loop with gain exactly 1).
   */
  function solveLog(sys, u, clamped, scale, offsets) {
    var size = sys.ids.length, i, j, k;
    var M = [], b = [];
    for (i = 0; i < size; i++) {
      var row = new Array(size);
      for (j = 0; j < size; j++) row[j] = i === j ? 1 : 0;
      if (!clamped[i]) {
        for (var c in sys.inputs[i]) row[+c] -= slopeOf(sys, i, +c, scale);
      }
      M.push(row);
      b.push(u[i] + (!clamped[i] && offsets && offsets[sys.ids[i]] ? offsets[sys.ids[i]] : 0));
    }
    for (k = 0; k < size; k++) {
      var piv = k;
      for (i = k + 1; i < size; i++) if (Math.abs(M[i][k]) > Math.abs(M[piv][k])) piv = i;
      if (Math.abs(M[piv][k]) < 1e-12) M[piv][k] = 1e-12;
      if (piv !== k) {
        var tr = M[k]; M[k] = M[piv]; M[piv] = tr;
        var tb = b[k]; b[k] = b[piv]; b[piv] = tb;
      }
      for (i = k + 1; i < size; i++) {
        var f = M[i][k] / M[k][k];
        if (!f) continue;
        for (j = k; j < size; j++) M[i][j] -= f * M[k][j];
        b[i] -= f * b[k];
      }
    }
    var y = new Array(size);
    for (i = size - 1; i >= 0; i--) {
      var sum = b[i];
      for (j = i + 1; j < size; j++) sum -= M[i][j] * y[j];
      y[i] = sum / M[i][i];
    }
    return y;
  }

  function logValues(sys, y, net, gm) {
    var v = {}, i;
    // network nodes without an equation row are not solved (as in Python): wild type x modifier
    if (net && net.nodes) {
      for (i = 0; i < net.nodes.length; i++) {
        var id = net.nodes[i].id;
        if (sys.index[id] == null) v[id] = gm && gm[id] != null ? gm[id] : 1;
      }
    }
    for (i = 0; i < sys.ids.length; i++) {
      v[sys.ids[i]] = Math.exp(Math.max(Math.min(y[i], LL.logCap), -LL.logCap));
    }
    return v;
  }

  /** One arm (perturbed or baseline): exact answer plus the Jacobi replay trace. */
  function logLinearArm(sys, net, gm, exo, scale, offsets) {
    var size = sys.ids.length, i, c;
    var u = logInputs(sys, gm, exo);
    var clamped = {};
    for (i = 0; i < size; i++) {
      var hasInputs = false;
      for (c in sys.inputs[i]) { hasInputs = true; break; }
      if (gm[sys.ids[i]] === 0 && hasInputs) clamped[i] = true;
    }
    var exact = solveLog(sys, u, clamped, scale, offsets);
    var rhs = u.map(function (x, k) {
      return x + (!clamped[k] && offsets && offsets[sys.ids[k]] ? offsets[sys.ids[k]] : 0);
    });
    var y = new Array(size);
    for (i = 0; i < size; i++) y[i] = 0;
    var trace = [{ step: 0, values: logValues(sys, y, net, {}), maxChange: null }];
    var settled = false;
    for (var step = 1; step <= LL.maxSteps; step++) {
      var next = new Array(size), maxChange = 0, finite = true;
      for (i = 0; i < size; i++) {
        var s = rhs[i];
        if (!clamped[i]) for (c in sys.inputs[i]) s += slopeOf(sys, i, +c, scale) * y[+c];
        next[i] = s;
        if (!isFinite(s)) finite = false;
        maxChange = Math.max(maxChange, Math.abs(s - y[i]));
      }
      if (!finite) break;
      y = next;
      trace.push({ step: step, values: logValues(sys, y, net, gm), maxChange: maxChange });
      if (maxChange < LL.tol) { settled = true; break; }
    }
    var off = 0;
    for (i = 0; i < size; i++) off = Math.max(off, Math.abs(y[i] - exact[i]));
    var converged = settled && off <= LL.exactTol;
    var last = trace[trace.length - 1];
    if (converged) {
      last.values = logValues(sys, exact, net, gm);       // the replay ends on the exact answer
    } else {
      // The iteration does not settle (a loop with gain >= 1): its steps would only show the
      // divergence, so the replay goes straight from wild type to the exact answer.
      trace = [trace[0], { step: 1, values: logValues(sys, exact, net, gm), maxChange: null }];
    }
    return { values: trace[trace.length - 1].values, trace: trace, converged: converged,
             convergedAt: trace.length - 1, y: exact };
  }

  // ---- environment gates (gates.py, GatedSimulator; spec 2026-11-03 form B) -----
  /*
   * A gate says a gene (all its out-edges among the equation rows) or one edge acts only under
   * one level of an ENVIRONMENT node. Openness g runs 0..1 in log space between the closed and
   * the open level. A gated edge j -> i with slope a contributes a (g log x_j + (1 - g) log
   * x_j^env), x^env being the ungated solve of the run's ENVIRONMENT inputs alone: a closed
   * gate blocks what a mutant or an upstream gene does to j, while the environment's own
   * effect through j still passes. Several gates on one edge multiply.
   * Studio gate object: {gid, n | s,t, e, open, closed, on, source: 'literature'|'user', ...}.
   */
  function environmentNodes(net) {
    return net.nodes.filter(function (nd) {
      var t = String(nd.ty || '').toUpperCase();
      return t === 'ENVIRONMENT' || t === 'E';
    }).map(function (nd) { return nd.id; });
  }

  /** An ENVIRONMENT node's value in a run: modifier x (1 + supply), each floored at 0.01. */
  function envValue(node, gm, exo) {
    var floor = Math.max(LL.koLevel, LL.activatorFloor);
    var mod = gm && gm[node] != null ? gm[node] : 1;
    var sup = exo && exo[node] != null ? exo[node] : 0;
    return Math.max(mod, floor) * Math.max(1 + sup, LL.activatorFloor);
  }

  /** g in [0, 1]: 0 at or beyond the closed level, 1 at or beyond the open level. */
  function openness(value, open, closed) {
    var lo = Math.log(open), lc = Math.log(closed);
    if (!isFinite(lo) || !isFinite(lc) || lo === lc) return 1;   // not a usable gate: leave the edge open
    var lv = Math.log(Math.max(value, 1e-300));
    return Math.min(1, Math.max(0, (lv - lc) / (lo - lc)));
  }

  /** The edges [source, target] a gate covers in a log-linear system (equation rows only). */
  function gateEdgesIn(sys, gate) {
    var out = [], i;
    if (gate.n != null) {
      var j = sys.index[gate.n];
      if (j == null) return out;
      var targets = [];
      for (i = 0; i < sys.ids.length; i++) if (sys.inputs[i][j] != null) targets.push(sys.ids[i]);
      targets.sort();
      for (i = 0; i < targets.length; i++) out.push([gate.n, targets[i]]);
      return out;
    }
    var s = sys.index[gate.s], t = sys.index[gate.t];
    if (s != null && t != null && sys.inputs[t][s] != null) out.push([gate.s, gate.t]);
    return out;
  }

  /** Each gated edge's openness in a run ("source\u0000target" -> g), only edges with g < 1. */
  function gateScales(sys, gates, gm, exo) {
    var scale = {}, i, k;
    for (i = 0; i < (gates || []).length; i++) {
      var g = gates[i];
      var gv = openness(envValue(g.e, gm, exo), g.open, g.closed);
      var edges = gateEdgesIn(sys, g);
      for (k = 0; k < edges.length; k++) {
        var key = edges[k][0] + '\u0000' + edges[k][1];
        scale[key] = (scale[key] != null ? scale[key] : 1) * gv;
      }
    }
    var out = {};
    for (var e in scale) if (scale[e] < 1) out[e] = scale[e];
    return out;
  }

  /** One arm with gates: scales, the form-B offsets from the environment-only solve, then the solve. */
  function gatedArm(sys, net, gm, exo, gates, envIds) {
    var scale = gateScales(sys, gates, gm, exo);
    var any = false;
    for (var e in scale) { any = true; break; }
    if (!any) return logLinearArm(sys, net, gm, exo);
    var envGm = {}, envExo = {}, i;
    for (i = 0; i < envIds.length; i++) {
      if (gm[envIds[i]] != null) envGm[envIds[i]] = gm[envIds[i]];
      if (exo[envIds[i]] != null) envExo[envIds[i]] = exo[envIds[i]];
    }
    var u = logInputs(sys, envGm, envExo);
    var clamped = {};
    for (i = 0; i < sys.ids.length; i++) {
      var hasInputs = false;
      for (var c in sys.inputs[i]) { hasInputs = true; break; }
      if (envGm[sys.ids[i]] === 0 && hasInputs) clamped[i] = true;
    }
    var yEnv = solveLog(sys, u, clamped, null, null);
    var offsets = {};
    for (e in scale) {
      var parts = e.split('\u0000');
      var src = sys.index[parts[0]], tgt = sys.index[parts[1]];
      var ly = Math.max(Math.min(yEnv[src], LL.logCap), -LL.logCap);
      offsets[parts[1]] = (offsets[parts[1]] || 0) + (1 - scale[e]) * sys.inputs[tgt][src] * ly;
    }
    return logLinearArm(sys, net, gm, exo, scale, offsets);
  }

  function runLogLinear(net, file, perturbation, baseline, baselineLabel, params, opts) {
    baseline = baseline || EMPTY;
    baselineLabel = baselineLabel || 'Wild type';
    opts = opts || {};
    var K = params && params.K != null ? params.K : ODE.K;
    var n = params && params.n != null ? params.n : ODE.n;
    var sys = logLinearSystem(net, file, K, n);
    var gates = opts.ignoreGates ? [] : (opts.gates || []);
    var envIds = environmentNodes(net);
    var pgm = perturbation.geneModifiers || {}, pexo = perturbation.exogenous || {};
    var base = gatedArm(sys, net, baseline.geneModifiers || {}, baseline.exogenous || {}, gates, envIds);
    var pert = gatedArm(sys, net, pgm, pexo, gates, envIds);
    var res = finishRatio('loglinear', net, pert, base, baselineLabel, LL.directionThreshold);
    res.gates = gates.map(function (g) {
      return { gid: g.gid, g: openness(envValue(g.e, pgm, pexo), g.open, g.closed), edges: gateEdgesIn(sys, g) };
    });
    res.gatesChanged = false;
    if (gates.length) {
      var plain = finishRatio('loglinear', net,
        logLinearArm(sys, net, pgm, pexo),
        logLinearArm(sys, net, baseline.geneModifiers || {}, baseline.exogenous || {}),
        baselineLabel, LL.directionThreshold);
      res.plain = { ratio: plain.ratio, predictedDirection: plain.predictedDirection };
      res.gatesChanged = plain.predictedDirection !== res.predictedDirection ||
        Math.abs(plain.ratio - res.ratio) > 1e-9;
    }
    return res;
  }


  // ---- gate and condition helpers for the Simulate view (pure; tested under Node) ----

  function presetsOf(entry) { return (entry && entry.presets) || []; }

  /**
   * "Acts only under" choices for a gate on ENVIRONMENT node `e`: each non-wild-type preset X
   * (open at X, closed at wild type), then the wild-type level, off at each non-wild-type Y.
   */
  function gateOptions(e, entry) {
    var others = presetsOf(entry).filter(function (p) { return Math.abs(p.value - 1) > 1e-9; });
    var wt = (entry && entry.wt) || 'Normal';
    var out = others.map(function (x) {
      return { label: e + ': ' + x.name, e: e, on: x.name, open: x.value, closed: 1 };
    });
    others.forEach(function (y) {
      out.push({ label: e + ': ' + wt + ' (off at ' + y.name + ')', e: e, on: wt, open: 1, closed: y.value });
    });
    return out;
  }

  /** Edges [source, target] a gate would cover in this network (equation rows; gene or edge). */
  function coveredEdges(net, algEq, gate) {
    return gateEdgesIn(logLinearSystem(net, algEq, ODE.K, ODE.n), gate);
  }

  /** A user gate for target {n} or {s, t} under a gateOptions choice: {gate} or {error}. */
  function makeUserGate(net, algEq, target, option) {
    var gate = { gid: 'U:' + (target.n != null ? target.n : target.s + '>' + target.t) };
    if (target.n != null) gate.n = target.n; else { gate.s = target.s; gate.t = target.t; }
    gate.e = option.e; gate.on = option.on; gate.open = option.open; gate.closed = option.closed;
    gate.source = 'user';
    if (!coveredEdges(net, algEq, gate).length) {
      return { error: target.n != null ? target.n + ' has no connections in the model to gate'
                                       : target.s + ' → ' + target.t + ' is not a connection in the model' };
    }
    return { gate: gate };
  }

  /** User gates read back from storage, keeping only those that still fit this network. */
  function sanitiseUserGates(stored, net, algEq, conditions) {
    if (!Array.isArray(stored)) return [];
    var ids = {};
    net.nodes.forEach(function (nd) { ids[nd.id] = true; });
    function isLevel(e, v) {
      return typeof v === 'number' && presetsOf(conditions && conditions[e]).some(function (p) {
        return Math.abs(p.value - v) < 1e-9;
      });
    }
    return stored.filter(function (g) {
      if (!g || typeof g !== 'object' || typeof g.gid !== 'string') return false;
      if (!conditions || !conditions[g.e]) return false;
      if (!isLevel(g.e, g.open) || !isLevel(g.e, g.closed) || Math.abs(g.open - g.closed) < 1e-9) return false;
      if (g.n != null ? !ids[g.n] : !(ids[g.s] && ids[g.t])) return false;
      return coveredEdges(net, algEq, g).length > 0;
    }).map(function (g) {
      var out = { gid: g.gid };
      if (g.n != null) out.n = g.n; else { out.s = g.s; out.t = g.t; }
      out.e = g.e; out.on = g.on; out.open = g.open; out.closed = g.closed; out.source = 'user';
      return out;
    });
  }

  /** Which named combination the current conditions are: its index, 'wt' (all wild type) or 'custom'. */
  function matchScenario(values, scenarios) {
    var set = {}, e, n = 0;
    for (e in values || {}) if (Math.abs(values[e] - 1) > 1e-9) { set[e] = values[e]; n++; }
    if (!n) return 'wt';
    for (var i = 0; i < (scenarios || []).length; i++) {
      var sv = scenarios[i].values, m = 0, same = true;
      for (e in sv) { m++; if (set[e] == null || Math.abs(set[e] - sv[e]) > 1e-9) { same = false; break; } }
      if (same && m === n) return i;
    }
    return 'custom';
  }

  /** "short day, high nitrogen" for the non-wild-type conditions set; "" when none. */
  function describeConditions(values, conditions) {
    var parts = [];
    for (var e in values || {}) {
      var v = values[e];
      if (Math.abs(v - 1) < 1e-9) continue;
      var hit = presetsOf(conditions && conditions[e]).filter(function (p) { return Math.abs(p.value - v) < 1e-9; })[0];
      parts.push(hit ? String(hit.name).toLowerCase() : e + ' ×' + v);
    }
    return parts.join(', ');
  }

  // ---- shared finalisation for fold-ratio methods (algebraic, ode) --------

  function finishRatio(method, net, pert, base, baselineLabel, threshold) {
    var phenotype = phenotypeNode(net);
    var phenotypeValue = phenotype ? (pert.values[phenotype] != null ? pert.values[phenotype] : 0) : 0;
    var wtPhenotypeValue = phenotype ? (base.values[phenotype] != null ? base.values[phenotype] : 0) : 0;
    var ratio = wtPhenotypeValue !== 0 ? phenotypeValue / wtPhenotypeValue : phenotypeValue > 0 ? Infinity : 1;
    return {
      method: method, iterations: pert.trace, baselineIterations: base.trace,
      wtValues: base.values, baselineLabel: baselineLabel, phenotype: phenotype,
      phenotypeValue: phenotypeValue, wtPhenotypeValue: wtPhenotypeValue, ratio: ratio,
      predictedDirection: classifyDirection(ratio, threshold),
      converged: pert.converged, convergedAt: pert.convergedAt,
    };
  }

  function copy(o) {
    var out = {};
    for (var k in o) out[k] = o[k];
    return out;
  }

  // ---- dispatcher ---------------------------------------------------------

  function runSimulation(method, inputs) {
    var net = inputs.net, pert = inputs.perturbation;
    var base = inputs.baseline, label = inputs.baselineLabel, params = inputs.params;
    switch (method) {
      case 'rwr': return runRWR(net, pert, base, label, params);
      case 'loglinear': return runLogLinear(net, inputs.algEq || null, pert, base, label, params,
                                            { gates: inputs.gates, ignoreGates: inputs.ignoreGates });
      case 'ode': return runODE(net, inputs.algEq || null, pert, base, label, params);
      case 'algebraic':
      default: return runAlgebraic(net, inputs.algEq || null, pert, base, label);
    }
  }

  global.FLASHPSIM = {
    runSimulation: runSimulation,
    runAlgebraic: runAlgebraic,
    runRWR: runRWR,
    runODE: runODE,
    runLogLinear: runLogLinear,
    envValue: envValue,
    openness: openness,
    gateScales: gateScales,
    environmentNodes: environmentNodes,
    gateOptions: gateOptions,
    coveredEdges: coveredEdges,
    makeUserGate: makeUserGate,
    sanitiseUserGates: sanitiseUserGates,
    describeConditions: describeConditions,
    matchScenario: matchScenario,
    perturbableNodes: perturbableNodes,
    phenotypeNode: phenotypeNode,
    buildEquations: buildEquations,
    classifyDirection: classifyDirection,
    DIRECTION_THRESHOLD: DIRECTION_THRESHOLD,
    METHOD_LABELS: METHOD_LABELS,
    MODIFIERS: MODIFIERS,
    MODIFIER_LABELS: MODIFIER_LABELS,
    EMPTY_PERTURBATION: EMPTY,
  };
})(typeof window !== 'undefined' ? window : this);
