# casf-control

Build functional control models in Python, run them one domain at a time, and export them for C. The same ThermalSil trajectory is tested in Python, generated C, and C loaded from a binary schema.

[Українська версія](README.ua.md) · [User guide (Ukrainian)](docs/user-guide.ua.md) · [Developer guide (Ukrainian)](docs/developer-guide.ua.md) · [Specification](docs/specification.md)

## Run PID → Gain

From the repository root, run `python3 -m pip install -e .` once to install the package and its dependencies.

```python
from control_model import ExecutionSession, Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = ExecutionSession(model)

assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
session.export_c("build/pid_gain", "control")
```

`Pipeline` owns its nodes and links. `compile_pipeline()` resolves domains and signal slots and returns an `ExecutionTable`. `ExecutionSession` compiles the model when it starts and provides named signals, events, and checkpoints. For loading a schema into static firmware storage, use `export_node_schema()`. [JSON and binary schema examples](docs/model-serialization.ua.md).

## Project layout

| Path | Contents |
| --- | --- |
| `src/control_model/models/` | Data structures for schemas, signals, build context, operator state, execution tables, and C export |
| `loader.py`, `builder.py`, `export.py` | JSON discovery, tree construction, and graph export |
| `src/control_model/` | Planning, table execution, CDC, and deployment slices |
| `src/control_model/compiler/` | C code generation, Jinja templates, and binary schemas |
| `c_runtime/` | Portable C execution and schema loading |
| `config/` | Example models and reusable library blocks |
| `tests/` | Runtime checks and Python/C trajectory tests |

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

[Current TODO](docs/TODO.ua.md) · [Previous implementation and manuals](outdated/docs/)
