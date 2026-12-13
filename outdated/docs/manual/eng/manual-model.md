# Model and tick semantics

[Manual index](manual.md) · [Українською](../ua/manual-model.ua.md)

## 1. Components and data flow

| Directory | Role |
| --- | --- |
| `../../../outdated/control_model` | Schema nodes, links, domains, and boundaries; no execution |
| `../../../outdated/control_model` | Schema flattening, validation, domain ordering, slot allocation, C table generation |
| `../../../outdated/control_model` | Python operators, CDC, compiled plan, state, and runners |
| `../../../outdated/c_runtime` | Fixed C operator implementations, CDC, and plan executor |
| `../../../outdated/control_model` | Generic scheduler, events, recorder, and telemetry |

The normal path is **JSON schema → `SchemaCompiler` → `CompiledPlan` → `Pipeline` → Python or generated C model**. Simulation supplies time, events, and telemetry around `Pipeline`; the runners themselves do not schedule clocks.

```mermaid
flowchart LR
    Schema[JSON schema] --> Compiler[SchemaCompiler: validate and flatten]
    Compiler --> Plan[CompiledPlan: immutable graph and slots]
    Plan --> Py[Pipeline + ExecutionState]
    Plan --> Export[C exporter]
    Py --> Sim[Simulation, telemetry, tests]
    Export --> Tables[Static C tables and arrays]
    Tables --> Runtime[Shared operators and C executor]
    Runtime --> Parity[Python/C comparison]
    Sim --> Parity
    Runtime -. optional .-> App[Application, including STM32]
```

`outdated/` is neither a target architecture nor a mandatory migration list. Historical schemas and code are sources of ideas or test cases when they help validate the general tool.

## 2. A domain tick

A domain is the set of nodes called by one `Pipeline.step(index=...)` or `runner.step_domain(...)`. Direct links within one domain are combinational: their current output reaches the next node in the **same tick**. The compiler orders nodes by dependency and rejects a combinational cycle without a state boundary.

Each enabled tick follows this sequence:

1. Commit producer-clocked CDC channels. A `UnitDelay` channel publishes the value written on its **previous producer tick**.
2. Read channels consumed by this domain. FIFO removes one item; Pulse clears its saved value after the read.
3. Publish the old output of every `UnitDelay` operator. Evaluate combinational operators in dependency order, staging their next state rather than immediately changing the state seen by other operators.
4. Capture the current input of every `UnitDelay` operator and commit all staged operator states.
5. Write this domain's outputs to its CDC channels.

A CDC link is never combinational, even if both ends are in one domain: it is read before operators run and written afterward. When domains are due at the same time, the **external scheduler's call order** determines which ZOH writes a consumer can see. `Pipeline.enabled = False` makes a tick clear top-level outputs without running nodes or advancing CDC.

```mermaid
flowchart LR
    I[Inputs of this tick] --> A[Combinational operators]
    A --> O[Output of this tick]
    A --> N[Next state]
    N --> D[Commit at tick end]
    D -. visible next tick .-> A
```

For a feedback loop `Gain(k=2) → UnitDelay(init=1) → Gain`, the outputs are `2, 4, 8, ...`: exactly one domain tick of delay.

## 3. CDC channels

| Mode | Write | Read | Visibility |
| --- | --- | --- | --- |
| `ZOH` | Replace saved value | Return latest value | After producer writes |
| `UnitDelay` | Prepare next value | Return registered value | After the **next producer tick** commits |
| `FIFO` | Append sample | Remove oldest, or repeat last read if empty | After producer writes |
| `Pulse` | Replace saved value | Return once, then `init` | After producer writes |

All modes return `init` before their first write/read; the default is `0.0`. FIFO capacity defaults to `8` and is normalized to at least `1`. Overflow drops the oldest unread sample. Repeated Pulse writes before a read coalesce into the latest value; Pulse is not an event queue.

For `init=-5` and producer writes `1`, `2`, `3`, with a read after `1` and another after `3`, FIFO capacity `2`:

| Read moment | ZOH | UnitDelay | FIFO | Pulse |
| --- | ---: | ---: | ---: | ---: |
| Before first producer tick | -5 | -5 | -5 | -5 |
| After write `1` | 1 | -5 | 1 | 1 |
| After writes `2`, `3` | 3 | 2 | 2 | 3 |
| Repeat without a write | 3 | 2 | 3 | -5 |

Declare CDC on a JSON link, for example:

```json
{"from": "producer.out", "to": "consumer.in", "cdc": {"type": "fifo", "capacity": 4, "init": 0.0}}
```

Valid types are `zoh`, `unit_delay`, `fifo`, and `pulse`. The short form `"cdc": "zoh"` works. A cross-domain link without explicit CDC defaults to ZOH with `init=0`, but explicit declarations make timing visible in the schema.
## 4. Calling a model and saving state

```python
from control_model.compiler import SchemaCompiler

pipeline = SchemaCompiler("path/to/schemas").compile("MySchema")
pipeline.step(index="fast", inputs={"x": 1.0})
result = pipeline.step(index="slow")
saved = pipeline.snapshot()
pipeline.step(index="fast", inputs={"x": 2.0})
pipeline.restore(saved)
```

`Pipeline` input keys are external port names for the selected domain. `DirectRunner` and `TableRunner` use full sliced signal paths, such as `producer.in.in`. `reset()` restores signals, operator states, and CDC, while retaining current configuration slots. `snapshot()` returns a JSON-serializable `{"pool": [...], "channels": [...]}`; `restore()` resumes from it. DirectRunner instead saves `signals`, `config`, `states`, and `channels`. ZOH/Pulse snapshots hold the current value; UnitDelay holds `current` and `next`; FIFO holds capacity, last read value, and unread buffer. Restore only into the **same compiled graph and link order**. The snapshot is a replay mechanism, not a versioned interchange format.

## JSON schema format, version 1

Write new schema files with `"version": 1`. The compiler still accepts older files without it as version 1; other values fail. Each file contains **one** root object. The filename is arbitrary, but `id` must be unique across all `--schemas` directories. Duplicate JSON keys, unknown fields, duplicate child node IDs, and missing ports are errors. IDs, port names, and domain names cannot be empty or contain dots, since dots separate path components.

```mermaid
flowchart LR
    File[JSON file: version, id, domains] --> Ports[in and out: f32]
    File --> Nodes[nodes: operators or composite schemas]
    Ports --> Links[links: from → to]
    Nodes --> Links
    Links --> Plan[validate → compiled plan]
```

| Field | Rule |
| --- | --- |
| `version` | `1` for new files; absence is supported for legacy schemas. |
| `id` | Required unique schema name. |
| `domains` | Map of names to `{mode, dt, min_dt, max_dt}`; mode is `periodic` or `event`, and `dt` must lie within the bounds. |
| `in`, `out` | Port name to type maps; only `f32` is currently supported. |
| `nodes` | Array with `id`, `type`, optional `domain`, `unit`, `params`, `state_init`. `type` names a built-in operator or another schema ID. |
| `links` | Array of `{ "from": "source", "to": "destination" }`; root ports are `in.name` and `out.name`, node ports are `node.port`. |
| `params`, `state_init` | Initial parameter and state maps. The operator defines valid names and constraints. A nested parameter uses a path such as `loop.pid.kp`. |
| Link `cdc` | Optional string or object `{ "type": "zoh|unit_delay|fifo|pulse", "init": 0.0, "capacity": 8 }`. Capacity applies only to `fifo` and must be a positive integer. Cross-domain links without explicit CDC use `zoh`. |

`dt`, bounds, numeric parameters, and states must be finite and fit C `float`; port types are checked during compilation. Legacy `ports`, `children`, `interface`, and `delay` forms remain readable, but new files should use canonical `in`/`out`, `nodes`, and `cdc`. Historical `execution_table` does not set execution order: the compiler derives it from dependencies.

### Add a model from the manual: energy meter

The independent [energy_meter.json](../../../config/examples/energy/energy_meter.json) example has one `sample_10hz` domain, a power input in watts, an `Integrator` for joules, and a `Gain` for kilojoules. The `in.power_w → accumulate.in → to_kj.in` links execute in the same tick; the integrator keeps state between ticks. Its [scenario](../../../config/scenarios/energy_meter_quick.json) calls the domain three times with five checks. Commands are in the [CLI part](manual-cli.md). This example shows how to add a **new** model under `../../../outdated/config` without changing Python or C operator code.
