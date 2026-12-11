# casf-control

`CASF` is the wider project name. This repository develops `control_model` as a **working tool for functional control models**: describe and validate a graph, run and inspect it in Python, compare its behavior with C, and export a static C representation. STM32 is one possible consumer of that export. C operator implementations are static; generation writes only the tables and storage for a particular model.

```mermaid
flowchart LR
    A[JSON schema] --> B[Validate and compile]
    B --> P[Immutable plan]
    P --> S[Python execution and simulation]
    P --> G[Export C tables]
    G --> C[Shared C executor]
    S --> T[Tests and trajectory comparison]
    C --> T
    C -. optional .-> H[Application or board]
```

[Українська версія](README.ua.md) · [English manual](docs/manual/eng/manual.md) · [Український мануал](docs/manual/ua/manual.ua.md)

## Project layout

| Path | Responsibility |
| --- | --- |
| `src/control_model/model/` | Nodes, links, domains, and parameters |
| `src/control_model/compiler/` | Schema validation, flattening, boundary slicing, and C table generation |
| `src/control_model/compiler/templates/` | Templates for the generated header and C plan wrapper |
| `src/control_model/cli.py` | Commands to validate, inspect, run a scenario, and export C |
| `src/control_model/execution/` | Immutable `CompiledPlan`, mutable `ExecutionState`, Python operators, CDC, and runners |
| `c_runtime/` | Shared C operators, CDC, and static-plan executor |
| `src/control_model/simulation/` | Generic scheduler, events, recording, and telemetry |
| `config/library/` | Reusable controller, plant, and sensor schemas |
| `config/examples/thermal/` | Full thermal SIL model and separate single-controller firmware schema |
| `config/examples/energy/` | Independent energy meter example used to check the configuration format and manual |
| `config/scenarios/` | Explicit JSON domain-step sequences for the CLI |
| `stm32cube/thermal_controller/` | Example board I/O wrapper and single-owner IRQ queue adapter for one generated C controller plan |
| `tests/` | Semantics and Python/C parity checks |
| `outdated/` | Historical ideas, schemas, and cases for selective reuse |

The [specification](docs/specification.md) records requirements and limits. The [migration audit](docs/migration-audit.ua.md) records historical ideas and cases worth reviewing; wholesale migration of the old project is not a goal of this tool.

## Run

From the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 src/examples/demo.py
PYTHONPATH=src python3 src/examples/demo.py --export-c /tmp/thermal-generated
```

CLI commands (also available as `control-model` after `python3 -m pip install -e .`):

```bash
PYTHONPATH=src python3 -m control_model validate ThermalSil --schemas config/library config/examples/thermal
PYTHONPATH=src python3 -m control_model inspect ThermalSil --schemas config/library config/examples/thermal
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json
PYTHONPATH=src python3 -m control_model run ThermalSil --schemas config/library config/examples/thermal --scenario config/scenarios/thermal_quick.json --format table
PYTHONPATH=src python3 -m control_model export-c ThermalControllerFirmware --schemas config/library config/examples/thermal --out build/thermal_controller --symbol thermal_controller
```

The [CLI manual part](docs/manual/eng/manual-cli.md) explains expectations, trajectory reports, and saved runs. The manual index links separate model, execution, integration, and CLI parts.

The [schema format](docs/manual/eng/manual-model.md) and [scenario format](docs/manual/eng/manual-cli.md) can be followed with `PYTHONPATH=src python3 -m control_model run EnergyMeter --schemas config/examples/energy --scenario config/scenarios/energy_meter_quick.json --format table`.

Historical gimbal configurations are kept separately in local `config/local/gimbal/`, which Git ignores.
