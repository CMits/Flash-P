"""Compact live telemetry from actual native simulation and sensitivity operations."""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path


class ValidationProgress:
    def __init__(self, directory, method):
        self.path = Path(directory) / "validation_progress.jsonl"
        self.method = method
        self.enabled = os.environ.get("FLASHP_VALIDATION_PROGRESS") == "1"
        self.completed = 0
        self.total = 0

    def emit(self, event, **fields):
        if not self.enabled:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row = {"method": self.method, "event": event,
               "at": datetime.now(timezone.utc).isoformat(), **fields}
        def finite(value):
            if isinstance(value,float) and not math.isfinite(value):
                return None
            if isinstance(value,dict):
                return {key:finite(item) for key,item in value.items()}
            if isinstance(value,list):
                return [finite(item) for item in value]
            return value
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(finite(row), ensure_ascii=False, allow_nan=False) + "\n")

    def begin(self, phase, total, **fields):
        self.total = total
        self.completed = 0
        self.emit("phase", phase=phase, total=total, **fields)

    def result(self, result, test):
        if not self.enabled:
            return
        from validation_common import format_detailed_result, simulation_states
        self.completed += 1
        path_states=[{"node":node,"reference":(result.steady_state_reference or {}).get(node),
                      "intervention":(result.steady_state_perturbed or {}).get(node)}
                     for node in (result.path or [])]
        reference, intervention = simulation_states(test)
        self.emit("result", completed=self.completed, total=self.total,
                  result={**format_detailed_result(result),"path_states":path_states,
                          "reference_settings":{"modifiers":reference[0],"supply":reference[1]},
                          "intervention_settings":{"modifiers":intervention[0],"supply":intervention[1]}})

    def sweep(self, parameters, selection, valid=True):
        self.completed += 1
        self.emit("sweep", completed=self.completed, total=self.total,
                  parameters=parameters, selection_fit=selection, valid=valid)
