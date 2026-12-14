# Model formats and C integration

[Українська версія](model-serialization.ua.md) · [User guide](user-guide.md) · [Developer guide](developer-guide.md)

## JSON and YAML definitions and checkpoints

`load_pipeline()` reads JSON and YAML (`.yaml` or `.yml`) through the same schema decoder. A model and its composite definitions can use different input formats. Keep a single source for each model. [ThermalSil](../config/examples/thermal/thermal_sil.yaml) uses YAML for comments. Model export stores schema data in JSON. Comments stay in the YAML source.

`serialize_model()` writes the expanded model under `{"format": "casf-model", "version": 1, "model": ...}`. It includes the hierarchy, typed ports, links, CDC, timing, parameters, and declared initial state. A running session's `snapshot()` also captures live operator state, channel queues, and values.

```python
from control_model import (
    Clamp, Gain, Integrator, PID, Subtractor, UnitDelay,
    deserialize_model, load_pipeline, serialize_model,
)

types = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}
model = load_pipeline("config/examples/thermal/thermal_sil.yaml", resolve_type=types.get)
payload = serialize_model(model).encode("utf-8")
received = deserialize_model(payload, resolve_type=types.get)
assert received.id == "ThermalSil"
```

Use `save_model()` to write a JSON document directly to a file. The recipient supplies its own class lookup. The Python port types are `f32`, `f64`, `i32`, `u32`, `bool`, and named structures with scalar fields. Both ends of a link must agree on the type.

### Grouped ports and structured samples

```json
{
  "from": "ctrl.[cmd_yaw, cmd_pitch]",
  "to": "plant.[cmd_yaw, cmd_pitch]",
  "cdc": {"type": "unit_delay", "init": 0.0}
}
```

Source and destination lists must have the same length. The decoder connects corresponding positions and creates a separate CDC channel for each pair. Serialization writes the expanded links. A link's CDC configuration lives in `links[].cdc`. `expanded_graph()` exposes channels as separate elements for visualization.

The [temperature example](../config/examples/temperature_sample/sampling.json) defines `TemperatureSample` with `temperature: f32` and `valid: bool`. An application node declares this port using `StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})` in `input_types` or `output_types`. The two fields move together through a slot or channel. When `cdc.init` is omitted, scalar fields start at their corresponding zero or `false`.

```python
from control_model import TemperatureRelay, load_pipeline

types = {"Relay": TemperatureRelay}
schema = "config/examples/temperature_sample/sampling.json"
session = load_pipeline(schema, resolve_type=types.get).start()
sample = {"temperature": 24.0, "valid": True}
session.step({"raw": sample}, domain="plant_50hz")
assert session.step(domain="sensor_25hz")["measured"] == sample
assert session.read_signal("TemperatureSampling.sensor.sample.valid") is True
```

## Static C

A Python session's `export_c(output, symbol)` writes a header, source file, and a copy of the portable runtime. Compile the model source with `cs_execution.c`, `cs_operators.c`, and `cs_cdc.c`. Both C formats support `f32` and `TemperatureSample`. The static header exposes domain and port IDs, config indices, and `*_init()`, `*_step_io()`, `*_apply_config()`, and `*_last_fault()`. The [host demo](../examples/pid_gain_host.c) builds and executes this form. See the [build command](user-guide.md#5-generate-and-run-c).

## Load a table in C

The optional loader uses `export_node_schema()` output. Allocate a `CsSchemaSession`, the buffers described by `CsSchemaStorage`, and one `CsNodeTarget` per leaf in domain and execution order. Pass the bytes and live storage to `cs_schema_session_load()`. The resulting plan borrows names from the payload. Keep the payload, nodes, and storage alive for the session. Use separate payload storage, node targets, and work buffers to stage replacement of a live model.

The [file-loading demo](../examples/pid_gain_csn_host.c) uses two static targets in PID/Gain order, three slots, and one domain. From the repository root, build it and pass the generated file.

```bash
python3 examples/export_c.py
cc -std=c11 -ffp-contract=off -I c_runtime examples/pid_gain_csn_host.c \
  c_runtime/cs_execution.c c_runtime/cs_cdc.c c_runtime/cs_operators.c \
  c_runtime/cs_node_schema.c -lm -o build/pid_gain/pid_gain_csn
./build/pid_gain/pid_gain_csn build/pid_gain/control.csn
```

Both C demos print `command=2.5`. Use `cs_schema_session_domain()` and `cs_schema_session_port()` for named bindings and `cs_execution_session_step()` to advance one domain. Feed buffered model inputs between ticks with `cs_execution_session_set_input()`. Reload the schema to reinitialize a loaded model's nodes. The loader takes parameters from the schema when it initializes each target. The generated static parameter-update table belongs to the static export.

| Contract | PID → Gain | TemperatureSample |
| --- | --- | --- |
| Slot type | `CS_VALUE_F32` | `CS_VALUE_TEMPERATURE` |
| Value constructor | `cs_f32(error)` | `cs_temperature(sample)` |
| Runtime descriptor | `CsPidType`, `CsGainType` | `CsTemperatureRelayType` |
| Loader descriptor | `CsPidSchema`, `CsGainSchema` | `CsTemperatureRelaySchema` |
| Host test | [PID/Gain reloading](../tests/test_c_node_table.py) | [Structured slots and ZOH](../tests/test_c_temperature_graph.py) |

The temperature payload on the wire has four little-endian `f32` bytes and one byte for `valid` with value `0` or `1`. `encode_temperature_sample()` produces it in Python. `cs_temperature_sample_decode()` checks its length, temperature finiteness, and validity flag in C.

### Binary layout of .csn v5

The `CSN\x05` signature is followed by model and deployment unit names and six `u16` counts for domains, inputs, outputs, instructions, slots, and channels. Blocks describe domains, boundary channels, output names and slots, signal names and slot types, internal CDC, and node records. Node records appear in domain and execution order. Names are NUL-terminated and numeric fields are little-endian.

Slot type `1` means `f32` and `2` means `TemperatureSample`. A CDC record includes its link ID, mode, slots, domains, capacity, and typed initial value. External inputs encode source domain `65535`. For details, see the [encoder](../src/control_model/compiler/node_schema.py) and [loader](../c_runtime/cs_node_schema.c).
