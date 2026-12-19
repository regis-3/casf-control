# casf-control

Build typed functional-mathematical models of control systems, step them in
Python, and export execution tables for C. Use it for control operators,
multirate control pipelines, control tasks, stateful nodes, and host simulation
of embedded controllers.

This repository is the control-modeling domain of CASF. It is not the generic
CASF runtime, a hardware/transport layer, or an engineering plant-model
repository such as electrical, mechanical, or aerodynamic modeling.

[Українська](README.ua.md) · [User guide](docs/user-guide.md) · [Developer guide](docs/developer-guide.md) · [Documentation index](docs/README.md)

## Install

Install the Python package from the repository root. Use `-e .` for an editable development install.

```bash
python3 -m pip install .
```

## Run a model

```python
from casf_control import Gain

session = Gain("scale", k=2.0).start()
assert session.step({"in": 3.0}) == {"out": 6.0}
```

The same session API runs a model loaded from JSON or YAML. This JSON model computes a PID step and scales its output.

```python
from casf_control import Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = model.start()
assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
session.export_c("build/pid_gain", "control")
```

```mermaid
flowchart LR
    input(["in.error = 1.0"]) --> pid["PID · dt = 0.5 s"]
    pid -->|"1.25"| gain["Gain · k = 2"]
    gain --> output(["out.command = 2.5"])
```

Build and install the C headers and static archive under a local prefix. The command below links the same PID example to the installed runtime.

```bash
python3 examples/export_c.py
make install PREFIX="$PWD/build/install"
cc -std=c11 -I build/pid_gain -I build/install/include \
  examples/pid_gain_host.c build/pid_gain/control_pipeline.c \
  -L build/install/lib -lcasf_control -lm -o build/pid_gain/host
build/pid_gain/host
```

For exact build commands and the optional binary loader, see [C integration](docs/model-serialization.md#static-c).

## Examples in order

| Run from the repository root | What it shows |
| --- | --- |
| `python3 examples/gain.py` | Start and step one operator |
| `python3 examples/pid_gain.py` | Load JSON, make a checkpoint, and replay a tick |
| `python3 examples/fifo_domains.py` | Share one FIFO sample across consumers and run a domain slice |
| `python3 examples/temperature_sample.py` | Send an application-defined structured sample through ZOH |
| `python3 examples/thermal_sil.py` | Load a commented YAML model, tune its PID between ticks, and rewind |
| `python3 examples/export_c.py` | Generate a static table and `.csn`, then build either [C demo](docs/model-serialization.md#static-c) |
| [STM32 thermal adapter](examples/stm32_thermal/README.md) | Queue input pairs and step a generated controller with a PWM mock |

The library resolves links in a `Pipeline`, orders each domain's dependencies, and binds the result to instruction rows and signal slots. The host tests compare Python, generated C, and C loaded from a binary schema. [Follow one command through the table](docs/developer-guide.md#follow-a-command-through-fifo).

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
```

[Project TODO](docs/TODO.ua.md)
