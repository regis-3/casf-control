# Architecture and execution model

[Українська версія](architecture.ua.md) · [Developer guide](developer-guide.md) · [Specification](specification.md)

This page explains the ideas behind the package layout and execution pipeline: why its stages exist and how data moves between them. For runnable examples and exact API behavior, see the [developer guide](developer-guide.md); for normative model rules, see the [specification](specification.md).

## The model describes computation; the application supplies time

`casf_control` represents a control system as a typed, hierarchical graph. Nodes declare input and output ports; links define the source for each input; stateful nodes keep state between calls. A model does not contain an operating-system timer, scheduler, sensor driver, or policy for when a control loop runs. The application chooses a domain and calls one step with its elapsed time `dt`.

This separation lets the same model run in host simulation and embedded execution. The model defines *what one domain tick computes*. The application defines *when that tick happens* and how external samples enter and leave the model.

## From a model to an executable plan

The planner turns named links into a deterministic sequence of actions. Each representation answers a different question:

```mermaid
flowchart LR
    S["Schema or Python objects"] --> P["Pipeline tree"]
    P --> R["ResolvedPipeline<br/>typed signals and routes"]
    R --> D["TickDag<br/>same-tick dependencies"]
    D --> T["ExecutionTable<br/>rows and numeric slots"]
    T --> X["Python session or C output"]
```

- **`Pipeline`** preserves hierarchy, ports, links, domains, and node instances. It is convenient to author and inspect, but links still use names such as `controller.out`.
- **`ResolvedPipeline`** expands names into full paths, typed signals, domain ownership, and CDC routes. It is the checked topology used for diagnostics and planning.
- **`TickDag`** records which values must exist before each node can run. A direct link creates a same-tick dependency. `UnitDelay` and CDC supply values across a time boundary and therefore break that dependency chain.
- **`ExecutionTable`** binds signal names to integer slots and actions to rows. A row index selects an action; a slot index selects a signal value. This representation is compact and suitable for static C execution.

These are successive views of one model, not independent copies of its behavior. An error should be fixed at the representation where its cause is visible: unresolved names in the graph, dependency cycles in the tick plan, or incorrect bindings in the execution table.

## Cycles, state, and deterministic order

Control systems often contain feedback. A graph cycle is not automatically invalid: a cycle through `UnitDelay` or a CDC channel crosses a time boundary. A stateful operator such as PID still calculates its output from the current input, so its internal state alone does not break a direct combinational cycle. A cycle made only of same-tick dependencies has no value that can be computed first, so planning reports it as an error.

Within a domain tick, direct dependencies run in deterministic topological order. Schema declaration order does not add latency. Delay reads expose prior state; delay stores happen after the current input has been computed. This makes the time boundary explicit instead of allowing traversal order to define controller behavior accidentally.

`dt` is supplied to each domain step. Domain configuration may provide a default and lower or upper bounds, but it does not schedule the domain. For a multirate model, the application runs domains at the required cadence and passes the elapsed time for each tick.

## A tick is a transaction

The Python executor stages a tick using session-owned working values. It validates inputs and timing, runs the selected domain rows, checks results, and commits the visible output. If an action fails, it restores the checkpoint from before that attempt. The checkpoint includes signal values, operator state, channel buffers, and runtime parameters.

This transaction boundary prevents a failed tick from leaving the model partially advanced. Operator state belongs to each node instance; current signals, CDC buffers, and execution history belong to the session. `model.start()` creates an independent run, so two sessions can advance the same authored model without sharing mutable runtime state.

## Crossing domain boundaries

Different domains need not run at the same rate. A link between them therefore needs a sampling and buffering rule. CDC is part of the model because it changes the value and time observed by the consumer; the application still decides when producer and consumer ticks happen.

| Channel | Conceptual behavior |
| --- | --- |
| `zoh` | Keep and return the most recently written sample. |
| `unit_delay` | Publish a producer's pending sample at the beginning of its next tick. |
| `fifo` | Queue samples up to a fixed capacity; overflow evicts the oldest, and an empty read repeats the last value. |
| `pulse` | Return the written sample once, then return to the configured initial value. |

Choose a channel based on the signal's meaning and producer/consumer cadence. A FIFO preserves several queued samples but is bounded; ZOH intentionally drops intermediate values; a pulse carries a one-shot value. Exact initialization, capacity, and boundary rules are specified in the [model format guide](model-serialization.md) and [specification](specification.md).

## Package ownership

Packages are grouped by the job they perform. This does not mean each package should duplicate its own model types.

| Package | Owns |
| --- | --- |
| `models` | Shared schema, port, resolved-graph, and execution-plan records used across packages. |
| `operators` | Built-in nodes, math helpers, and operator-owned state such as `PIDState`. |
| `graph` | Building, resolving, ordering, partitioning, and describing model graphs. `_BuildContext` is private to the builder. |
| `runtime` | `Node`/`Pipeline` ownership, CDC channel storage, and execution sessions. |
| `serialization` | Parsing JSON/YAML, loading models, and writing the model document format. |
| `compiler` | C-specific layouts, descriptors, rendering, and binary node-schema encoding. |
| `numeric.py` | Shared numeric conversions and finite-value checks. |

`models` is the shared contract area, not a place for every helper. Types used by one package belong with it: C layout records live in `compiler/models.py`, PID state in `operators/state.py`, and builder context in `graph/builder.py`.

The dependency direction is not a perfectly layered DAG today. Some shared execution records refer to runtime nodes and `UnitDelay`, and runtime invokes graph planning to build a table. Keep that coupling visible when adding modules: do not make foundational port/schema types depend on the executor, and keep application scheduling, transport, and hardware policy outside the core packages.

## Where to go next

- [Developer guide](developer-guide.md): follow one signal through resolution, planning, slots, and a domain tick.
- [Model formats and C integration](model-serialization.md): JSON/YAML fields, snapshots, packed values, and `.csn`.
- [Specification](specification.md): system boundaries, requirements, invariants, and trade-offs.
