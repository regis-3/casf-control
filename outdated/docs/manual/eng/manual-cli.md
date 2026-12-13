# Command line interface

[Manual index](manual.md) · [Українською](../ua/manual-cli.ua.md)

## 16. CLI: from schema to result

From the repository root, use `PYTHONPATH=src python3 -m control_model` without installing the package. Optionally run `python3 -m pip install -e .` to expose the equivalent `control-model` command. The commands below use this shorter form. `--schemas` searches JSON schema directories recursively; `../../../outdated/config` holds scenarios and is not a schema directory.

```mermaid
flowchart LR
    Schema[JSON schemas] --> V[validate and inspect]
    Schema --> R[run]
    Scenario[Scenario: ticks, config, expect] --> R
    R --> T[JSON Lines or table report]
    R --> M[Run manifest]
    M --> P[replay: SHA-256 check and rerun]
    Schema --> C[export-c: C tables]
```

```bash
control-model validate ThermalSil --schemas config/library config/examples/thermal
control-model inspect ThermalControllerFirmware --schemas config/library config/examples/thermal
control-model export-c ThermalControllerFirmware --schemas config/library config/examples/thermal --out build/thermal_controller --symbol thermal_controller
```

Each command compiles the schema independently. `validate` returns a JSON summary of domains, operators, slots, states, and CDC. `inspect` shows operator order, ports, slots, initial parameters, and CDC. `export-c` writes `{symbol}_pipeline.c/.h`; operator implementations stay in `../../../outdated/c_runtime`. Use `--set controller.loop.pid.kp=1.25` for an initial parameter override; `--unit` supports compiler cut tests.

### Scenario and expectations

`run` executes `steps` in array order. [thermal_quick.json](../../../config/scenarios/thermal_quick.json) is a working example. Shortened fragment:

```json
{
  "version": 1,
  "schema": "ThermalSil",
  "observe": ["out.heater", "out.temperature"],
  "steps": [
    {"time": 0.0, "domain": "command_irq", "inputs": {"setpoint": 26.0},
     "expect": {"out.target": 26.0}},
    {"time": 0.0, "domain": "control_10hz",
     "expect": {"out.heater": {"value": 1.0, "abs_tol": 0.001}}}
  ]
}
```

`expect` optionally maps a signal path to its expected value **after the tick**. A number requests exact comparison. An object `{"value": ..., "abs_tol": ..., "rel_tol": ...}` sets Python `math.isclose` tolerances; omitted tolerances are zero. Values must be finite and tolerances nonnegative. `observe` records signals; `expect` also checks them and adds `actual`, `expected`, tolerances, and `pass` to JSON Lines.

`time` is a result label checked for nondecreasing order, **not a scheduler**. Set `dt` on a step or use the schema default; output includes effective `dt`. List each required domain call explicitly. See `../../../outdated/examples` for a scheduled multi-rate SIL run.

### Trajectory and report

```bash
mkdir -p build
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --format table
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --output build/trajectory.jsonl --report build/trajectory.txt
```

Default stdout is **JSON Lines**, one record per tick with step number, domain, effective `dt`, inputs, outputs, observed signals, and optional `time` and `checks`. `--format table` prints `step`, `time`, `domain`, `dt`, `signals`, and `check` columns and a check summary. `--report` saves that table regardless of stdout format, including expected and actual values for failures. `--output` saves the selected format. Output parent directories must already exist.

Exit codes: `0` success, `1` failed expectations after a complete scenario, `2` schema, scenario, or file error. With code `1`, the full trajectory remains available and failure details also go to stderr. Invalid expectation paths and tolerances are rejected before output begins.

### Save parameters and replay

```bash
control-model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --set controller.loop.pid.kp=1.25 --output build/trajectory.jsonl --report build/trajectory.txt --save-run build/run.json
control-model replay build/run.json --format table
```

`--save-run` writes a version 1 manifest with the schema, schema directories, target `unit`, initial parameter overrides, scenario, output format, and SHA-256 hashes of all schema JSON files and the scenario. Paths are absolute, so replay targets the same filesystem layout. `replay` verifies hashes **before** compilation and execution; changed inputs fail with code `2`. Its `--format`, `--output`, and `--report` change only output presentation. Results and manifests cannot overwrite schemas, scenarios, or the replay manifest.

### Version 1 scenario contract

A scenario is a **separate** JSON file with required `"version": 1` and a nonempty `steps` array. `schema` is optional, but if present it must match the compiled schema ID. `observe` optionally lists signal paths. A tick step requires `domain` and may set `inputs` (domain port names to finite numbers), `dt`, `time`, and `expect`. A separate reconfiguration step requires nonempty `config`, may set `time` and `expect`, and has no `domain`, `inputs`, or `dt`. Time must be nondecreasing and is only a label. `expect` accepts numbers or `{value, abs_tol, rel_tol}` objects; tolerances are nonnegative. Extra fields, duplicate JSON keys, and unknown paths fail. Current output is JSON Lines with the fields described above; the run manifest has its own `kind: control_model_run` and `version: 1`.

CLI errors on stderr identify the file, `step[N]`, and the problematic field or port. For similar domain and input port names, it suggests the correct spelling; use `inspect` to list available signals and ports. Exit codes remain `0`, `1`, and `2` as described above.

### Reconfigure between ticks in SIL

A separate `{"config": {"parameter.path": number}}` step changes live parameters **after the previous tick and before the next**. Array order sets the event order; `time` only labels it. The step may check a parameter through `expect`. It does not call a domain, change integrator state, or have `dt`. Its JSON Lines record contains `action: "config"`, `config`, `observed`, and optional `time` and `checks`; the table shows `config` in the domain column and `-` for `dt`. The `step` number counts **all** events, including reconfiguration.

```json
{"time": 0.1, "config": {"controller.loop.pid.kp": 0.4,
                          "controller.loop.pid.ki": 0.0},
 "expect": {"controller.loop.pid.kp": 0.4}}
```

Before execution, CLI checks every `config` step with the same rules as `Pipeline.apply_config()`: known path, finite number, C `float` range, and operator bounds. An error exits with code `2`, identifies the file and `step[N]`, and produces no partial trajectory. `--set` defines an **initial** value at compilation; `config` changes it **during the scenario**. `--save-run` and `replay` include these events in the scenario SHA-256 check.

The full [reconfiguration example](../../../config/scenarios/thermal_reconfigure.json) uses `ThermalSil`: the first controller tick gives `heater ≈ 0.912`; a separate config step changes `kp` and `ki`; the next tick gives `heater ≈ 0.412`.

```bash
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_reconfigure.json --format table
```

This is a **host SIL test scenario**, not a configuration loader for STM32. A loader would be separate board code that reads data from flash, a network, or another source and calls the C API. No such loader is included.

### Check a new model without editing code

From the repository root, without installing the package:

```bash
PYTHONPATH=src python3 -m control_model validate EnergyMeter --schemas config/examples/energy
PYTHONPATH=src python3 -m control_model inspect EnergyMeter --schemas config/examples/energy
PYTHONPATH=src python3 -m control_model run EnergyMeter --schemas config/examples/energy --scenario config/scenarios/energy_meter_quick.json --format table
mkdir -p build/energy
PYTHONPATH=src python3 -m control_model export-c EnergyMeter --schemas config/examples/energy --out build/energy --symbol energy_meter
```

The [schema](../../../config/examples/energy/energy_meter.json) should produce 2 operators, 1 state, and the `sample_10hz` domain. The [scenario](../../../config/scenarios/energy_meter_quick.json) should report `Checks: 5/5 passed`. Changing the input name to `powr_w` produces a file and step location plus a `power_w` suggestion. For another model, copy the schema and scenario structure, change ID, domains, nodes, and links, then run these four commands with the new paths.
