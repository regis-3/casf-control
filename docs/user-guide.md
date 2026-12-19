# casf_control user guide

[Українська версія](user-guide.ua.md) · [Developer guide](developer-guide.md) · [Model and C formats](model-serialization.md)

Use `casf_control` to build a signal-processing or control model, run it in Python, and export supported models for C. The application supplies input samples and decides when each domain runs.

## 1. Install and run one operator

Use Python 3.10 or newer. From the repository root, install the package and run the first demo.

```bash
python3 -m pip install -e .
python3 examples/gain.py
```

```python
from casf_control import Gain

session = Gain("scale", k=2.0).start()
assert session.step({"in": 3.0}) == {"out": 6.0}
```

A node declares named input and output ports. `start()` creates an independent execution session. `step()` supplies inputs by port name and returns the available model outputs. An omitted input reuses its last available value. Supply it before its first use. Set `dt` in seconds when an operator uses elapsed time, or set a default in the domain configuration.

## 2. Connect nodes and load a model

This Python model connects two gains. `in.x` names a model input and `first.out` names an output of a child node. `expose()` connects a child output to the model output. Tuple declarations default to `f32` ports. A mapping such as `{"x": "f32"}` specifies types explicitly.

```python
from casf_control import Gain, Pipeline

model = Pipeline("ScaleTwice", ("x",), ("y",))
model.add(Gain("first", k=2.0), inputs={"in": "in.x"})
model.add(Gain("second", k=3.0), inputs={"in": "first.out"})
model.expose("y", "second.out")
assert model.start().step({"x": 4.0}) == {"y": 24.0}
```

Use `load_pipeline(path, resolve_type=types.get)` for JSON or YAML. The lookup maps type names to operator classes. The loader also resolves composite types in the model directory, ancestor `library/` directories, and any explicit `search_paths`. Connections determine execution order. In the example below, PID executes before Gain even though Gain is listed first in JSON.

```python
from casf_control import Gain, PID, load_pipeline

types = {"PID": PID, "Gain": Gain}
model = load_pipeline("config/examples/pid_gain/controller.json", resolve_type=types.get)
session = model.start()
assert session.step({"error": 1.0}, dt=0.5) == {"command": 2.5}
assert session.read_signal("PidGainController.pid.out") == 1.25
```

Run `python3 examples/pid_gain.py` to save a checkpoint after the first step and replay the second step. The commands are `2.50` and `1.25`. Inspect the [JSON model](../config/examples/pid_gain/controller.json) or the [format reference](model-serialization.md) for parameter overrides, grouped ports, and structured samples.

## Built-in scalar operations

In addition to `Gain`, `Adder`, `Subtractor`, `Clamp`, `Multiplexer`, `Integrator`, `PID`, and `UnitDelay`, the package provides these `f32` operators:

| Group | Operators |
| --- | --- |
| Arithmetic | `Multiply`, `Divide`, `Modulo`, `Power`, `Minimum`, `Maximum` |
| Unary | `Negate`, `Absolute`, `Sign`, `Floor`, `Ceil` |
| Roots and logarithms | `SquareRoot`, `Exponential`, `NaturalLog`, `Log10` |
| Trigonometric | `Sine`, `Cosine`, `Tangent`, `ArcSine`, `ArcCosine`, `ArcTangent`, `Atan2` |
| Hyperbolic | `HyperbolicSine`, `HyperbolicCosine`, `HyperbolicTangent`, `InverseHyperbolicSine`, `InverseHyperbolicCosine`, `InverseHyperbolicTangent` |
| Comparisons (`f32` inputs, `bool` output) | `LessThan`, `LessThanOrEqual`, `Equal`, `NotEqual`, `GreaterThan`, `GreaterThanOrEqual` |
| Boolean logic | `BooleanAnd`, `BooleanOr`, `BooleanNot` |

Domain errors, division by zero, and non-finite results fail the tick. Trigonometric inputs and inverse-trigonometric outputs use radians. These stateless operators, along with the three-input `Multiplexer`, are available in Python and the portable C runtime.

## Evaluate a mathematical expression in Python

`Expression` parses a restricted formula instead of executing arbitrary Python. Variable names become named `f32` input ports; constants include `pi` and `e`. It accepts arithmetic, comparisons, boolean conditions, conditional expressions, and the mathematical functions listed above. For example:

```python
from casf_control import Expression

formula = Expression("response", "gain * sin(phase) + offset").start()
assert formula.step({"gain": 2.0, "phase": 1.57079632679, "offset": 1.0}) == 3.0
```

Expression nodes can be serialized in Python model schemas. They are not supported by C export.

## 3. Run domains at different rates

A domain is a group of operations that advances on one call. Use `step(domain="slow")` to run `slow`. A node can inherit its domain from a composite. When the root declares a single domain, it serves as the default. Nodes with no resolved domain form an unnamed group that runs on `step()` without a `domain` argument. If the session has several active groups and all are named, supply a domain name.

The application's timer or simulator controls when the calls occur and their order. In the demo, `fast` and `slow` have default `dt` values of 10 and 40 ms respectively. Each call executes its tick immediately.

```text
fast  controller.out ── FIFO ──► drive.command ─┬─► motor
                                               └─► monitor
                                  motor.out ── UnitDelay ──► previous
```

Run `python3 examples/fifo_domains.py`. Three writes enqueue `1.0`, `2.0`, and `3.0`. With capacity two, `1.0` is discarded. Both consumers see `2.0` on the first slow tick, and `3.0` on the next. `UnitDelay` reports the previous motor output.

| Slow tick | `motor` | `monitor` | `previous` |
| --- | ---: | ---: | ---: |
| First | 4.0 | 2.0 | 0.0 |
| Second | 6.0 | 3.0 | 4.0 |

| Channel policy | What the receiving tick can read |
| --- | --- |
| `zoh` | Latest written sample |
| `fifo` | Oldest queued sample. On overflow, the oldest is discarded. An empty queue holds the last read sample or the initial sample |
| `unit_delay` | A sample becomes visible at the start of the next producer-domain tick |
| `pulse` | Latest unread sample once, then the initial value |

In the full model, `step({"command": sample}, domain="fast")` publishes to the FIFO. In `slice_domain(model, "slow")`, the application supplies each sample through `write_input("command", sample)` between ticks. Use `inspect("Demo:link:1")` to see the queue. `slice_unit()` selects a deployment unit and exposes boundary contracts for an adapter on the system side. The [developer guide](developer-guide.md) traces both consumers to one table slot.

### What `dt` means

`dt` is the interval represented by the current tick, in seconds. An integrator scales its increment by `dt`. For example, a power input of `100 W` over `0.1 s` adds `10 J`. PID uses `dt` for its integral and derivative terms. `Gain` is independent of `dt`, and `UnitDelay` delays its sample by one call even at `dt=0`.

An explicit `step(dt=...)` supplies the interval. If omitted, the session uses the domain default or `0.0` when there is no default. It then applies `min_dt` and `max_dt`. In generated C, `has_dt` selects whether to use the supplied value.

## 4. Inspect, restore, and tune ThermalSil

Run `python3 examples/thermal_sil.py`. The script loads the [commented YAML model](../config/examples/thermal/thermal_sil.yaml) and its JSON library blocks. It sets the target to 23 °C, samples the sensor, runs the controller, and advances the plant. It then applies a two-field PID update between ticks.

```python
session.apply_config({
    "ThermalSil.controller.loop.pid.kp": 0.4,
    "ThermalSil.controller.loop.pid.ki": 0.0,
})
```

The batch is validated before any write. The heater command changes from `0.912` to `0.412` on the next controller tick. The existing integral `0.012` carries over. After `rewind(1)`, the script repeats that controller tick with the earlier gains and gets `0.924`.

- `read_signal(full_path)` reads a committed signal. Use `session.table.outputs` to map an output port to its signal name.
- `inspect(path)` reads a signal, node state, or CDC state, depending on the path. `describe()` returns the hierarchy together with current channel state.
- `subscribe(callback)` observes session events. `tick_report(*paths)` combines the last attempt with current values. When a tick fails, the last committed node states, channels, and signals are restored.
- `snapshot()` captures parameters, node state, channels, signals, outputs, and the tick number. `restore(checkpoint)` starts a new rewind history at that point. `rewind(n)` goes back by successful ticks. Older checkpoints without `parameters` retain the session's current settings.
- `start(history_limit=32, trace_nodes=False)` caps retained checkpoints and suppresses successful per-node events. It leaves session-level events available. Applications that replay external events also keep their own event cursor and clock.
- `serialize_model()` stores an expanded model definition with parameters and declared initial state. Save the session checkpoint to resume a particular execution.

## 5. Generate and run C

You need a C11 compiler to run the host demo. From the repository root, generate the model and build the program.

```bash
python3 examples/export_c.py
cc -std=c11 -ffp-contract=off -I build/pid_gain \
  examples/pid_gain_host.c build/pid_gain/control_pipeline.c \
  build/pid_gain/c_runtime/cs_execution.c build/pid_gain/c_runtime/cs_cdc.c \
  build/pid_gain/c_runtime/cs_operators.c build/pid_gain/c_runtime/cs_value.c \
  -lm -o build/pid_gain/example
./build/pid_gain/example
```

Expected output is `command=2.5`. The generated header exposes domain IDs, port slots, parameter indices, and functions for initialization and one-domain ticks. When a tick fails, inspect the fault with `control_last_fault()`. For between-tick tuning, use `control_apply_config()` with a `CsConfigUpdate` array and indices from `CONTROL_CONFIG_*`.

The exporter also writes `control.csn`. If the application loads a model at runtime, allocate `CsSchemaStorage` and node instances and link `cs_node_schema.c` in addition to the runtime. See the [C integration reference](model-serialization.md#load-a-table-in-c) for lifetimes, supported types, and a loading example.

## Where to look next

| Task | Reference |
| --- | --- |
| Explore reusable blocks and working models | [Configuration examples](../config/README.md) |
| Follow a signal from source code to a numeric slot | [Developer guide](developer-guide.md#read-the-execution-table) |
| Understand parameters, typed values, and binary loading | [Model formats](model-serialization.md) |
