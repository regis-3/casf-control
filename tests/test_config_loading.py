import ctypes
import json
import math
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from casf_control import (Adder, Clamp, ExecutionSession, Gain, Integrator,
                           PID, Pipeline, Relay, StructType, Subtractor, UnitDelay,
                           deserialize_model, encode_sample, expanded_graph, export_node_schema, load_pipeline, serialize_model,
                           slice_unit)
from casf_control.models.schema import NodeSpec
from casf_control.runtime.cdc import create_channel


CONFIG = Path(__file__).resolve().parents[1] / "config"
TYPES = {cls.type_name: cls for cls in (Adder, Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}


class ValuePayload(ctypes.Union):
    _fields_ = [("f32", ctypes.c_float), ("f64", ctypes.c_double),
                ("i32", ctypes.c_int32), ("u32", ctypes.c_uint32), ("bool", ctypes.c_bool),
                ("fields", ctypes.c_uint8 * 24)]


class CValue(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_uint32), ("payload", ValuePayload)]


class PortValue(ctypes.Structure):
    _fields_ = [("slot", ctypes.c_uint32), ("sample", CValue)]

    def __init__(self, slot, value):
        super().__init__(slot, CValue(1, ValuePayload(f32=value)))

    @property
    def value(self):
        return self.sample.payload.f32


class ConfigUpdate(ctypes.Structure):
    _fields_ = [("index", ctypes.c_uint32), ("value", ctypes.c_float)]


class ConfigLoadingTests(unittest.TestCase):
    def test_links_accept_explicit_endpoint_groups(self):
        spec = NodeSpec.from_dict({
            "id": "grouped_links",
            "in": {"yaw": "f32", "pitch": "f32"},
            "out": {"yaw": "f32", "pitch": "f32"},
            "links": [{
                "from": ["in.yaw", "in.pitch"],
                "to": ["out.yaw", "out.pitch"],
            }],
        })
        self.assertEqual(
            [(link.source, link.destination) for link in spec.links],
            [("in.yaw", "out.yaw"), ("in.pitch", "out.pitch")],
        )

    def test_explicit_endpoint_groups_must_have_equal_sizes(self):
        with self.assertRaisesRegex(ValueError, "same number"):
            NodeSpec.from_dict({
                "id": "bad_grouped_links",
                "links": [{"from": ["in.yaw", "in.pitch"], "to": ["out.yaw"]}],
            })

    def test_domain_activation_contract_is_validated(self):
        spec = NodeSpec.from_dict({
            "id": "activation_model",
            "domains": {
                "manual": {"activation": {"kind": "manual"}},
                "clock": {"activation": {"kind": "clock", "frequency_hz": 100}},
                "event": {"activation": {"kind": "event", "event": "imu.sample_ready"}},
            },
        })
        self.assertEqual(spec.domains["clock"]["activation"]["frequency_hz"], 100)
        with self.assertRaisesRegex(ValueError, "activation.event is required"):
            NodeSpec.from_dict({"id": "bad", "domains": {"event": {"activation": {"kind": "event"}}}})

    def test_signal_units_are_validated_and_exported(self):
        model = Pipeline("units", inputs=("error",), outputs=("command",))
        model.add(Gain("gain", k=2.0), inputs={"in": "in.error"})
        model.expose("command", "gain.out")
        model.signal_units = {
            "in.error": "rad",
            "units.gain.out": "mA",
        }
        graph = expanded_graph(model)
        self.assertEqual(graph["units"]["in.error"], "rad")
        broken = Pipeline("broken", inputs=("x",), outputs=("y",))
        broken.add(Gain("gain"), inputs={"in": "in.x"})
        broken.expose("y", "gain.out")
        broken.signal_units = {"missing": "rad"}
        self.assertIn("unknown signals", expanded_graph(broken)["resolution_error"])

    def _compile_c(self, session, harness=None):
        build = tempfile.TemporaryDirectory()
        self.addCleanup(build.cleanup)
        header, source = session.export_c(build.name, "cs_test")
        library = Path(build.name, "model.so")
        runtime = sorted((source.parent / "c_runtime").glob("*.c"))
        if harness is None:
            runtime = [path for path in runtime if path.name != "cs_node_schema.c"]
        sources = [source]
        if harness is not None:
            extra = source.parent / "firmware.c"
            extra.write_text(harness, encoding="utf-8")
            sources.append(extra)
        compiled = subprocess.run([
            "cc", "-std=c11", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
            "-shared", "-fPIC", *map(str, sources + runtime), "-lm", "-o", str(library),
        ], capture_output=True, text=True)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        constants = {name: int(value) for name, value in re.findall(
            r"^#define CS_TEST_(\w+) (\d+)u$", header.read_text(), re.MULTILINE
        )}
        c_model = ctypes.CDLL(str(library))
        c_model.cs_test_init.argtypes = []
        c_model.cs_test_init.restype = ctypes.c_bool
        self.assertTrue(c_model.cs_test_init())
        c_model.cs_test_step_io.restype = ctypes.c_bool
        c_model.cs_test_step_io.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_bool,
                                            ctypes.POINTER(PortValue), ctypes.c_uint32,
                                            ctypes.POINTER(PortValue), ctypes.c_uint32]
        return c_model, constants

    def test_scalar_relay_and_cdc_share_the_python_slot_types(self):
        initial = {"f32": 0.25, "f64": 1e100, "i32": -2**31, "u32": 2**32 - 1, "bool": True}
        samples = {"f32": 0.1, "f64": -1e100, "i32": 2**31 - 1, "u32": 0, "bool": False}
        ports = {dtype: dtype for dtype in initial}
        model = Pipeline("TypedSignals", ports, ports)
        for dtype in ports:
            relay = type("TypedRelay", (Relay,), {"input_types": {"sample": dtype},
                                                 "output_types": {"sample": dtype}})
            producer = model.add(relay(f"source_{dtype}"))
            node = model.add(relay(f"relay_{dtype}"))
            model.connect(f"in.{dtype}", f"{producer.id}.sample")
            model.connect(f"{producer.id}.sample", f"{node.id}.sample", cdc={"type": "zoh", "init": initial[dtype]})
            model.connect(f"{node.id}.sample", f"out.{dtype}")
        session = model.start()
        c_model, constants = self._compile_c(session, """
#include "c_runtime/cs_node_schema.h"

enum { PORTS = 5, ROWS = 10, SLOTS = 20, CHANNELS = 5 };
static CsSchemaSession schema;
static CsNode nodes[ROWS];
static CsInstruction instructions[ROWS];
static uint32_t instruction_inputs[ROWS * CS_MAX_NODE_INPUTS];
static uint32_t rows[ROWS], inputs[PORTS], outputs[PORTS];
static CsDomainDesc domains[1];
static const char *names[SLOTS];
static CsValueType types[SLOTS];
static CsValue pool[SLOTS], pending[SLOTS];
static CsCdcDesc channels[CHANNELS];
static CsCdcState states[CHANNELS], pending_states[CHANNELS];

bool load_typed_schema(const uint8_t *data, size_t length) {
    CsNodeTarget targets[ROWS];
    for (size_t i = 0; i < ROWS; ++i)
        targets[i] = (CsNodeTarget){.node = &nodes[i], .schema = &CsRelaySchema, .size = sizeof(CsNode)};
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = rows, .instruction_capacity = ROWS,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = sizeof instruction_inputs / sizeof instruction_inputs[0],
        .domains = domains, .domain_capacity = 1,
        .signal_names = names, .slot_types = types, .pool = pool, .pending_pool = pending,
        .slot_capacity = SLOTS, .input_slots = inputs, .input_capacity = PORTS,
        .output_slots = outputs, .output_capacity = PORTS,
        .channels = channels, .states = states, .pending_states = pending_states, .channel_capacity = CHANNELS,
    };
    return cs_schema_session_load(&schema, data, length, targets, ROWS, &storage);
}

bool run_typed_schema(uint32_t domain, float dt, bool has_dt, const CsPortValue *in,
                      uint32_t input_count, CsPortValue *out, uint32_t output_count) {
    return cs_execution_session_step(&schema.execution, domain, dt, has_dt, in, input_count, out, output_count);
}
""")
        with tempfile.TemporaryDirectory() as directory:
            payload = export_node_schema(model, Path(directory, "typed.csn")).read_bytes()
        data = ctypes.create_string_buffer(payload)
        c_model.load_typed_schema.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        c_model.load_typed_schema.restype = ctypes.c_bool
        self.assertTrue(c_model.load_typed_schema(data, len(payload)))
        c_model.run_typed_schema.argtypes = c_model.cs_test_step_io.argtypes
        c_model.run_typed_schema.restype = ctypes.c_bool

        def compare(frame):
            inputs = (PortValue * len(frame))()
            for (dtype, sample), item in zip(frame.items(), inputs):
                kind = constants[f"TYPE_IN_{dtype.upper()}"]
                item.slot = constants[f"IN_{dtype.upper()}"]
                item.sample = CValue(kind, ValuePayload(**{dtype: sample}))
            reference = session.step(frame, 1.0)
            for step in (c_model.cs_test_step_io, c_model.run_typed_schema):
                outputs = (PortValue * len(ports))()
                for dtype, output in zip(ports, outputs):
                    output.slot = constants[f"OUT_{dtype.upper()}"]
                self.assertTrue(step(constants["DOMAIN_DEFAULT"], 1.0, True,
                                     inputs, len(inputs), outputs, len(outputs)))
                for dtype, output in zip(ports, outputs):
                    self.assertEqual(output.sample.kind, constants[f"TYPE_OUT_{dtype.upper()}"])
                    self.assertEqual(getattr(output.sample.payload, dtype), reference[dtype])

        compare(initial)
        compare(samples)
        compare({})
        packet = StructType("DriveFrame", {"delta": "i32", "count": "u32", "valid": "bool", "gain": "f64"})
        self.assertEqual(encode_sample(packet, {"delta": -1, "count": 2, "valid": True, "gain": 0.5}),
                         bytes.fromhex("ff ff ff ff 02 00 00 00 01 00 00 00 00 00 00 e0 3f"))
        large = StructType("Large", {f"value{i}": "f64" for i in range(4)})
        with self.assertRaisesRegex(ValueError, "24 bytes"):
            encode_sample(large, {name: 0.0 for name, _ in large.fields})

    def test_energy_meter_runs_from_json(self):
        model = load_pipeline(CONFIG / "examples/energy/energy_meter.json", resolve_type=TYPES.get)
        graph = expanded_graph(model)
        self.assertEqual({node["path"] for node in graph["nodes"]},
                         {"EnergyMeter", "EnergyMeter.accumulate", "EnergyMeter.to_kj"})
        session = ExecutionSession(model)
        self.assertAlmostEqual(session.step({"power_w": 100.0}, 0.1)["energy_j"], 10.0)
        self.assertAlmostEqual(session.step({"power_w": 100.0}, 0.1)["energy_kj"], 0.02)
        self.assertAlmostEqual(model.children["accumulate"].value, 20.0)
        session.rewind(1)
        self.assertAlmostEqual(model.children["accumulate"].value, 10.0)

    def test_thermal_sil_updates_pid_between_ticks_and_rewinds_config(self):
        path = CONFIG / "examples/thermal/thermal_sil.yaml"
        session = load_pipeline(path, resolve_type=TYPES.get).start()
        c_model, constants = self._compile_c(session)
        c_apply = c_model.cs_test_apply_config
        c_apply.argtypes = [ctypes.POINTER(ConfigUpdate), ctypes.c_uint32]
        c_apply.restype = ctypes.c_bool
        c_get = c_model.cs_test_get_config
        c_get.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
        c_get.restype = ctypes.c_bool
        c_model.cs_test_tick.restype = ctypes.c_uint32

        pid = "ThermalSil.controller.loop.pid"
        kp, ki = f"{pid}.kp", f"{pid}.ki"
        kp_index = constants["CONFIG_THERMALSIL_CONTROLLER_LOOP_PID_KP"]
        ki_index = constants["CONFIG_THERMALSIL_CONTROLLER_LOOP_PID_KI"]

        def c_parameter(index):
            value = ctypes.c_float()
            self.assertTrue(c_get(index, ctypes.byref(value)))
            return value.value

        def step(domain, inputs=None):
            inputs = inputs or {}
            frame = session.step(inputs, domain=domain)
            c_inputs = (PortValue * len(inputs))(*(PortValue(constants[f"IN_{name.upper()}"], value)
                                                    for name, value in inputs.items()))
            c_outputs = (PortValue * len(frame))(*(PortValue(constants[f"OUT_{name.upper()}"], 0.0)
                                                    for name in frame))
            self.assertTrue(c_model.cs_test_step_io(constants[f"DOMAIN_{domain.upper()}"], 0.0, False,
                                                   c_inputs, len(inputs), c_outputs, len(frame)))
            self.assertEqual(frame, {name: output.value for name, output in zip(frame, c_outputs)})
            return frame

        self.assertEqual(step("command_irq", {"setpoint": 23.0})["target"], 23.0)
        self.assertEqual(step("sensor_25hz")["measured"], 22.0)
        self.assertAlmostEqual(step("control_10hz")["heater"], 0.912)
        self.assertAlmostEqual(step("plant_50hz", {"ambient": 20.0})["temperature"], 21.994, delta=1e-6)
        before = json.loads(json.dumps(session.snapshot()))
        old_state = session.inspect(pid)["state"]
        self.assertAlmostEqual(old_state["integral"], 0.012)

        for key, bad in ((ki, math.nan), (ki, True), (ki, 1e40), (f"{pid}.i_limit", -1.0),
                         (f"{pid}.integral", 0.0)):
            with self.subTest(python_update=key, value=bad):
                with self.assertRaises(ValueError):
                    session.apply_config({kp: 0.4, key: bad})
                self.assertEqual(session.snapshot(), before)
        for index, bad in ((ki_index, math.nan), (kp_index, 0.2), (constants["CONFIG_COUNT"], 1.0)):
            updates = (ConfigUpdate * 2)(ConfigUpdate(kp_index, 0.4), ConfigUpdate(index, bad))
            self.assertFalse(c_apply(updates, len(updates)))
            self.assertAlmostEqual(c_parameter(kp_index), 0.9)
            self.assertAlmostEqual(c_parameter(ki_index), 0.12)

        updates = (ConfigUpdate * 2)(ConfigUpdate(kp_index, 0.4), ConfigUpdate(ki_index, 0.0))
        self.assertEqual(session.apply_config({kp: 0.4, ki: 0.0}), 2)
        self.assertTrue(c_apply(updates, len(updates)))
        self.assertAlmostEqual(c_parameter(kp_index), 0.4)
        self.assertEqual(c_parameter(ki_index), 0.0)
        self.assertEqual(c_model.cs_test_tick(), before["tick"])
        changed = session.snapshot()
        self.assertEqual(changed, {**before, "parameters": {**before["parameters"], kp: 0.4, ki: 0.0}})
        self.assertAlmostEqual(step("control_10hz")["heater"], 0.412)
        self.assertEqual(session.inspect(pid)["state"]["integral"], old_state["integral"])
        step("plant_50hz", {"ambient": 20.0})

        session.rewind(2)
        self.assertEqual(session.snapshot(), before)
        self.assertAlmostEqual(session.step(domain="control_10hz")["heater"], 0.924)
        session.restore(changed)
        self.assertEqual(session.snapshot(), changed)
        invalid = json.loads(json.dumps(before))
        invalid["nodes"]["controller"]["loop"]["pid"]["integral"] = "invalid"
        with self.assertRaises(ValueError):
            session.restore(invalid)
        self.assertEqual(session.snapshot(), changed)
        legacy = {key: value for key, value in before.items() if key != "parameters"}
        session.restore(legacy)
        self.assertEqual(session.snapshot(), changed)
        self.assertAlmostEqual(session.step(domain="control_10hz")["heater"], 0.412)

    def test_thermal_sil_trajectory_matches_in_python_and_c(self):
        path = CONFIG / "examples/thermal/thermal_sil.yaml"
        model = load_pipeline(path, resolve_type=TYPES.get)
        graph = expanded_graph(model)
        paths = {node["path"] for node in graph["nodes"]}
        self.assertIn("ThermalSil.controller.loop.pid", paths)
        self.assertIn("ThermalSil.plant.temperature_state", paths)
        self.assertEqual(len([link for link in graph["links"] if link["cdc"]]), 4)
        self.assertEqual(model.children["controller"].unit, "controller_mcu")

        slices = [slice_unit(model, unit).start() for unit in ("controller_mcu", "sil_environment")]
        local = {domain: part for part in slices for domain in part.table.domains}
        incoming, outgoing = {}, {}
        for part in slices:
            for edge in part.pipeline.boundary_cdc:
                ends = incoming if edge.direction == "input" else outgoing
                ends[edge.source, edge.destination] = edge
        self.assertEqual(incoming.keys(), outgoing.keys())
        channels = {key: create_channel(edge.config, edge.dtype, str(key)) for key, edge in incoming.items()}
        split_outputs = {}

        session = ExecutionSession(model)

        c_model, constants = self._compile_c(session, r"""
#include "c_runtime/cs_runtime.h"
#include "c_runtime/cs_node_schema.h"

#define TARGET(value, descriptor) { .node = (CsNode *)&value, .schema = &descriptor, .size = sizeof value }

static CsGain command, heat, loss;
static CsNode error, ambient_delta, net_heat;
static CsPid pid;
static CsClamp limit;
static CsUnitDelay sample, held_temperature;
static CsIntegrator temperature_state;
static CsSchemaSession session;
static CsInstruction instructions[11];
static uint32_t instruction_inputs[11 * CS_MAX_NODE_INPUTS];
static uint32_t domain_rows[11], inputs[2], outputs[4];
static CsDomainDesc domains[4];
static const char *names[17];
static CsValue pool[17], pending_pool[17];
static CsValueType slot_types[17];
static CsCdcDesc channels[4];
static CsCdcState states[4], pending_states[4];
static CsFloatField config[32];
static const char *config_names[32];

bool load_spi_schema(const uint8_t *data, size_t bytes) {
    const CsNodeTarget targets[] = {
        TARGET(command, CsGainSchema),
        TARGET(error, CsSubtractorSchema), TARGET(pid, CsPidSchema), TARGET(limit, CsClampSchema),
        TARGET(sample, CsUnitDelaySchema),
        TARGET(ambient_delta, CsSubtractorSchema), TARGET(heat, CsGainSchema),
        TARGET(loss, CsGainSchema), TARGET(net_heat, CsSubtractorSchema),
        TARGET(temperature_state, CsIntegratorSchema), TARGET(held_temperature, CsUnitDelaySchema),
    };
    const CsSchemaStorage storage = {
        .instructions = instructions, .domain_rows = domain_rows, .instruction_capacity = 11,
        .instruction_inputs = instruction_inputs,
        .instruction_input_capacity = sizeof instruction_inputs / sizeof instruction_inputs[0],
        .domains = domains, .domain_capacity = 4,
        .signal_names = names, .slot_types = slot_types, .pool = pool, .pending_pool = pending_pool, .slot_capacity = 17,
        .input_slots = inputs, .input_capacity = 2, .output_slots = outputs, .output_capacity = 4,
        .channels = channels, .states = states, .pending_states = pending_states, .channel_capacity = 4,
        .config = config, .config_names = config_names, .config_capacity = 32,
    };
    if (!cs_schema_session_load(&session, data, bytes, targets, 11, &storage)) return false;
    uint32_t slot;
    return cs_schema_session_port(&session, false, "ambient", &slot) && slot == inputs[1] &&
           cs_schema_session_port(&session, true, "temperature", &slot) &&
           !cs_schema_session_port(&session, true, "missing", &slot);
}

bool run_spi_model(uint32_t domain, float dt, bool has_dt,
                   const CsPortValue *inputs, uint32_t input_count,
                   CsPortValue *outputs, uint32_t output_count) {
    return cs_execution_session_step(&session.execution, domain, dt, has_dt,
                                     inputs, input_count, outputs, output_count);
}
""")
        self.assertEqual(constants["CDC_COUNT"], 4)
        with tempfile.TemporaryDirectory() as directory:
            payload = export_node_schema(model, Path(directory, "thermal.csn")).read_bytes()
            self.assertEqual(payload[:4], b"CSN\x09")
        data = ctypes.create_string_buffer(payload)
        c_model.load_spi_schema.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        c_model.load_spi_schema.restype = ctypes.c_bool
        self.assertFalse(c_model.load_spi_schema(data, len(payload) - 1))
        self.assertTrue(c_model.load_spi_schema(data, len(payload)))
        c_model.run_spi_model.argtypes = c_model.cs_test_step_io.argtypes
        c_model.run_spi_model.restype = ctypes.c_bool

        def step(domain, inputs):
            frame = session.step(inputs, domain=domain)
            for key, edge in outgoing.items():
                if edge.producer_domain == domain:
                    channels[key].commit()
            part = local[domain]
            adapted = {**inputs, **{edge.port: channels[key].read() for key, edge in incoming.items()
                                   if edge.consumer_domain == domain}}
            result = part.step(adapted, domain=domain)
            for key, edge in outgoing.items():
                if edge.producer_domain == domain:
                    channels[key].write(result[edge.port])
            split_outputs.update({name: value for name, value in result.items() if name in model.output_ports})
            self.assertEqual(split_outputs, frame, (tick, domain))
            names = tuple(frame)
            c_inputs = (PortValue * len(inputs))(*(
                PortValue(constants[f"IN_{name.upper()}"], value) for name, value in inputs.items()
            ))
            c_outputs = (PortValue * len(names))(*(
                PortValue(constants[f"OUT_{name.upper()}"], 0.0) for name in names
            ))
            domain_id = constants[f"DOMAIN_{domain.upper()}"]
            for run in (c_model.cs_test_step_io, c_model.run_spi_model):
                self.assertTrue(run(domain_id, 0.0, False, c_inputs, len(c_inputs), c_outputs, len(c_outputs)),
                                (run.__name__, tick, domain))
                for name, actual in zip(names, c_outputs):
                    self.assertEqual(actual.value, frame[name], (run.__name__, tick, domain, name))
            return frame

        commands = {0: 26.0, 100: 24.0, 200: 21.0}
        checkpoints = {}
        for tick in range(301):
            if tick in commands:
                step("command_irq", {"setpoint": commands[tick]})
            if tick % 5 == 0:
                step("control_10hz", {})
            if tick % 2 == 0:
                step("sensor_25hz", {})
            frame = step("plant_50hz", {"ambient": 20.0 if tick < 150 else 19.0})
            if tick in (0, 2, 4, 5, 100, 200, 300):
                checkpoints[tick] = frame

        self.assertEqual(session.tick, 516)
        snapshot = session.snapshot()
        self.assertIn("ThermalSil.controller.loop.pid", snapshot["node_paths"])
        self.assertAlmostEqual(snapshot["signals"]["ThermalSil.plant.temperature_state.out"],
                               checkpoints[300]["temperature"])
        self.assertEqual(checkpoints[0]["heater"], 1.0)
        self.assertAlmostEqual(checkpoints[0]["temperature"], 21.994, delta=1e-5)
        self.assertEqual(checkpoints[2]["measured"], 22.0)
        self.assertAlmostEqual(checkpoints[4]["measured"], 21.988018, delta=1e-5)
        self.assertGreater(checkpoints[5]["temperature"], checkpoints[4]["temperature"])
        self.assertAlmostEqual(checkpoints[100]["heater"], -0.610241774, delta=1e-5)
        self.assertEqual(checkpoints[200]["heater"], -1.0)
        self.assertAlmostEqual(checkpoints[300]["temperature"], 21.048131969, delta=1e-5)

    def test_fifo_overflow_and_pulse_consumption_agree_in_python_and_c(self):
        model = Pipeline("crossing", ("x",), ("fifo", "pulse"))
        model.domains = {"fast": {}, "slow": {}}
        model.add(producer := Gain("producer"), inputs={"in": "in.x"})
        producer.domain = "fast"
        for mode in ("fifo", "pulse"):
            model.add(consumer := Gain(mode))
            consumer.domain = "slow"
            cdc = {"type": mode, "init": -5.0}
            if mode == "fifo":
                cdc["capacity"] = 2
            model.connect("producer.out", f"{mode}.in", cdc=cdc)
            model.expose(mode, f"{mode}.out")

        session = model.start()
        c_model, constants = self._compile_c(session)
        fast, slow = constants["DOMAIN_FAST"], constants["DOMAIN_SLOW"]

        def write(sample):
            session.step({"x": sample}, domain="fast")
            port = PortValue(constants["IN_X"], sample)
            self.assertTrue(c_model.cs_test_step_io(fast, 0.0, False, ctypes.byref(port), 1, None, 0))

        def read(fifo, pulse):
            outputs = (PortValue * 2)(PortValue(constants["OUT_FIFO"], 0.0),
                                      PortValue(constants["OUT_PULSE"], 0.0))
            self.assertTrue(c_model.cs_test_step_io(slow, 0.0, False, None, 0, outputs, len(outputs)))
            self.assertEqual(session.step(domain="slow"), {"fifo": fifo, "pulse": pulse})
            self.assertEqual((outputs[0].value, outputs[1].value), (fifo, pulse))

        read(-5.0, -5.0)
        for sample in (1.0, 2.0, 3.0):
            write(sample)
        read(2.0, 3.0)
        read(3.0, -5.0)
        read(3.0, -5.0)
        write(4.0)
        read(4.0, 4.0)
        read(4.0, -5.0)

    def test_failed_tick_preserves_fifo_input_and_named_signals(self):
        model = Pipeline("filter", inputs=("sample", "bias"), outputs=("raw", "filtered"))
        model.domains = {"producer": {"dt": 0.0}, "consumer": {"dt": 0.5, "min_dt": 0.25}}
        producer = Gain("producer")
        producer.domain = "producer"
        model.add(producer, inputs={"in": "in.sample"})
        reader = Gain("reader")
        reader.domain = "consumer"
        model.add(reader)
        model.connect("producer.out", "reader.in", cdc={"type": "fifo", "capacity": 2})

        accumulator = Integrator("accumulate")
        accumulator.domain = "consumer"
        model.add(accumulator, inputs={"in": "reader.out"})
        result = Adder("result")
        result.domain = "consumer"
        model.add(result, inputs={"in1": "accumulate.out", "in2": "in.bias"})
        model.expose("raw", "reader.out")
        model.expose("filtered", "result.out")
        session = ExecutionSession(model)
        c_model, constants = self._compile_c(session)

        class Fault(ctypes.Structure):
            _fields_ = [("status", ctypes.c_int), ("domain", ctypes.c_char_p),
                        ("node", ctypes.c_char_p), ("signal", ctypes.c_char_p)]

        c_model.cs_test_last_fault.restype = Fault
        c_model.cs_test_tick.restype = ctypes.c_uint32
        c_model.cs_test_read_signal.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_float)]
        c_model.cs_test_read_signal.restype = ctypes.c_bool

        def c_step(domain, frame, *, dt=None):
            inputs = (PortValue * len(frame))(*(
                PortValue(constants[f"IN_{name.upper()}"], value) for name, value in frame.items()
            ))
            outputs = (PortValue * 2)(PortValue(constants["OUT_RAW"], -123.0),
                                      PortValue(constants["OUT_FILTERED"], -123.0))
            output_count = 2 if domain == "consumer" else 0
            ok = c_model.cs_test_step_io(constants[f"DOMAIN_{domain.upper()}"],
                                         0.0 if dt is None else dt, dt is not None,
                                         inputs, len(inputs), outputs, output_count)
            return ok, tuple(output.value for output in outputs[:output_count])

        self.assertEqual(c_step("consumer", {}), (False, (-123.0, -123.0)))
        with self.assertRaises(ValueError):
            session.step({}, domain="consumer")
        self.assertEqual(c_step("consumer", {"bias": 0.0}), (True, (0.0, 0.0)))
        self.assertEqual(session.step({"bias": 0.0}, domain="consumer"), {"raw": 0.0, "filtered": 0.0})
        for sample in (2e38, 4.0):
            self.assertTrue(c_step("producer", {"sample": sample})[0])
            session.step({"sample": sample}, domain="producer")

        saved = session.snapshot()
        for dt in (-1.0, float("nan"), float("inf")):
            self.assertEqual(c_step("consumer", {}, dt=dt), (False, (-123.0, -123.0)))
            with self.assertRaises(ValueError):
                session.step({}, dt, domain="consumer")

        self.assertEqual(c_step("consumer", {"bias": 3e38}), (False, (-123.0, -123.0)))
        fault = c_model.cs_test_last_fault()
        self.assertEqual((fault.domain, fault.node, fault.signal),
                         (b"consumer", b"filter.result", b"filter.result.out"))
        with self.assertRaises(ValueError):
            session.step({"bias": 3e38}, domain="consumer")
        self.assertEqual(session.snapshot(), saved)
        self.assertEqual(c_model.cs_test_tick(), session.tick)
        value = ctypes.c_float(-1.0)
        self.assertTrue(c_model.cs_test_read_signal(b"in.bias", ctypes.byref(value)))
        self.assertEqual(value.value, 0.0)
        self.assertTrue(c_model.cs_test_read_signal(b"filter.accumulate.out", ctypes.byref(value)))
        self.assertEqual(value.value, 0.0)

        for dt, expected_raw in ((None, ctypes.c_float(2e38).value), (0.125, 4.0)):
            expected = session.step({}, dt, domain="consumer")
            self.assertEqual(expected["raw"], expected_raw)
            self.assertEqual(c_step("consumer", {}, dt=dt), (True, (expected_raw, expected["filtered"])))
        self.assertEqual(c_model.cs_test_tick(), session.tick)

    def test_pid_state_and_derivative_agree_in_python_and_c(self):
        model = Pipeline("controller", inputs=("error",), outputs=("command",))
        model.add(PID("pid", kp=1, ki=0.5, kd=0.25, i_limit=0.25, d_tau=0.5,
                      initial_integral=0.125, initial_previous_error=1), inputs={"in": "in.error"})
        model.add(Gain("amp", k=2.0), inputs={"in": "pid.out"})
        model.expose("command", "amp.out")
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        session = ExecutionSession(restored)
        c_model, constants = self._compile_c(ExecutionSession(model))

        class Params(ctypes.Structure):
            _fields_ = [(name, ctypes.c_float) for name in ("kp", "ki", "kd", "i_limit", "d_tau")]

        class State(ctypes.Structure):
            _fields_ = [(name, ctypes.c_float) for name in ("integral", "previous_error", "derivative")]

        c_pid = c_model.cs_pid_step
        c_pid.argtypes = [ctypes.c_float, ctypes.c_float, ctypes.POINTER(Params), ctypes.POINTER(State)]
        c_pid.restype = ctypes.c_float
        params = Params(1, 0.5, 0.25, 0.25, 0.5)
        state = State(0.125, 1, 0)

        def c_command(error, dt):
            c_input = PortValue(constants["IN_ERROR"], error)
            c_output = PortValue(constants["OUT_COMMAND"], 0)
            ok = c_model.cs_test_step_io(
                constants["DOMAIN_DEFAULT"], dt, True, ctypes.byref(c_input), 1, ctypes.byref(c_output), 1
            )
            return ok, c_output.value

        for error, dt, expected in [(1, 0.5, 1.25), (3, 0.5, 3.75), (2, 0, 2.75), (-1, 0.5, -1.75)]:
            with self.subTest(error=error, dt=dt):
                if error == -1:
                    # PID computes a pending state, then Gain overflows.
                    self.assertFalse(c_command(2e38, 2.0)[0])
                self.assertEqual(session.step({"error": error}, dt)["command"], 2 * expected)
                self.assertEqual(c_command(error, dt), (True, 2 * expected))
                self.assertEqual(c_pid(error, dt, ctypes.byref(params), ctypes.byref(state)), expected)
                self.assertEqual(restored.children["pid"].snapshot(), {
                    "integral": state.integral, "previous_error": state.previous_error,
                    "derivative": state.derivative,
                })
        previous = bytes(state)
        self.assertTrue(math.isnan(c_pid(float("nan"), 0.5, ctypes.byref(params), ctypes.byref(state))))
        self.assertEqual(bytes(state), previous)
        c_model.cs_test_reset.argtypes = []
        c_model.cs_test_reset.restype = None
        c_model.cs_test_reset()
        self.assertEqual(c_command(1, 0.5), (True, 2.5))

    def test_library_composite_expands_with_parameter_overrides(self):
        schema = {
            "id": "Root", "in": {"error": "f32"}, "out": {"command": "f32"},
            "nodes": [{"id": "controller", "type": "ParallelPI",
                       "params": {"p.k": 2.0, "i.gain": 0.5}}],
            "links": [{"from": "in.error", "to": "controller.error"},
                      {"from": "controller.command", "to": "out.command"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "root.json"
            path.write_text(json.dumps(schema), encoding="utf-8")
            model = load_pipeline(path, resolve_type=TYPES.get, search_paths=(CONFIG / "library",))
        paths = {item["path"] for item in expanded_graph(model)["nodes"]}
        self.assertIn("Root.controller.i", paths)
        session = ExecutionSession(model)
        self.assertAlmostEqual(session.step({"error": 2.0}, 0.1)["command"], 4.1, places=6)


if __name__ == "__main__":
    unittest.main()
