from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Sequence

from .compiler import GraphCompilationError, SchemaCompiler
from .execution import Pipeline
from .simulation.scenario import finite_number, run_scenario_steps


def _schema_dirs(roots: list[Path]) -> list[Path]:
    directories: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            raise ValueError(f"Schema directory does not exist: {root}")
        directories.update(path.parent for path in root.rglob("*.json"))
    if not directories:
        raise ValueError("No JSON schemas found in --schemas directories")
    return sorted(directories)


def _overrides(values: list[str]) -> dict[str, float]:
    result: dict[str, float] = {}
    for item in values:
        name, separator, raw = item.partition("=")
        if not separator or not name or name in result:
            raise ValueError(f"Invalid or duplicate --set value: {item!r}; expected PATH=NUMBER")
        result[name] = finite_number(raw, f"--set {name}", allow_string=True)
    return result


def _summary(pipe: Pipeline) -> dict[str, Any]:
    layout = pipe.cdc_static_layout()
    return {
        "schema": pipe.schema_id,
        "unit": pipe.unit,
        "domains": list(pipe.indices),
        "rows": len(pipe.table),
        "pool_size": pipe.plan.pool_size,
        "next_state_count": sum(len(row.state_slots) for row in pipe.table),
        "cdc_channels": layout["channel_count"],
        "boundary_cdc_channels": len(pipe.plan.boundary_cdc),
        "fifo_size": layout["fifo_size"],
    }


def _inspect(pipe: Pipeline) -> dict[str, Any]:
    result = _summary(pipe)
    result["domain_details"] = [
        {
            "name": name,
            "mode": index.spec.mode if index.spec else "periodic",
            "dt": index.spec.dt if index.spec else None,
            "min_dt": index.spec.min_dt if index.spec else 0.0,
            "max_dt": index.spec.max_dt if index.spec else 0.1,
            "inputs": dict(index.in_ports),
            "outputs": dict(index.out_ports),
            "rows": list(index.row_indices),
        }
        for name, index in pipe.indices.items()
    ]
    result["operators"] = [
        {"path": row.path, "type": row.op_type, "domain": row.domain,
         "inputs": list(row.in_slots), "outputs": list(row.out_slots),
         "config": list(row.cfg_slots), "state": list(row.state_slots),
         "state_details": {
             name.rsplit(".", 1)[-1]: {"slot": slot,
                                        "initial": pipe.plan.init_values.get(slot, 0.0)}
             for name, slot in pipe.plan.state_slot_names.items()
             if name.startswith(f"{row.path}.") and slot in row.state_slots
         }}
        for row in pipe.table
    ]
    result["initial_config"] = pipe.get_config()
    result["signal_paths"] = sorted(set(pipe.plan.slot_names) |
                                    set(pipe.plan.state_slot_names) |
                                    set(pipe.plan.cfg_slot_names))
    result["top_outputs"] = dict(pipe.plan.top_out_ports)
    result["cdc"] = [
        {"mode": link.mode, "source_slot": link.src_slot, "target_slot": link.dst_slot,
         "producer_domain": link.producer_domain, "consumer_domain": link.consumer_domain,
         "init": link.init, "capacity": link.capacity}
        for link in pipe.plan.cdc_links
    ]
    result["boundary_cdc"] = [
        {"direction": link.direction, "port": link.port,
         "source": link.source, "destination": link.destination,
         "producer_domain": link.producer_domain,
         "consumer_domain": link.consumer_domain,
         "mode": link.mode, "init": link.init, "capacity": link.capacity}
        for link in pipe.plan.boundary_cdc
    ]
    return result


def _table(records: list[dict[str, Any]], failures: list[dict[str, Any]]) -> str:
    headings = ("step", "time", "domain", "dt", "signals", "check")
    rows = []
    for record in records:
        values = ({**record["config"], **record["observed"]} if record.get("action") == "config"
                  else record["observed"] or record["outputs"])
        signals = ", ".join(f"{name}={value:.6g}" for name, value in values.items()) or "-"
        checks = record.get("checks", {})
        status = "FAIL" if any(not item["pass"] for item in checks.values()) else ("PASS" if checks else "-")
        rows.append((str(record["step"]), f"{record['time']:.6g}" if "time" in record else "-",
                     record.get("domain", "config"),
                     f"{record['dt']:.6g}" if "dt" in record else "-", signals, status))
    widths = [max(len(headings[i]), *(len(row[i]) for row in rows)) for i in range(len(headings))]
    line = "  ".join(headings[i].ljust(widths[i]) for i in range(len(headings)))
    divider = "  ".join("-" * width for width in widths)
    body = ["  ".join(row[i].ljust(widths[i]) for i in range(len(headings))) for row in rows]
    checks_count = sum(len(record.get("checks", {})) for record in records)
    result = f"Steps: {len(records)} | Checks: {checks_count - len(failures)}/{checks_count} passed | Result: {'FAIL' if failures else 'PASS'}"
    details = [f"  step[{item['step']}] {item['domain']} {item['signal']}: "
               f"expected {item['expected']:.9g}, actual {item['actual']:.9g} "
               f"(abs_tol={item['abs_tol']:.9g}, rel_tol={item['rel_tol']:.9g})"
               for item in failures]
    return "\n".join((line, divider, *body, result,
                       *(("Failures:", *details) if details else ()), ""))


def _file_digests(roots: list[Path], scenario: Path) -> dict[str, str]:
    paths = {path.resolve() for root in roots for path in root.rglob("*.json")}
    paths.add(scenario.resolve())
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(paths)}


def _run_config(schema: str, roots: list[Path], unit: str | None,
                overrides: dict[str, float], scenario: Path, output_format: str) -> dict[str, Any]:
    return {
        "kind": "control_model_run",
        "version": 1,
        "schema": schema,
        "schema_dirs": [str(root.resolve()) for root in roots],
        "unit": unit,
        "overrides": overrides,
        "scenario": str(scenario.resolve()),
        "format": output_format,
        "sha256": _file_digests(roots, scenario),
    }


def _load_run_config(path: Path) -> dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("kind") != "control_model_run" or type(raw.get("version")) is not int or raw["version"] != 1:
        raise ValueError("Run manifest must have kind control_model_run and version 1")
    try:
        schema = raw["schema"]
        roots = raw["schema_dirs"]
        unit = raw["unit"]
        overrides = raw["overrides"]
        scenario = raw["scenario"]
        output_format = raw["format"]
        digests = raw["sha256"]
    except KeyError as exc:
        raise ValueError(f"Run manifest is missing {exc.args[0]!r}") from exc
    if (not isinstance(schema, str) or not schema or not isinstance(roots, list) or not roots or
        any(not isinstance(root, str) for root in roots) or
        (unit is not None and not isinstance(unit, str)) or
        not isinstance(overrides, dict) or any(not isinstance(name, str) for name in overrides) or
        not isinstance(scenario, str) or output_format not in ("jsonl", "table") or
        not isinstance(digests, dict) or
        any(not isinstance(name, str) or not isinstance(value, str) for name, value in digests.items())):
        raise ValueError("Run manifest has invalid field types")
    clean_overrides = {name: finite_number(value, f"manifest override {name}")
                       for name, value in overrides.items()}
    root_paths = [Path(root) for root in roots]
    current = _file_digests(root_paths, Path(scenario))
    if current != digests:
        changed = sorted(name for name in current.keys() | digests.keys()
                         if current.get(name) != digests.get(name))
        raise ValueError(f"Run inputs changed since manifest creation: {changed}")
    return {"schema": schema, "roots": root_paths, "unit": unit,
            "overrides": clean_overrides, "scenario": Path(scenario), "format": output_format}


def _check_output_paths(paths: list[Path | None], scenario: Path, roots: list[Path],
                        manifest: Path | None = None) -> None:
    destinations = [path.resolve() for path in paths if path is not None]
    if len(destinations) != len(set(destinations)):
        raise ValueError("Output, report, and run manifest paths must differ")
    source_files = {path.resolve() for root in roots for path in root.rglob("*.json")}
    if any(path == scenario.resolve() or path in source_files or
           (manifest is not None and path == manifest.resolve()) for path in destinations):
        raise ValueError("Output paths must not overwrite a schema, scenario, or replay manifest")
    for path in paths:
        if path is not None and path.suffix == ".json" and any(root.resolve() in path.resolve().parents for root in roots):
            raise ValueError("Do not save a run manifest inside a schema directory")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="control-model", description="Validate, inspect, run, replay, and export control models")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("validate", "inspect", "run", "export-c"):
        command = commands.add_parser(name)
        command.add_argument("schema", help="root schema ID")
        command.add_argument("--schemas", nargs="+", action="extend", type=Path, required=True,
                             metavar="DIR", help="schema directory or tree; repeat as needed")
        command.add_argument("--unit", help="compile only this unit, mainly for compiler checks")
        command.add_argument("--set", dest="overrides", action="append", default=[],
                             metavar="PATH=NUMBER", help="override an initial operator parameter")
        if name == "run":
            command.add_argument("--scenario", type=Path, required=True, help="version 1 JSON step sequence")
            command.add_argument("--save-run", type=Path, help="save a versioned replay manifest")
            command.add_argument("--output", type=Path, help="write the selected output format to a file")
            command.add_argument("--report", type=Path, help="also write a readable table to a file")
            command.add_argument("--format", choices=("jsonl", "table"), default="jsonl")
        if name == "export-c":
            command.add_argument("--out", type=Path, required=True, help="output directory")
            command.add_argument("--symbol", default="cs_model", help="C symbol prefix")
    replay = commands.add_parser("replay", help="run a saved manifest after checking source hashes")
    replay.add_argument("manifest", type=Path)
    replay.add_argument("--output", type=Path, help="write the selected output format to a file")
    replay.add_argument("--report", type=Path, help="also write a readable table to a file")
    replay.add_argument("--format", choices=("jsonl", "table"), help="override the saved output format")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "replay":
            saved = _load_run_config(args.manifest)
            schema, roots, unit = saved["schema"], saved["roots"], saved["unit"]
            overrides, scenario = saved["overrides"], saved["scenario"]
            output_format = args.format or saved["format"]
        else:
            schema, roots, unit = args.schema, args.schemas, args.unit
            overrides = _overrides(args.overrides)
            scenario = args.scenario if args.command == "run" else None
            output_format = args.format if args.command == "run" else None
        compiler = SchemaCompiler(_schema_dirs(roots))
        pipe = compiler.compile(schema, param_overrides=overrides, target_unit=unit)
        if args.command == "validate":
            print(json.dumps({"ok": True, **_summary(pipe)}, ensure_ascii=False, allow_nan=False))
        elif args.command == "inspect":
            print(json.dumps(_inspect(pipe), ensure_ascii=False, indent=2, allow_nan=False))
        elif args.command in ("run", "replay"):
            assert scenario is not None and output_format is not None
            _check_output_paths([args.output, args.report,
                                 args.save_run if args.command == "run" else None], scenario, roots,
                                args.manifest if args.command == "replay" else None)
            records, failures = run_scenario_steps(pipe, scenario)
            report = _table(records, failures)
            output = (report if output_format == "table" else
                      "".join(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n"
                              for record in records))
            if args.output:
                args.output.write_text(output, encoding="utf-8")
            else:
                sys.stdout.write(output)
            if args.report:
                args.report.write_text(report, encoding="utf-8")
            if args.command == "run" and args.save_run:
                args.save_run.write_text(json.dumps(
                    _run_config(schema, roots, unit, overrides, scenario, output_format),
                    ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
            if failures:
                for item in failures:
                    print(f"step[{item['step']}] {item['domain']} {item['signal']}: "
                          f"expected {item['expected']:.9g}, actual {item['actual']:.9g} "
                          f"(abs_tol={item['abs_tol']:.9g}, rel_tol={item['rel_tol']:.9g})",
                          file=sys.stderr)
                return 1
        elif args.command == "export-c":
            header, source = pipe.export_c(args.out, symbol=args.symbol)
            print(json.dumps({"ok": True, **_summary(pipe), "header": str(header),
                              "source": str(source)}, ensure_ascii=False, allow_nan=False))
    except (GraphCompilationError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"control-model: {exc}", file=sys.stderr)
        return 2
    return 0
