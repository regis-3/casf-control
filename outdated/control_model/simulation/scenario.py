from __future__ import annotations

import difflib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from ..execution import Pipeline
from ..model.format import load_json_document


@dataclass
class ScenarioTrace:
    records: list[dict[str, Any]] = field(default_factory=list)
    failures: list[dict[str, Any]] = field(default_factory=list)


def finite_number(value: Any, label: str, allow_string: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str) if allow_string else (int, float)):
        raise ValueError(f"{label} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number")
    return number


def _choices(name: str, choices: Sequence[str]) -> str:
    close = difflib.get_close_matches(name, choices, n=1)
    if close:
        return f"; did you mean {close[0]!r}?"
    return f"; choose from {', '.join(sorted(choices))}" if choices else ""


def parse_scenario(path: Path, pipe: Pipeline) -> tuple[list[dict[str, Any]], list[str]]:
    try:
        raw = load_json_document(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"Scenario file '{path}': {exc}") from exc
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] != 1:
        raise ValueError(f"Scenario '{path}' must be an object with version 1")
    extra = raw.keys() - {"version", "schema", "steps", "observe"}
    if extra:
        raise ValueError(f"Scenario '{path}' has unknown fields: {sorted(extra)}")
    if "schema" in raw and raw["schema"] != pipe.schema_id:
        raise ValueError(f"Scenario schema {raw['schema']!r} differs from {pipe.schema_id!r}")
    steps = raw.get("steps")
    observe = raw.get("observe", [])
    if not isinstance(steps, list) or not steps:
        raise ValueError("Scenario steps must be a non-empty array")
    if not isinstance(observe, list) or any(not isinstance(name, str) for name in observe):
        raise ValueError("Scenario observe must be an array of signal paths")
    for name in observe:
        try:
            pipe.resolve_slot(name)
        except KeyError as exc:
            raise ValueError(f"Scenario '{path}': Unknown observed signal {name!r}; "
                             "use inspect to list model signals") from exc

    checked: list[dict[str, Any]] = []
    config_check = Pipeline(pipe.plan)
    previous_time = -math.inf
    for number, step in enumerate(steps):
        label = f"{path}: step[{number}]"
        if not isinstance(step, dict):
            raise ValueError(f"{label} must be an object")
        is_config = "config" in step
        allowed = ({"config", "time", "expect"} if is_config else
                   {"domain", "inputs", "dt", "time", "expect"})
        extra = step.keys() - allowed
        if extra:
            raise ValueError(f"{label} has unknown fields: {sorted(extra)}")
        if is_config:
            config = step["config"]
            if not isinstance(config, dict) or not config:
                raise ValueError(f"{label}.config must be a non-empty object of parameter paths and numbers")
            try:
                config_check.apply_config(config)
            except ValueError as exc:
                raise ValueError(f"{label}.config: {exc}") from exc
            domain, clean, dt = None, {}, None
        else:
            config = None
            domain = step.get("domain")
            if not isinstance(domain, str) or domain not in pipe.indices:
                raise ValueError(f"{label} has unknown domain {domain!r}"
                                 f"{_choices(str(domain), list(pipe.indices))}")
            inputs = step.get("inputs", {})
            if not isinstance(inputs, dict) or any(not isinstance(name, str) for name in inputs):
                raise ValueError(f"{label}.inputs must be an object of port names and numbers")
            unknown = inputs.keys() - pipe.indices[domain].in_ports.keys()
            if unknown:
                name = sorted(unknown)[0]
                raise ValueError(f"{label} has unknown inputs for {domain}: {name!r}"
                                 f"{_choices(name, list(pipe.indices[domain].in_ports))}")
            clean = {name: finite_number(value, f"{label}.inputs.{name}")
                     for name, value in inputs.items()}
            dt = finite_number(step["dt"], f"{label}.dt") if "dt" in step else None
        time = finite_number(step["time"], f"{label}.time") if "time" in step else None
        raw_expect = step.get("expect", {})
        if not isinstance(raw_expect, dict) or any(not isinstance(name, str) for name in raw_expect):
            raise ValueError(f"{label}.expect must map signal paths to expected values")
        expectations = {}
        for path, item in raw_expect.items():
            try:
                pipe.resolve_slot(path)
            except KeyError as exc:
                raise ValueError(f"{label} has unknown expected signal {path!r}; "
                                 "use inspect to list model signals") from exc
            if isinstance(item, dict):
                extra_fields = item.keys() - {"value", "abs_tol", "rel_tol"}
                if extra_fields or "value" not in item:
                    raise ValueError(f"{label}.expect.{path} requires value and optional abs_tol/rel_tol")
                expected = finite_number(item["value"], f"{label}.expect.{path}.value")
                abs_tol = finite_number(item.get("abs_tol", 0.0), f"{label}.expect.{path}.abs_tol")
                rel_tol = finite_number(item.get("rel_tol", 0.0), f"{label}.expect.{path}.rel_tol")
            else:
                expected = finite_number(item, f"{label}.expect.{path}")
                abs_tol = rel_tol = 0.0
            if abs_tol < 0 or rel_tol < 0:
                raise ValueError(f"{label}.expect.{path} tolerances must be nonnegative")
            expectations[path] = {"value": expected, "abs_tol": abs_tol, "rel_tol": rel_tol}
        if time is not None:
            if time < previous_time:
                raise ValueError(f"{label}.time is earlier than the previous time")
            previous_time = time
        checked.append({"domain": domain, "inputs": clean, "dt": dt, "time": time,
                        "config": config, "expect": expectations})
    return checked, observe


def execute_scenario_step(pipe: Pipeline, number: int, step: dict[str, Any],
                          observe: list[str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    failures: list[dict[str, Any]] = []
    if step["config"] is not None:
        pipe.apply_config(step["config"])
        record: dict[str, Any] = {"step": number, "action": "config",
                                  "config": step["config"],
                                  "observed": {name: pipe.probe(name) for name in observe}}
    else:
        index = pipe.indices[step["domain"]]
        effective_dt = (index.spec.clamp_dt(step["dt"]) if index.spec else
                        (step["dt"] if step["dt"] is not None else 0.0))
        outputs = pipe.step(index=step["domain"], dt=step["dt"], inputs=step["inputs"])
        record = {"step": number, "domain": step["domain"], "dt": effective_dt,
                  "inputs": step["inputs"], "outputs": outputs,
                  "observed": {name: pipe.probe(name) for name in observe}}
    if step["time"] is not None:
        record["time"] = step["time"]
    if step["expect"]:
        checks = {}
        for path, expected in step["expect"].items():
            actual = pipe.probe(path)
            passed = math.isclose(actual, expected["value"],
                                  abs_tol=expected["abs_tol"], rel_tol=expected["rel_tol"])
            checks[path] = {"actual": actual, "expected": expected["value"],
                            "abs_tol": expected["abs_tol"], "rel_tol": expected["rel_tol"],
                            "pass": passed}
            if not passed:
                failures.append({"step": number, "domain": step["domain"] or "config",
                                 "signal": path, **checks[path]})
        record["checks"] = checks
    return record, failures


def run_scenario_steps(pipe: Pipeline, path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    steps, observe = parse_scenario(path, pipe)
    records: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for number, step in enumerate(steps):
        record, step_failures = execute_scenario_step(pipe, number, step, observe)
        records.append(record)
        failures.extend(step_failures)
    return records, failures
