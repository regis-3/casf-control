# Execution and C generation

[Manual index](manual.md) · [Українською](../ua/manual-execution.ua.md)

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

`axis_ctrl_step(domain, dt, true)` uses the supplied bounded `dt`; `false` uses the schema default or zero. `axis_ctrl_reset()` restores signals, operator state, and CDC while retaining live configuration values. Generated arrays have static size and no heap allocation in the tick. The compiler validates initial schema parameters before C export (section 10); live parameters should use the generated `apply_config` function, which validates the batch before writing. On a real STM32, execution time, RAM/flash use, interrupt priorities, and synchronization still need system-level validation.

## 7. Thermal chamber SIL example

The active example is [thermal_sil.json](../../../config/examples/thermal/thermal_sil.json). The reusable `ClampedPI` and `ThermalController` live in `config/library/controllers/`, `ThermalChamber` in `plants/`, and `TemperatureSensor` in `sensors/`. `SchemaCompiler` receives those three library directories and `config/examples/thermal/`. A nested override changes `controller.loop.pid.kp` from `0.65` to `0.9`.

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

`Pipeline.step()` rejects nonfinite or out-of-range `f32` inputs, `dt`, operator outputs, and next state. A failed tick raises `ValueError` for numeric faults, restores the previous pool and CDC channels, and sets exposed outputs to zero. Correct externally corrupted state or call `reset()` before the next tick. `test_step_safety.py` checks this behavior in Python and generated C.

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

The same rules now apply to `Pipeline.apply_config({...})` while the Python model runs. It accepts **configuration slot paths** from `get_config()` and numeric values only (no booleans or strings). It checks finiteness, C `float` range, and operator constraints. Unknown paths or invalid values raise `ValueError` naming the parameter or operator. The whole mapping is checked **before writing**: on failure no parameter changes; on success the method returns the count of updated parameters. `restore()` likewise rejects a snapshot with invalid configuration slots before replacing `pool[]`. `reset()` retains accepted live parameters.

```python
pipeline.apply_config({"controller.loop.pid.kp": 1.2})  # returns 1
pipeline.apply_config({"controller.loop.pid.i_limit": 0.0})  # valid boundary
# i_limit = -1.0 raises ValueError and leaves the previous configuration intact.
```

This API updates an existing `Pipeline`; there is no runtime configuration file loader. Editing `pipeline.state.pool` directly bypasses validation. For C, the generated `{symbol}_apply_config()` validates the same numeric range and operator bounds and applies a batch atomically; firmware should use it instead of writing parameter slots in `pool[]`. Generated C contains the initial parameters fixed at compilation, not live Python values.
