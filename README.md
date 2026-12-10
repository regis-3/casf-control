# casf-control

`CASF` is the wider project name. This repository contains `control_model`, the component that describes functional control models, compiles deterministic execution plans, and runs them in Python or C on STM32. C operator implementations are static; generation writes only the tables and storage for a particular model.

[Українська версія](README.ua.md) · [English manual](docs/manual.md) · [Український мануал](docs/manual.ua.md)

## Project layout

| Path | Responsibility |
| --- | --- |
| `src/control_model/model/` | Nodes, links, domains, and parameters |
| `src/control_model/compiler/` | Schema validation, flattening, boundary slicing, and C table generation |
| `src/control_model/execution/` | Immutable `CompiledPlan`, mutable `ExecutionState`, Python operators, CDC, and runners |
| `c_runtime/` | Shared C operators, CDC, and static-plan executor |
| `src/control_model/simulation/` | Generic scheduler, events, recording, and telemetry |
| `config/library/` | Reusable controller, plant, and sensor schemas |
| `config/examples/thermal/` | Active thermal chamber SIL example |
| `tests/` | Semantics and Python/C parity checks |
| `outdated/` | Historical code for a separate migration audit |

The [specification](docs/specification.md) records requirements and limits. The [migration audit](docs/migration-audit.ua.md) tracks historical code that still needs review.

## Run

From the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 src/examples/demo.py
PYTHONPATH=src python3 src/examples/demo.py --export-c /tmp/thermal-generated
```

Historical gimbal configurations are kept separately in local `config/local/gimbal/`, which Git ignores.
