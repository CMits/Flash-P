/*
 * Node driver for the Studio solver tests (tests/test_studio_*.py).
 * usage: node sim_driver.js job.json   -> JSON on stdout
 * A job is either a simulation job {method, net, algEq, params, runs:[{perturbation, baseline}], gates, ignoreGates}
 * or a helper call {call: "<FLASHPSIM function>", args: [...]}.
 */
var fs = require('fs');
var path = require('path');
var SIM = require(path.join(__dirname, '..', '..', 'Agent', 'shared', 'visual', 'flashp-sim.js')).FLASHPSIM;
var job = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
var out;
if (job.call) {
  out = SIM[job.call].apply(null, job.args || []);
} else {
  out = job.runs.map(function (r) {
    var res = SIM.runSimulation(job.method || 'loglinear', {
      net: job.net, algEq: job.algEq, perturbation: r.perturbation, baseline: r.baseline,
      params: job.params, gates: job.gates, ignoreGates: job.ignoreGates,
    });
    var last = res.iterations[res.iterations.length - 1].values;
    return {
      final: last, first: res.iterations[0].values, ratio: res.ratio, direction: res.predictedDirection,
      converged: res.converged, steps: res.iterations.length, gates: res.gates || null, plain: res.plain || null,
      gatesChanged: !!res.gatesChanged,
    };
  });
}
process.stdout.write(JSON.stringify(out));
