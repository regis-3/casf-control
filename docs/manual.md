# `control_model` manual

[Українська версія](manual.ua.md) · [English README](../README.md) · [Український README](../README.ua.md)

This manual describes the **implemented behavior** of the functional control model and its Python/C execution paths. The [specification](specification.md) records the design requirements. `CASF` names the wider project; the Python package and C symbols use `control_model`.

## 1. Components and data flow

| Directory | Role |
| --- | --- |
| `src/control_model/model/` | Schema nodes, links, domains, and boundaries; no execution |
| `src/control_model/compiler/` | Schema flattening, validation, domain ordering, slot allocation, C table generation |
| `src/control_model/execution/` | Python operators, CDC, compiled plan, state, and runners |
| `c_runtime/` | Fixed C operator implementations, CDC, and plan executor |
| `src/control_model/simulation/` | Generic scheduler, events, recorder, and telemetry |

The normal path is **JSON schema → `SchemaCompiler` → `CompiledPlan` → `Pipeline` → Python or generated C model**. Simulation supplies time, events, and telemetry around `Pipeline`; the runners themselves do not schedule clocks.

## 2. A domain tick

A domain is the set of nodes called by one `Pipeline.step(index=...)` or `runner.step_domain(...)`. Direct links within one domain are combinational: their current output reaches the next node in the **same tick**. The compiler orders nodes by dependency and rejects a combinational cycle without a state boundary.

Each enabled tick follows this sequence:

1. Commit producer-clocked CDC channels. A `UnitDelay` channel publishes the value written on its **previous producer tick**.
2. Read channels consumed by this domain. FIFO removes one item; Pulse clears its saved value after the read.
3. Publish the old output of every `UnitDelay` operator. Evaluate combinational operators in dependency order, staging their next state rather than immediately changing the state seen by other operators.
4. Capture the current input of every `UnitDelay` operator and commit all staged operator states.
5. Write this domain's outputs to its CDC channels.

A CDC link is never combinational, even if both ends are in one domain: it is read before operators run and written afterward. When domains are due at the same time, the **external scheduler's call order** determines which ZOH writes a consumer can see. `Pipeline.enabled = False` makes a tick clear top-level outputs without running nodes or advancing CDC.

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

## 5. Static CDC for C and STM32

`pipeline.cdc_static_layout()` returns a plain dictionary with version `1`, pool/domain/channel counts, domain IDs, FIFO storage size, and channel descriptors. Each descriptor has mode, source and destination slot, producer and consumer domain, FIFO offset and capacity, and initial value. Mode IDs are `0=ZOH`, `1=UnitDelay`, `2=FIFO`, `3=Pulse`. C initial values must be finite and fit `float`.

The C runtime uses fixed arrays: immutable `ControlModelCdcDesc[]`, mutable `ControlModelCdcState[]`, `float fifo[]`, and `float pool[]`. `control_model_cdc_reset()` validates bounds and FIFO overlap before timers start. A tick calls `begin_domain`, runs operators, then calls `end_domain`. The CDC runtime does not provide locking: an integration layer must synchronize shared channels if multiple interrupts or tasks access them.

For a C snapshot, copy **all mutable arrays** (`pool`, CDC state, FIFO) into preallocated storage while ticks are stopped. Descriptors need no copy. Restore with the same model layout and channel order. Python uses double-precision `float`; C uses single-precision `float`, so compare numeric results with an appropriate tolerance.

## 6. Static operators and C generation

The supported operations are `ConstSource`, `Integrator`, `KinematicsCos`, `PID_Advanced`, `PID_Basic`, `Subtractor`, `Clamp`, `MotorInertia1D`, `Gain`, `Mux2`, `ZOH`, and `UnitDelay`. Their C formulas live once in `c_runtime/control_model_ops.c`; the common executor is in `c_runtime/control_model_pipeline.c`. Both PID variants currently use the same formula as Python. A new Python operator needs a corresponding static C operation and exporter ID before C export can accept it.

`Pipeline.export_c()` writes only model-specific data: operation IDs, slot addresses, domain order, initial pool values, next-state storage, CDC descriptions, and external-port macros. It does not generate per-model mathematical functions.

```python
header, source = pipeline.export_c("generated", symbol="axis_ctrl")
```

Add `control_model_cdc.c`, `control_model_ops.c`, `control_model_pipeline.c`, and the generated `axis_ctrl_pipeline.c` to the STM32Cube build. Add `c_runtime/` and `generated/` to header include paths, and link the C math library where required. Generation does not edit `.ioc` or configure peripherals.

```c
#include "axis_ctrl_pipeline.h"

void control_init(void) {
    if (!axis_ctrl_init()) { /* handle invalid tables before enabling ticks */ }
}

void fast_control_tick(float measured_x) {
    ControlModelPipeline *model = axis_ctrl_instance();
    model->pool[AXIS_CTRL_IN_FAST_X] = measured_x;
    if (!axis_ctrl_step(AXIS_CTRL_DOMAIN_FAST, 0.001f, true)) { /* handle bad domain */ }
    float command = model->pool[AXIS_CTRL_OUT_FAST_CMD];
    /* Pass command to the actuator integration layer. */
}
```

`axis_ctrl_step(domain, dt, true)` uses the supplied bounded `dt`; `false` uses the schema default or zero. `axis_ctrl_reset()` restores signals, operator state, and CDC while retaining live configuration values. Generated arrays have static size and no heap allocation in the tick. The compiler validates initial schema parameters before C export (section 10); live values written directly into `pool[]` still need validation by the firmware integration layer. On a real STM32, execution time, RAM/flash use, interrupt priorities, and synchronization still need system-level validation.

## 7. Thermal chamber SIL example

The active example is [thermal_sil.json](../config/examples/thermal/thermal_sil.json). The reusable `ClampedPI` and `ThermalController` live in `config/library/controllers/`, `ThermalChamber` in `plants/`, and `TemperatureSensor` in `sensors/`. `SchemaCompiler` receives those three library directories and `config/examples/thermal/`. A nested override changes `controller.loop.pid.kp` from `0.65` to `0.9`.

The educational chamber starts at `22 °C` and has a two-way heater command in `[-1, 1]`:

```text
loss = 0.15 × (held_temperature - ambient)
heat = 2.4 × heater
net_heat = heat - loss
temperature = Integrator(net_heat, dt=0.02 s)
```

Its `UnitDelay` feeds the previous chamber temperature into the loss calculation; the sensor has another `UnitDelay` on its own clock. The controller computes `target - measurement`, runs `PID_Basic` with `ki=0.12` and `i_limit=2.0`, then clamps the command.

The scenario base tick is `20 ms`. At equal times it calls `command_irq` first (setpoints `26`, `24`, `21 °C` at `0`, `2`, `4 s`), then `control_10hz` every `100 ms`, `sensor_25hz` every `40 ms`, and `plant_50hz` every `20 ms`. Ambient falls from `20` to `19 °C` at `3 s`. Explicit ZOH links connect command→controller, sensor→controller, and plant→sensor. Controller→plant uses CDC `UnitDelay(init=0)`, whose delay counts **controller producer ticks**, not `20 ms` base ticks.

```bash
PYTHONPATH=src python3 src/examples/demo.py
PYTHONPATH=src python3 src/examples/demo.py --export-c /tmp/thermal-generated
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_thermal_sil.py -v
```

The demo prints every `0.5 s`; at `2 s` the chamber is about `25.49 °C` and the heater command about `-0.61`, while at `6 s` it is about `21.05 °C`. The SIL test compiles the generated C model with the shared runtime and compares four signals after **every domain call** across 301 plant frames. The test runs on a host compiler; it does not measure MCU timing. Historical gimbal JSON is copied separately into local, Git-ignored `config/local/gimbal/` and is not used by this example.

## 8. Immutable plan, mutable state

`pipeline.plan: CompiledPlan` holds the operator table, slot addresses, domain indices, initial values, and **descriptions** of CDC links. Its mappings are read-only and its tables are tuples. `pipeline.state: ExecutionState` holds the mutable `pool`, live CDC channel instances, and `enabled`. A plan can be shared:

```python
from control_model.execution import Pipeline
from examples.thermal_sil import build_pipeline

first = build_pipeline()
second = Pipeline(first.plan)
assert first.plan is second.plan
assert first.state.pool is not second.state.pool
```

`table`, `indices`, `schema_id`, and `unit` remain readable through `Pipeline`; `enabled` reads/writes its state. `step`, `probe`, `apply_config`, `reset`, `snapshot`, and `restore` operate on the execution state. C export reads **only the plan**, so running Python or changing a live configuration does not change the generated initial C model. Set a different *initial* C configuration in the schema or compilation inputs before export. C likewise separates `ControlModelPipelinePlan` from mutable runtime arrays.

## 9. One tabular tick implementation

`TableRunner` and `Pipeline` both call `execute_flat_domain` in `src/control_model/execution/flat_executor.py`. It implements the phases from section 2 once. `TableRunner` prepares a `SlicedModel` and copies same-domain direct wires into row input slots before each row. `Pipeline` uses a `CompiledPlan` whose direct wires have already been resolved to slot addresses, so it passes an empty copy map. Both supply ordered CDC descriptions and their own mutable channels.

`DirectRunner` remains an independent dictionary-based reference and does **not** call `execute_flat_domain`. `test_flat_executor_parity.py` compares DirectRunner, TableRunner, Pipeline, and generated C on one mixed ZOH/direct-wire/UnitDelay sequence. The expected output is `1.5, -0.5, 1.0, 3.0, 3.0`. Other tests cover all four CDC modes, reset/restore, feedback, and the full thermal Python/C trajectory.

## 10. Schema validation

`SchemaCompiler.compile()` raises `GraphCompilationError` before creating a plan or generating C when a schema is invalid. `test_schema_validation.py` covers these rules:

| Area | Rule |
| --- | --- |
| Ports and types | Link endpoints must exist. A source is a current-schema input or node output; a destination is a node input or current-schema output. The current flat pool and C operations support `f32` only; incompatible or unsupported types fail. |
| Drivers | An input or schema output can have only one driving link; one source may fan out to several destinations. |
| Domains | Explicit node domains must be declared by the root or a referenced library schema. Conflicting definitions of the same domain name fail. `default` remains an implicit fallback. |
| Timing | `mode` is `periodic` or `event`; finite `0 ≤ min_dt ≤ max_dt`; a specified `dt` must be inside those bounds. A `dt` supplied at run time is still clamped. |
| Parameters | Operator configuration and state names, including nested overrides, must exist. Initial numeric values must be finite and fit C `float`. `MotorInertia1D` requires `J > 0`, `b ≥ 0`; `KinematicsCos` requires `0 < min_cos ≤ 1`; PID requires `i_limit ≥ 0`; `Clamp` requires `limit ≥ 0`. |

These checks apply **when compiling a schema**. `Pipeline.apply_config()` and direct C `pool[]` writes can change values later; the firmware must validate those updates separately. Existing operator, CDC, and SIL Python/C parity tests still exercise the accepted models.

## 11. Two firmware integration paths

Both paths use the shared C operations and tick order in `c_runtime/`. Firmware decides **when** to call each domain and **where** its inputs come from: timers, IRQ/RTOS, HAL/LL, pins, DMA, actuators, and safety belong to a board integration layer.

| Path | Firmware contents | Status |
| --- | --- | --- |
| **Shared C core + generated model tables** | `c_runtime/` and the exported `*_pipeline.c/.h`. Immutable tables can live in flash; pool, next-state storage, and CDC occupy static RAM. Board code supplies inputs and calls `*_step(domain, dt, has_dt)`. | **Implemented now** and host-tested. Start here for STM32Cube. |
| **Shared C core + model configuration as data** | `c_runtime/`, a compiled-plan data format, and a loader that builds descriptors and arrays for `ControlModelPipelinePlan`. | **Not implemented**. The C core cannot read JSON directly. This needs a format version, operator ID contract, bounds checks, fixed RAM/FIFO limits, address relocation, and explicit failure on invalid data. |

The second path is useful when model **topology** must change without rebuilding firmware. If only coefficients change, current configuration slots in `pool[]` can already be updated, provided firmware validates values and applies them safely between ticks. Pin and peripheral mapping should remain in a board manifest/adapter outside the model compiler. Generated C fixes table layout and memory sizes; the C compiler, linker, and board code complete STM32-specific optimization.

## 12. C artifact version, memory, and STM32Cube contract

### 12.1. Version 1 artifact

`Pipeline.export_c(directory, symbol)` writes **two source files**, `{symbol}_pipeline.h` and `{symbol}_pipeline.c`. These are compiled with `c_runtime/`; they are **not** a runtime loadable file format. The shared `control_model_pipeline.h` defines `CONTROL_MODEL_C_ARTIFACT_VERSION = 1`. The generated header defines `{SYMBOL}_ARTIFACT_VERSION = 1` and stops compilation with `#error` if the versions differ. `pipeline.cdc_static_layout()["version"]` is a separate version for the Python CDC description.

The artifact version covers the **generator-to-C-runtime contract**: `ControlModelPipelinePlan`/`ControlModelPipeline` layouts, operator and CDC numeric IDs, row-table interpretation and tick phases, and generated function signatures. An incompatible change requires incrementing the version **in both the generator and C header** and rebuilding all generated models and the shared runtime. The check occurs at compile time, not on the MCU at run time; do not mix old `.o`/`.a` objects with a newly generated model.

The header provides numeric `{SYMBOL}_ROW_COUNT`, `_SLOT_COUNT`, `_DOMAIN_ROW_COUNT`, `_DOMAIN_COUNT`, `_POOL_SIZE`, `_NEXT_STATE_COUNT`, `_CONFIG_COUNT`, `_TOP_OUTPUT_COUNT`, `_CDC_CHANNEL_COUNT`, and `_FIFO_SIZE` macros, plus domain IDs and external port slots. For example, `THERMAL_SIL_DOMAIN_PLANT_50HZ` and `THERMAL_SIL_IN_PLANT_50HZ_AMBIENT`. Use these macros rather than hard-coded IDs; `symbol` must be unique within a firmware image.

### 12.2. RAM and flash objects

| Area | Objects in `{symbol}_pipeline.c` | Contents |
| --- | --- | --- |
| Mutable RAM | `pool[]`, `next[]`, `cdc_states[]`, `fifo[]`, `ControlModelPipeline runtime` | Signals/configuration/operator state, next state, CDC, and runtime pointers |
| Read-only data, normally flash | `initial[]`, `slots[]`, `rows[]`, `domain_rows[]`, `domains[]`, `config_slots[]`, `top_outputs[]`, `cdc_desc[]`, `ControlModelPipelinePlan plan` | Initial values, slot addresses, graph, and CDC descriptors |

`{SYMBOL}_RAM_OBJECT_BYTES` and `{SYMBOL}_FLASH_OBJECT_BYTES` sum `sizeof` for **all listed objects** using the target C compiler. They include one reserved element for an empty array, for example `fifo[1]` when `FIFO_SIZE = 0`; the runtime count remains zero. `sizeof(ControlModelPipeline)` and `sizeof(ControlModelPipelinePlan)` include ABI-specific pointers and padding. These macros count model object payload, **excluding** shared operator code, IRQ stack, section alignment, startup code, and unrelated firmware data. Check the final `.map` file from STM32Cube for real RAM/flash placement and totals. `const` permits placement in flash, while the linker script makes the final decision.

For the current thermal example, the generated header reports `POOL_SIZE = 53`, `NEXT_STATE_COUNT = 4`, `CDC_CHANNEL_COUNT = 4`, and `FIFO_SIZE = 0`. The RAM macro still counts one reserved `float` for the empty FIFO. The target build's `sizeof` determines the actual byte count.

### 12.3. STM32Cube sequence

1. Build `control_model_cdc.c`, `control_model_ops.c`, `control_model_pipeline.c`, and the generated `{symbol}_pipeline.c`. Add `c_runtime/` and the generated directory to include paths. Link the math library for `cosf/fminf/fmaxf` if the toolchain requires it. Compile all objects for the same architecture, ABI, and artifact version.
2. After HAL/memory setup but **before** enabling control timers or IRQs, call `{symbol}_init()` and require `true`. It checks table bounds/IDs and initializes pool, operator state, and CDC. Do not start the loop if it fails.
3. In the board adapter, write inputs through `{symbol}_pool_data()[{SYMBOL}_IN_<DOMAIN>_<PORT>]`, call `{symbol}_step({SYMBOL}_DOMAIN_<DOMAIN>, dt, has_dt)`, and read outputs via `{SYMBOL}_OUT_<DOMAIN>_<PORT>`. `has_dt=false` uses the schema default; `true` clamps the supplied `dt` to domain bounds. `step=false` means an unknown domain ID.
4. If multiple IRQs/tasks call one model, the adapter must serialize the **whole** input-write/step/output-read operation. Pool and CDC are shared; the C core does not lock them. Define an order for simultaneous domains because it affects CDC. Actuator safety, errors, and HAL/LL signal mapping belong in this adapter.
5. Call `{symbol}_reset()` only with ticks stopped; it retains live configuration slots. `{symbol}_instance()->enabled=false` disables calculation and clears top outputs as in Python. Runtime parameter writes need separate range checks and synchronization between ticks.

This contract does **not** include loading JSON or binary model configuration on the MCU. `test_c_artifact_contract.py` compiles a board-style adapter against the public C API, checks both byte macros against actual `sizeof`, and verifies that a version mismatch fails compilation. It runs on a host; STM32 sizes depend on its ABI and linker script.

## 13. Simulation cleanup and `outdated/` status

The active `simulation/` package now keeps generic `EventMediator`, `SimulationRunner`, `FlightRecorder`, and `LiveTelemetry`. `GimbalSupervisor`, `GimbalMissionTask`, `MissionStep`, and `PipelineExecutor` were removed from the active package and its exports. Despite its generic name, `PipelineExecutor` hard-coded gimbal topics and signals such as `can.joy`, `gyro_z`, and `cmd_pitch`. Dependency search found no calls from current examples or tests. Historical implementations remain in `outdated/`; a future gimbal system should restore supervision as a separate system example with tests. **Imports of these removed classes from `control_model.simulation` no longer work.**

`LiveTelemetry` remains useful as a generic tool. It now reads `pipeline.state.pool` after the plan/state split; `test_simulation_core.py` covers event scheduling, telemetry, CSV, and the recorder with the thermal model. The full suite still covers generated C behavior.

| Historical source | Current decision |
| --- | --- |
| `outdated/ctrlmodel/configs/` | Keep as reference data for a possible gimbal scenario. Four schemas compile; `GimbalSilSim` has 15 rows, 3 domains, and 7 CDC links, and its generated C model initializes on the host. Its full numeric trajectory is still unverified. |
| Old C VM, dynamic operator registry, example LPF | Do not copy into the static C core without a concrete operator contract and use case. `step_all` does not specify ordering for domains with different rates. |
| `outdated/engine` board manifest, ICM20602 driver, `.ioc` parser, system supervisor | Treat as requirements material for a **separate** STM32Cube board adapter, subject to hardware review. They are not dependencies of the functional model. Some old references are incomplete: `gimbal_logic.json` imports a missing `buses/imu_raw_bus.json`, while `yaw_tuning_task.json` names a missing `systems/gimbal_system.json`. |
| `outdated/engine/.../control/backup/` | An alternative node/registry framework with no active-code dependency; leave in history. |

`TableRunner` and `DirectRunner` remain independent semantic checks. Real hierarchical system cuts now use `SchemaCompiler.compile(target_unit=...)`, as described below. The [migration audit](migration-audit.ua.md) records the detail.

## 14. Cutting the controller from the SIL environment

In the [thermal schema](../config/examples/thermal/thermal_sil.json), `controller` has `unit="controller_mcu"` and `command`, `sensor`, and `plant` have `unit="sil_environment"`. A `unit` labels **which part to compile**; it does not change a timing domain. Compiling without `target_unit` retains the previous full-model Python/C trajectory.

```python
from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS

compiler = SchemaCompiler(SCHEMA_DIRS)
controller = compiler.compile("ThermalSil", target_unit="controller_mcu")
environment = compiler.compile("ThermalSil", target_unit="sil_environment")
controller.export_c("generated", symbol="thermal_controller")
```

The controller plan has 3 operators in `control_10hz`. Its cut inputs are `command.out` (target) and `sensor.out.measured` (measurement); outputs are `heater` and its alias `controller.out.heater`. The environment plan has 8 operators across three domains, a cut input `controller.out.heater` to the plant, a cut output `sensor.out.measured`, and **one internal CDC** from plant to sensor. Links wholly outside the selected unit are excluded. An unknown `target_unit` now raises a compilation error instead of creating an empty plan.

`test_boundary_cut.py` feeds the controller the environment signals in the same event order as the full model and compares **61 controller ticks** against the full Python `Pipeline` and generated C. It also compares the environment cut with the full model and C throughout the scenario. A scheduler or board adapter must transfer cut signals between separate `Pipeline` instances in a defined order. A CDC channel crossing the cut is not automatically retained in either separate plan. In particular, `controller → plant` uses `unit_delay`: the adapter holds the previous value, commits it on the producer tick, and supplies it to the consumer. Feeding the current `heater` value instead changes the plant trajectory.

The separate `Boundary`, `ControlModel`, and `slice_model` APIs were removed after dependency review. On the actual hierarchical `ThermalSil` graph, the old `slice_model` returned an empty slice because it did not expand referenced library schemas. `SlicedModel` remains as the input of reference `DirectRunner` and `TableRunner` tests. **Python API change:** imports of the removed names no longer work; use `SchemaCompiler.compile(target_unit=...)` for a real schema cut.

The compiler compacts `pool[]` **only when `target_unit` is set**, after flattening and ordering the graph. It collects slots used by operator rows, configuration, state, ports, and internal CDC, sorts their old addresses, and renumbers them from zero. The same mapping rewrites rows, domain indices, external ports, CDC descriptors, and initial values. Signal names outside the cut are dropped, so `probe()` no longer resolves them. Compiling the full model without `target_unit` preserves its previous layout.

For `ThermalSil`, `POOL_SIZE` is **53** for the full model, **10** for the controller, and **19** for the environment. The `float pool[]` array alone therefore uses **172** and **136 fewer bytes**, respectively, on an MCU with 4-byte floats; the immutable `initial[]` array also shrinks in flash. Account for other objects with `{SYMBOL}_RAM_OBJECT_BYTES` and the target build's `.map` file. Numeric C port addresses change: use the generated header macros and rebuild the board adapter. A `snapshot()` contains the compact pool and can only be restored into a plan with the same layout. Tests cover Python/C trajectories of both cuts, the internal CDC, and `snapshot/restore`.

### Remaining steps

1. Define signal transfer and cross-plan CDC behavior in a board/SIL adapter contract; verify domain order, IRQ interaction, and failure handling in STM32Cube.
2. Build for a specific board and inspect its `.map`, domain execution times, flash placement, RAM use, and stack limits.
3. Define validation and application rules for live coefficient changes. Loading an entire topology as data should follow a separate requirement.
4. Decide separately whether the historical gimbal scenario and other `outdated/` parts are still needed; full numerical parity for the gimbal remains unverified.
