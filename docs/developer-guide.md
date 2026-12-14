# casf_control developer guide

[Українська версія](developer-guide.ua.md) · [Architecture](architecture.md) · [User guide](user-guide.md) · [Interactive PID → Gain](execution-table-visual.ua.html) · [Model and C formats](model-serialization.md)

`TickDag` says which samples must be ready before an operator runs. `ExecutionTable` records which actions to run, in what order, and which slots they read and write.

| Stage | Result | Entry point and implementation |
| --- | --- | --- |
| Decode and build | A `Pipeline` tree with ports, types, and declared links | `load_pipeline()` in [loader.py](../src/casf_control/serialization/loader.py), [schema_format.py](../src/casf_control/serialization/schema_format.py), and [builder.py](../src/casf_control/graph/builder.py) |
| Resolve links | A `ResolvedPipeline` with full paths, signal types, domain groups, and CDC routes | `resolve_pipeline()` in [resolver.py](../src/casf_control/graph/resolver.py) |
| Order a tick | A `TickDag` with named dependencies and ordered calls | `build_tick_dag()` in [planning.py](../src/casf_control/graph/planning.py) |
| Bind actions and slots | An `ExecutionTable` with flat instructions and a row list for each domain | `compile_pipeline()` in [planning.py](../src/casf_control/graph/planning.py), records in [models/execution.py](../src/casf_control/models/execution.py) |
| Run and inspect | An `ExecutionSession` with live signals, node state, channel buffers, and checkpoints | `model.start()` in [nodes.py](../src/casf_control/runtime/nodes.py), `step()` in [execution.py](../src/casf_control/runtime/execution.py) |

## Follow a command through FIFO

Open [the FIFO example](../examples/fifo_domains.py) and run these snippets in one Python process from the repository root. `motor` doubles the command, `monitor` echoes it, and `held_motor` exposes the motor's previous output.

```python
from casf_control import build_tick_dag, compile_pipeline, resolve_pipeline, slice_domain
from examples.fifo_domains import build_model

model = build_model()
```

## From a schema file to the tree

The [loader](../src/casf_control/serialization/loader.py) finds and parses JSON and YAML schemas. Both file formats pass through the same [decoder](../src/casf_control/serialization/schema_format.py) to check fields and expand port lists. The [builder](../src/casf_control/graph/builder.py) creates the `Pipeline` tree. A composite type can reference a schema in either input format. The application's `resolve_type` function provides leaf types. A node's `params` supplies constructor parameters, and `state_init` supplies initial state. An override such as `loop.pid.kp` addresses a parameter in a nested component.

A composite port is a named connection point. Direct links along a path can resolve to the same signal. Operators receive samples in declared port order. The `Pipeline` owns the hierarchy, port types, and links. Once bound to a session, the tree runs through a flat table.

## Read the resolved graph

The tree retains `Demo.drive`, its `command` port, and both child nodes. Resolution follows that port to `motor.in` and `monitor.in`, which refer to the signal `cdc:Demo:link:1`.

```python
resolved = resolve_pipeline(model)
assert resolved.resolution_error is None
assert [call.path for call in resolved.calls_by_domain["slow"]] == [
    "Demo.drive.motor", "Demo.drive.monitor", "Demo.drive.held_motor",
]
```

`Demo:link:1` is the link ID. `Demo:link:1:cdc` identifies the channel in diagnostics. `cdc:Demo:link:1` names the signal that carries the read sample during the tick. Concrete values such as `2.0` enter the session at runtime.

## Read the tick DAG

```python
dag = build_tick_dag(resolved)
for path, dependencies in dag.dependencies.items():
    print(path, dependencies)
```

| Node | Entry in `dag.dependencies[path]` | Meaning |
| --- | --- | --- |
| `Demo.controller` | `model_inputs = ("in.command",)` | Application input |
| `Demo.drive.motor` | `cdc_reads = ("cdc:Demo:link:1",)` | FIFO read made available before the call |
| `Demo.drive.monitor` | `cdc_reads = ("cdc:Demo:link:1",)` | Same read sample |
| `Demo.drive.held_motor` | `same_tick_outputs = ("Demo.drive.motor.out",)` | The new sample to store comes from this tick |

`same_tick_outputs` lists node outputs that must be computed during the current tick. `previous_outputs` lists outputs of delay nodes that feed a call. If `monitor.in` were connected to `held_motor.out`, that dependency would move to `previous_outputs`.

`build_tick_dag()` defers a call until its current-tick dependencies are ready. If no remaining call can run, the model has a direct cycle. Ready calls use a stable tree order. The order in `dag.calls` places the delay's store after its input is available. The delay's read is bound separately.

## Read the execution table

```python
table = compile_pipeline(dag)
print(table.signal_slots)
for domain, schedule in table.domain_steps.items():
    for index in schedule.rows:
        print(domain, index, table.instructions[index].kind)
```

| Slot | Signal |
| --- | --- |
| 0 | `in.command` |
| 1 | `Demo.controller.out` |
| 2 | `cdc:Demo:link:1` |
| 3 | `Demo.drive.motor.out` |
| 4 | `Demo.drive.monitor.out` |
| 5 | `Demo.drive.held_motor.out` |

| Domain | Row | Action | Data |
| --- | ---: | --- | --- |
| `fast` | 0 | `node` for `controller` | Reads 0, writes 1 |
| `fast` | 1 | `cdc_write` | Reads 1 and writes to the FIFO |
| `slow` | 2 | `cdc_read` | Reads the FIFO once and writes 2 |
| `slow` | 3 | `delay_read` | Writes the previous delay state to 5 |
| `slow` | 4 | `node` for `motor` | Reads 2, writes 3 |
| `slow` | 5 | `node` for `monitor` | Reads 2, writes 4 |
| `slow` | 6 | `delay_store` | Stores 3 for the next tick. Slot 5 still holds the previous output |

`domain_steps["slow"].rows` is `(2, 3, 4, 5, 6)`. A row index addresses an action. A slot index addresses a signal value. `motor` and `monitor` both read slot 2.

`slice_domain(model, "slow")` retains the five slow actions and rebuilds slot numbers. The FIFO retains `Demo:link:1`. Between ticks the application feeds its input through `write_input()`.

## Execute and diagnose one tick

```python
session = slice_domain(model, "slow").start()
for sample in (1.0, 2.0, 3.0):
    session.write_input("command", sample)

assert session.inspect("Demo:link:1")["state"]["buffer"] == [2.0, 3.0]
assert session.step(domain="slow") == {"motor": 4.0, "monitor": 2.0, "previous": 0.0}
assert session.step(domain="slow") == {"motor": 6.0, "monitor": 3.0, "previous": 4.0}
```

The executor checks the domain, `dt`, and input samples. It copies committed values into working slots, executes the selected rows, and publishes outputs and events after validation. A failed row restores the checkpoint taken before that attempt, including parameters, node state, channels, and signals. Updates applied between ticks remain in that checkpoint. For CDC `unit_delay`, `cdc_advance` makes a producer's previous write visible at the beginning of its next tick.

Python instructions hold references to live nodes. `start()` deep-copies the model or subtree for an independent session. Live channel buffers, values, and execution history belong to that session. `apply_config()` validates the whole batch by full parameter path before writing. Snapshots capture both the current parameter values and the operator state.

## Domains and deployment boundaries

`domain` selects the tick group and can be inherited from a composite. `labels` supply metadata. `slice_unit()` selects a deployment `unit` and exposes boundary ports and `boundary_cdc` contracts for application adapters.

`resolve_pipeline()` combines domain declarations across the tree. If the tree declares domains, named domains on nodes must appear in those declarations. Repeated identical declarations are allowed. Conflicts report the source of both definitions. When supplied, `mode` must be `periodic` or `event`. With no declarations, domain names come from nodes. A node without an explicit, inherited, or sole root domain uses the unnamed group (`None` in Python). That group has its own row list and `step()` selects it by default.

`slice_domain()` preserves the relevant subtree, one channel for its consumers, and the existing `link_id`. On a model input with `boundary: "model"`, explicit `cdc.domain: null` means the external adapter provides the ready sample. Omitting the field keeps the default handling. The application owns transport, timing, activation, and scheduling. Scenario replay also needs the application's event cursor and clock.

## Add a Python operator

Subclass `Node`, declare the port names, and implement `step()`. Ports default to `f32`. Return multiple outputs as a tuple in `output_ports` order. A stateful node implements paired `snapshot()` and `restore()` methods so a failed tick can restore it.

```python
from casf_control import Node

class Absolute(Node):
    type_name = "Absolute"
    input_ports = ("in",)
    output_ports = ("out",)

    def step(self, value: float, *, dt: float) -> float:
        return abs(value)

assert Absolute("magnitude").start().step({"in": -3.0}) == {"out": 3.0}
```

Expose the class through `resolve_type` for JSON and YAML loading. `parameter_names` declares constructor parameters used in model configuration. `runtime_parameter_names` declares writable `f32` fields for between-tick updates, with optional limits in `nonnegative_parameters`. Exporting an operator to C requires a C implementation and a mapping in the [generator](../src/casf_control/compiler/c_exporter.py).

## Map Python to C

| Python | C | Responsibility |
| --- | --- | --- |
| `runtime/nodes.py` | [cs_nodes.h](../c_runtime/cs_nodes.h) | Runtime node contract |
| `operators/` (`arithmetic.py`, `math_functions.py`, `logic.py`, `control.py`) | [cs_operators.h](../c_runtime/cs_operators.h) | Built-in operations grouped by function and their state |
| `runtime/execution.py` | [cs_execution.h](../c_runtime/cs_execution.h) | Domain rows, tick execution, commit, and faults |
| `runtime/cdc.py` | [cs_cdc.h](../c_runtime/cs_cdc.h) | Channel policies and buffers |
| `compiler/node_schema.py` | [cs_node_schema.h](../c_runtime/cs_node_schema.h) | Optional binary bindings and the storage contract |

`cs_runtime.h` includes the static execution API. [cs_operators.h](../c_runtime/cs_operators.h) declares node layouts and shared descriptors with `extern`. The `CsNodeType` definitions are grouped at the end of [cs_operators.c](../c_runtime/cs_operators.c), after the private callbacks. Each `CsNode` points to its shared descriptor. The optional loader's `CsNodeSchema` supplies the type name, instance size, and initialization function. Its built-in definitions are at the end of [cs_node_schema.c](../c_runtime/cs_node_schema.c).

Static generation emits `CsTickRow` records and numeric slot bindings. The `.csn` v7 loader derives the order from bound nodes and channels and carries parameter metadata; it can also read v6. The C session keeps pending values and commits after output validation. The application supplies the storage and runs session calls from a single owner. See [formats and C integration](model-serialization.md) for loading and lifecycle examples.

## Check changes

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -v
cc -std=c11 -Wall -Wextra -Werror -pedantic -fsyntax-only c_runtime/*.c
```

Inspect `resolve_pipeline(model).resolution_error` and `expanded_graph(model)` for wiring and type problems. For order or slot problems, inspect `dag.dependencies`, `table.domain_steps[domain].rows`, and `table.signal_slots`. Use `tick_report()` in Python or the generated `*_last_fault()` function in static C for a failed attempt.

The [host tests](../tests/) cover instruction ordering, shared FIFO, rollback, and 516 ThermalSil ticks across Python, generated C, and the loaded C table. Transport and board timing are separate integration checks. [Open work](TODO.ua.md).
