# Integration and examples

[Manual index](manual.md) · [Українською](../ua/manual-integration.ua.md)

## 11. Two firmware integration paths

Both paths use the shared C operations and tick order in `../../../outdated/c_runtime`. Firmware decides **when** to call each domain and **where** its inputs come from: timers, IRQ/RTOS, HAL/LL, pins, DMA, actuators, and safety belong to a board integration layer.

| Path | Firmware contents | Status |
| --- | --- | --- |
| **Shared C core + generated model tables** | `../../../outdated/c_runtime` and the exported `*_pipeline.c/.h`. Immutable tables can live in flash; pool, next-state storage, and CDC occupy static RAM. Board code supplies inputs and calls `*_step(domain, dt, has_dt)`. | **Implemented now** and host-tested. Start here for STM32Cube. |
| **Shared C core + model configuration as data** | `../../../outdated/c_runtime`, a compiled-plan data format, and a loader that builds descriptors and arrays for `CsPipelinePlan`. | **Not implemented**. The C core cannot read JSON directly. This needs a format version, operator ID contract, bounds checks, fixed RAM/FIFO limits, address relocation, and explicit failure on invalid data. |

The second path is useful when model **topology** must change without rebuilding firmware. If only coefficients change, current configuration can be updated through the generated `apply_config` API between ticks. Pin and peripheral mapping should remain in a board manifest/adapter outside the model compiler. Generated C fixes table layout and memory sizes; the C compiler, linker, and board code complete STM32-specific optimization.

## 12. C artifact version, memory, and STM32Cube contract

### 12.1. Version 4 artifact

`Pipeline.export_c(directory, symbol)` writes **two source files**, `{symbol}_pipeline.h` and `{symbol}_pipeline.c`. These are compiled with `../../../outdated/c_runtime`; they are **not** a runtime loadable file format. The shared `cs_pipeline.h` defines `CS_C_ARTIFACT_VERSION = 5`. The generated header defines `{SYMBOL}_ARTIFACT_VERSION = 5` and stops compilation with `#error` if the versions differ. `pipeline.cdc_static_layout()["version"]` is a separate version for the Python CDC description.

The artifact version covers the **generator-to-C-runtime contract**: `CsPipelinePlan`/`CsPipeline` layouts, operator and CDC numeric IDs, row-table interpretation and tick phases, and generated function signatures. An incompatible change requires incrementing the version **in both the generator and C header** and rebuilding all generated models and the shared runtime. The check occurs at compile time, not on the MCU at run time; do not mix old `.o`/`.a` objects with a newly generated model.

The header provides numeric `{SYMBOL}_ROW_COUNT`, `_SLOT_COUNT`, `_DOMAIN_ROW_COUNT`, `_DOMAIN_COUNT`, `_POOL_SIZE`, `_NEXT_STATE_COUNT`, `_CONFIG_COUNT`, `_TOP_OUTPUT_COUNT`, `_CDC_CHANNEL_COUNT`, and `_FIFO_SIZE` macros, plus domain IDs and external port slots. For example, `THERMAL_SIL_DOMAIN_PLANT_50HZ` and `THERMAL_SIL_IN_PLANT_50HZ_AMBIENT`. Use these macros rather than hard-coded IDs; `symbol` must be unique within a firmware image.

### 12.1.1. Safe C parameter updates

The version 5 generated header provides `{SYMBOL}_CONFIG_<PATH>` IDs for each parameter. An ID indexes `config_slots[]`; it is **not** a `pool[]` address. Pass `{index, value}` entries to `{symbol}_apply_config()`, with a `float` value. It checks the **entire** batch before changing any slot; invalid values leave every parameter unchanged. `{symbol}_get_config()` reads the current value by the same ID.

```c
#include "thermal_controller_pipeline.h"

CsConfigUpdate changes[] = {
    {THERMAL_CONTROLLER_CONFIG_CONTROLLER_LOOP_PID_KP, 1.2}
};
if (!thermal_controller_apply_config(changes, 1u)) {
    /* Reject the change and retain current coefficients. */
}
float kp;
if (!thermal_controller_get_config(THERMAL_CONTROLLER_CONFIG_CONTROLLER_LOOP_PID_KP, &kp)) {
    /* Invalid ID or runtime. */
}
```

C checks finite `float` values, operator bounds, IDs, duplicate IDs, and pointers. Python rejects values outside the C `float` range before export or update. `count = 0` with `changes = NULL` succeeds as a no-op. The call allocates no memory and adds no model arrays in RAM or flash. Configuration IDs may change when a model is regenerated, so use header macros.

```mermaid
flowchart LR
    A[Application parameters] --> B[apply_config: validate whole batch]
    B -->|success| C[Write configuration slots]
    B -->|failure| D[Keep current configuration]
    C --> E[Next step]
```

`apply_config` validates a whole batch before writing. The caller must run it between ticks in the model's single-owner context. `pool_data()` is a low-level view of the same mutable memory; do not access it concurrently. This API does not read files and is not a configuration loader.

### 12.2. RAM and flash objects

| Area | Objects in `{symbol}_pipeline.c` | Contents |
| --- | --- | --- |
| Mutable RAM | `pool[]`, `next[]`, `cdc_states[]`, `fifo[]`, `CsPipeline runtime` | Signals/configuration/operator state, next state, CDC, and runtime pointers |
| Read-only data, normally flash | `initial[]`, `slots[]`, `rows[]`, `domain_rows[]`, `domains[]`, `config_slots[]`, `top_outputs[]`, `cdc_desc[]`, `CsPipelinePlan plan` | Initial values, slot addresses, graph, and CDC descriptors |

`{SYMBOL}_RAM_OBJECT_BYTES` and `{SYMBOL}_FLASH_OBJECT_BYTES` sum `sizeof` for **all listed objects** using the target C compiler. They include one reserved element for an empty array, for example `fifo[1]` when `FIFO_SIZE = 0`; the runtime count remains zero. `sizeof(CsPipeline)` and `sizeof(CsPipelinePlan)` include ABI-specific pointers and padding. These macros count model object payload, **excluding** shared operator code, IRQ stack, section alignment, startup code, and unrelated firmware data. Check the final `.map` file from STM32Cube for real RAM/flash placement and totals. `const` permits placement in flash, while the linker script makes the final decision.

For the current thermal example, the generated header reports `POOL_SIZE = 53`, `NEXT_STATE_COUNT = 4`, `CDC_CHANNEL_COUNT = 4`, and `FIFO_SIZE = 0`. The RAM macro still counts one reserved `float` for the empty FIFO. The target build's `sizeof` determines the actual byte count.

### 12.3. STM32Cube sequence

1. Build `cs_cdc.c`, `cs_ops.c`, `cs_pipeline.c`, and the generated `{symbol}_pipeline.c`. Add `../../../outdated/c_runtime` and the generated directory to include paths. Link the math library for `cosf/fminf/fmaxf` if the toolchain requires it. Compile all objects for the same architecture, ABI, and artifact version.
2. After HAL/memory setup but **before** enabling control timers or IRQs, call `{symbol}_init()` and require `true`. It checks table bounds/IDs and initializes pool, operator state, and CDC. Do not start the loop if it fails.
3. In the board adapter, pass `CsPortValue` arrays to `{symbol}_step_io(domain, dt, has_dt, inputs, input_count, outputs, output_count)`. It validates the complete input packet, runs one domain and reads outputs in a single **sequential** call. `has_dt=false` uses the schema default; `true` clamps finite `dt` to domain bounds.
4. Give each mutable model instance one owner. An IRQ can deliver input samples through a system queue; the owner drains them and calls `step_io()`. The adapter defines domain order, transport overflow, and missed-tick policy. If multiple tasks must touch one instance, the system layer serializes the complete input/step/output transaction and configuration updates. The C model runtime itself does not know about IRQs, atomics, or an OS. `pool_data()` and `instance()->pool` are owner-only low-level views.
5. Call `{symbol}_reset()` with ticks stopped; it retains live configuration slots. `{symbol}_set_enabled(false)` disables calculation and clears outputs. Use `{symbol}_apply_config()` for parameters between owner ticks.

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

`TableRunner` and `DirectRunner` remain independent semantic checks. Real hierarchical system cuts now use `SchemaCompiler.compile(target_unit=...)`, as described below. The [migration audit](../../migration-audit.ua.md) records the detail.

## 14. Cutting the controller from the SIL environment

In the [thermal schema](../../../config/examples/thermal/thermal_sil.json), `controller` has `unit="controller_mcu"` and `command`, `sensor`, and `plant` have `unit="sil_environment"`. A `unit` labels **which part to compile**; it does not change a timing domain. Compiling without `target_unit` retains the previous full-model Python/C trajectory. The cut below is used for **compiler tests**; firmware uses the separate controller schema in section 15.

```mermaid
flowchart LR
    Setpoint[Target] --> Command[Command]
    Command -- ZOH --> Controller[Controller]
    Controller -- UnitDelay --> Plant[Thermal chamber]
    Plant -- ZOH --> Sensor[Sensor]
    Sensor -- ZOH --> Controller
    Plant --> Temperature[Temperature]
    Controller --> Heater[Heater command]
```

This is **one complete** SIL schema. The test cut temporarily separates the controller from the rest of the graph to check the compiler; it does not prescribe firmware architecture.

```python
from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS

compiler = SchemaCompiler(SCHEMA_DIRS)
controller = compiler.compile("ThermalSil", target_unit="controller_mcu")
environment = compiler.compile("ThermalSil", target_unit="sil_environment")
controller.export_c("generated", symbol="thermal_controller")
```

The controller plan has 3 operators in `control_10hz`. Its cut inputs are `command.out` (target) and `sensor.out.measured` (measurement); outputs are `heater` and its alias `controller.out.heater`. The environment plan has 8 operators across three domains, a cut input `controller.out.heater` to the plant, a cut output `sensor.out.measured`, and **one internal CDC** from plant to sensor. Links wholly outside the selected unit are excluded. An unknown `target_unit` now raises a compilation error instead of creating an empty plan.

`test_boundary_cut.py` feeds the controller the environment signals in the same event order as the full model and compares **61 controller ticks** against the full Python `Pipeline` and generated C. It also compares the environment cut with the full model and C throughout the scenario. The test itself transfers signals across the cut. A CDC channel crossing the cut is not automatically retained in either separate plan. In particular, `controller → plant` uses `unit_delay`: the test holds the previous value, commits it on the producer tick, and supplies it to the consumer. Feeding the current `heater` value instead changes the plant trajectory. For ordinary SIL execution, use **one complete** `ThermalSil` plan, which already contains every CDC channel.

The separate `Boundary`, `ControlModel`, and `slice_model` APIs were removed after dependency review. On the actual hierarchical `ThermalSil` graph, the old `slice_model` returned an empty slice because it did not expand referenced library schemas. `SlicedModel` remains as the input of reference `DirectRunner` and `TableRunner` tests. **Python API change:** imports of the removed names no longer work; use `SchemaCompiler.compile(target_unit=...)` for a real schema cut.

The compiler compacts `pool[]` **only when `target_unit` is set**, after flattening and ordering the graph. It collects slots used by operator rows, configuration, state, ports, and internal CDC, sorts their old addresses, and renumbers them from zero. The same mapping rewrites rows, domain indices, external ports, CDC descriptors, and initial values. Signal names outside the cut are dropped, so `probe()` no longer resolves them. Compiling the full model without `target_unit` preserves its previous layout.

For `ThermalSil`, `POOL_SIZE` is **53** for the full model, **10** for the test controller cut, and **19** for the test environment cut. The `float pool[]` array alone would therefore use **172** and **136 fewer bytes**, respectively, on an MCU with 4-byte floats; the immutable `initial[]` array also shrinks in flash. These numbers do not describe the separate `ThermalControllerFirmware` schema. Account for other objects with `{SYMBOL}_RAM_OBJECT_BYTES` and the target build's `.map` file. Numeric C port addresses change: use the generated header macros. A `snapshot()` contains the compact pool and can only be restored into a plan with the same layout. Tests cover Python/C trajectories of both cuts, the internal CDC, and `snapshot/restore`.

Cut contract: an **external adapter** implements CDC links between different units. `plan.boundary_cdc` and the `boundary_cdc` field of `inspect --unit` list each link's direction, external port, source, destination, domains, mode, initial value, and FIFO capacity. The adapter implements `zoh`, `unit_delay`, `fifo`, or `pulse`, supplies the cut input before the consumer tick, and receives the cut output after the producer tick. An empty `plan.cdc_links` means the cut has no **internal** CDC; inspect `boundary_cdc` for required external transport. `test_boundary_cut.py` checks all four modes and their metadata.

## 15. One C controller plan in STM32Cube

The firmware example uses the separate **complete controller schema** `../../../outdated/config`. Compiling it yields one C plan: fixed operator, slot, and CDC tables, initial values, and mutable runtime state. The application decides when to call its domain; the plan itself is neither a scheduler nor a HAL wrapper.

```mermaid
flowchart LR
    HAL[HAL: target and temperature] --> Board[thermal_controller_board_tick]
    Board --> Pool[Input slots of C plan]
    Pool --> Step[thermal_controller_step]
    Step --> Heater[Heater output slot]
    Heater --> Board
    Board --> HAL
    Tuning[New kp, ki, i_limit] --> Apply[board_apply_pid]
    Apply -. next tick .-> Board
```

Export `thermal_controller_pipeline.c/.h` and add them, `../../../outdated/c_runtime`, `cs_ops.c`, `cs_pipeline.c`, and `../../../outdated/stm32cube` to the STM32Cube project. Add their header directories to the include path. Supply target and temperature readers plus a heater writer through `ThermalControllerBoardIo`; call `thermal_controller_board_init(...)`, then `thermal_controller_board_tick()` from a 10 Hz task. A timer may wake that task but should not run the model in its IRQ. The wrapper reads inputs, writes generated input slots, steps the domain, and sends the heater output to the application. On failure it drives the output to zero and returns `false`. `thermal_controller_board_reset()` resets model state and output. The application owns concrete HAL calls, pin mapping, and IRQ setup.

If samples arrive in an IRQ, add `../../../outdated/system`, `../../../outdated/stm32cube`, and `casf-runtime` instead of calling the board tick from the interrupt. The first file provides a model-independent single-producer queue and single-owner callback; the second binds it to thermal samples. Initialize the owner and caller-provided static queue storage before enabling the IRQ. The sole producer calls `thermal_controller_owner_push_isr()` with a complete target and measurement pair. The sole model task calls `thermal_controller_owner_poll()` and owns PID updates and reset. Queue capacity is `storage_slots - 1`; `RT_FULL` rejects the new sample, so the application must record or handle missed ticks. The model's internal FIFO keeps its own drop-oldest semantics. Do not access generated `pool[]`, board model functions, or configuration from the IRQ or a second task while this owner is active. Multiple independent IRQ producers need separate SPSC queues or a single aggregator, with domain ordering decided by the application. A host POSIX concurrency test covers this contract; target ISR safety, STM32 plus FreeRTOS support, timing, and memory placement still require board validation.

When the application changes coefficients, call `thermal_controller_board_apply_pid(kp, ki, i_limit)` **after** `thermal_controller_board_init()` and **between** `thermal_controller_board_tick()` calls. The wrapper sends all three values as one `CsConfigUpdate[]` using generated IDs. `false` means the entire update was rejected (including `NaN` or `i_limit < 0`); the previous configuration remains active and the controller keeps running. A rejected tuning request does not automatically turn off the heater; the application decides how to respond. `thermal_controller_board_reset()` clears dynamic state but keeps the last accepted coefficients.

```c
if (!thermal_controller_board_init(&io)) { /* initialization error */ }
/* After the current tick and before the next one: */
if (!thermal_controller_board_apply_pid(0.4, 0.0, 2.0)) {
    /* Keep prior coefficients and report the rejection. */
}
/* At the next 10 Hz tick: */
if (!thermal_controller_board_tick()) { /* I/O or execution error */ }
```

The function does not lock: if another task or IRQ calls `tick`, the application must serialize the **whole** `apply_pid` call and tick with the same synchronization. It accepts numbers directly and does not load configuration files. The host `test_thermal_controller_board.py` compares Python/C before and after the update, a rejected batch, and `reset()`.

This example has **one** schema and **one** plan. The `ThermalSil` cut in section 14 only tests the compiler; this board integration needs no inter-plan adapter. See section 12 for artifact and memory contracts, and inspect the target build's `.map` file for actual placement.
