# Model formats and C integration

[Українська версія](model-serialization.ua.md) · [User guide](user-guide.md) · [Developer guide](developer-guide.md)

## JSON and YAML definitions and checkpoints

`load_pipeline()` reads JSON and YAML (`.yaml` or `.yml`) through the same schema decoder. A model and its composite definitions can use different input formats. Keep a single source for each model. [ThermalSil](../config/examples/thermal/thermal_sil.yaml) uses YAML for comments. Model export stores schema data in JSON. Comments stay in the YAML source.

`serialize_model()` writes the expanded model under `{"format": "casf-model", "version": 1, "model": ...}`. It includes the hierarchy, typed ports, links, CDC, timing, parameters, and declared initial state. A running session's `snapshot()` also captures live operator state, channel queues, and values.

```python
from casf_control import (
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
from casf_control import Relay, StructType, load_pipeline

sample_type = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


class TemperatureRelay(Relay):
    input_types = output_types = {"sample": sample_type}


types = {"Relay": TemperatureRelay}
schema = "config/examples/temperature_sample/sampling.json"
session = load_pipeline(schema, resolve_type=types.get).start()
sample = {"temperature": 24.0, "valid": True}
session.step({"raw": sample}, domain="plant_50hz")
assert session.step(domain="sensor_25hz")["measured"] == sample
assert session.read_signal("TemperatureSampling.sensor.sample.valid") is True
```

## Static C

A Python session's `export_c(output, symbol)` writes a header, source file, and a copy of the portable runtime. Compile the model with `cs_execution.c`, `cs_cdc.c`, `cs_operators.c`, and `cs_value.c`, or link the installed `libcasf_control.a`. C artifact version 14 is checked against `CS_C_ARTIFACT_VERSION`; regenerate model C after a version change. The generated header exposes domain IDs, port slots, `*_TYPE_IN_*` and `*_TYPE_OUT_*` constants, config indices, and the session entry points. [Host demo](../examples/pid_gain_host.c) · [Build from source](user-guide.md#5-generate-and-run-c) · [Install the runtime](../README.md#run-a-model).

Both C formats carry `f32`, `f64`, `i32`, `u32`, `bool`, and flat structures with up to 10 scalar fields and 24 packed bytes. The C port type records each field's scalar type and position. Field names and named type checks belong to the Python model. Arithmetic and PID use `f32`; `Relay` copies a sample of its declared type without conversion. Each C slot and FIFO entry holds one `CsValue` by value.

## Load a table in C

The optional loader uses `export_node_schema()` output. Allocate a `CsSchemaSession`, the buffers described by `CsSchemaStorage`, and one `CsNodeTarget` per leaf in domain and execution order. Pass the bytes and live storage to `cs_schema_session_load()`. The resulting plan borrows names from the payload. Keep the payload, nodes, and storage alive for the session. Use separate payload storage, node targets, and work buffers to stage replacement of a live model.

The [file-loading demo](../examples/pid_gain_csn_host.c) uses two static targets in PID/Gain order, three slots, and one domain. For `.csn` v7, reserve `CsFloatField` and name-pointer arrays in `CsSchemaStorage.config`, `config_names`, and `config_capacity`. The loader binds parameter entries to live values through `CsNodeSchema.parameter`; the usual config APIs then work for loaded models. The loader also accepts v6, which has no enumerable or updateable parameter table.

```bash
python3 examples/export_c.py
cc -std=c11 -ffp-contract=off -I c_runtime examples/pid_gain_csn_host.c \
  c_runtime/cs_execution.c c_runtime/cs_cdc.c c_runtime/cs_operators.c \
  c_runtime/cs_node_schema.c c_runtime/cs_value.c -lm -o build/pid_gain/pid_gain_csn
./build/pid_gain/pid_gain_csn build/pid_gain/control.csn
```

Both C demos print `command=2.5`. Use `cs_schema_session_domain()` and `cs_schema_session_port()` for named bindings and `cs_execution_session_step()` to advance one domain. `cs_execution_session_signal_count()` and `signal_info()` enumerate slot names and types. `config_count()` and `config_info()` enumerate parameter paths, current values, and constraints. Names borrow plan/schema storage. Feed buffered model inputs between ticks with `cs_execution_session_set_input()`. Reload the schema to reinitialize a loaded model's nodes.

`export_manifest(model, path)` writes `casf-control-manifest` JSON version 1 with a model fingerprint, domains, typed ports and signals, producer/consumer domains for signals, parameter paths, and CDC routes. Ship it beside the C artifact or `.csn` generated from the same model. The fingerprint is SHA-256 of the canonical serialized model.

| Contract | PID → Gain | TemperatureSample |
| --- | --- | --- |
| Slot type | `CS_VALUE_F32` | `SAMPLING_TYPE_IN_RAW` |
| Value constructor | `cs_f32(error)` | `cs_value_decode(…)` |
| Runtime descriptor | `CsPidType`, `CsGainType` | `CsRelayType` |
| Loader descriptor | `CsPidSchema`, `CsGainSchema` | `CsRelaySchema` |
| Host test | [PID/Gain reloading](../tests/test_c_node_table.py) | [Structured slots and ZOH](../tests/test_c_temperature_graph.py) |

Use Python's `encode_sample(dtype, sample)` and C's `cs_value_decode(port_type, bytes, length, &sample)` when the wire contract uses this packed little-endian encoding. For the temperature example the payload contains four bytes for `f32` followed by one byte for `bool`. The decoder checks the exact size, finite floats, and bool bytes of `0` or `1`. Use `cs_value_field(&sample, index, &field)` to read a structured field by index.

### Binary layout of .csn v7

The `CSN\x07` signature is followed by model and deployment unit names and six `u16` counts for domains, inputs, outputs, instructions, slots, and channels. Blocks describe domains, boundary channels, output names and slots, signal names and slot types, internal CDC, and parameter metadata. The parameter block starts with a `u16` entry count; each entry contains its full path, node index, field name, and constraint flag. Node records follow in domain and execution order. The loader remains backward-compatible with v6, whose parameter table is absent. Names are NUL-terminated and numeric fields are little-endian.

Slot types are `u32`. The scalar codes are `1` for `f32`, `2` for `f64`, `3` for `i32`, `4` for `u32`, and `5` for `bool`. A structured code sets bit 31 and stores the scalar codes in three-bit groups starting at the least significant bit. A CDC record includes its link ID, mode, slots, domains, capacity, and initial value encoded as a type code followed by its payload. External inputs encode source domain `65535`. [Encoder](../src/casf_control/compiler/node_schema.py) · [Loader](../c_runtime/cs_node_schema.c).
