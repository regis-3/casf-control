import json
import unittest

from control_model import (Adder, CdcSpec, ExecutionSession, Gain, Integrator, Node,
                           NodeSpec, Pipeline, StructType, build_pipeline,
                           deserialize_model, expanded_graph, serialize_model, slice_unit)
from control_model.cdc import FifoChannel


def crossing(mode, *, capacity=2):
    model = Pipeline("crossing", inputs=("x",), outputs=("y",))
    model.domains = {"fast": {}, "slow": {}}
    producer = Gain("producer")
    producer.domain = "fast"
    consumer = Gain("consumer")
    consumer.domain = "slow"
    model.add(producer, inputs={"in": "in.x"})
    model.add(consumer)
    cdc = {"type": mode, "init": -5.0}
    if mode == "fifo":
        cdc["capacity"] = capacity
    model.connect("producer.out", "consumer.in", cdc=cdc)
    model.expose("y", "consumer.out")
    return model


class CdcExecutionTests(unittest.TestCase):
    def test_structured_zoh_keeps_one_sample_and_named_fields(self):
        sample_type = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})

        class Relay(Node):
            type_name = "Relay"
            input_ports = output_ports = ("sample",)
            input_types = output_types = {"sample": sample_type}

            def step(self, sample, *, dt):
                return sample

        initial = {"temperature": 22.0, "valid": False}
        spec = NodeSpec.from_dict({
            "id": "thermal", "types": {sample_type.name: dict(sample_type.fields)},
            "in": {"sample": sample_type.name}, "out": {"measured": sample_type.name},
            "nodes": [
                {"id": "plant", "type": "Relay", "domain": "fast", "unit": "environment"},
                {"id": "sensor", "type": "Relay", "domain": "slow", "unit": "receiver"},
            ],
            "links": [
                {"from": "in.sample", "to": "plant.sample"},
                {"from": "plant.sample", "to": "sensor.sample", "cdc": {"type": "zoh", "init": initial}},
                {"from": "sensor.sample", "to": "out.measured"},
            ],
        })
        lookup = {"Relay": Relay}.get
        model = build_pipeline(spec, resolve_type=lookup)
        definition = serialize_model(model)
        restored = deserialize_model(definition, resolve_type=lookup)
        self.assertEqual(serialize_model(restored), definition)
        self.assertEqual(expanded_graph(restored)["types"], {sample_type.name: dict(sample_type.fields)})
        session = ExecutionSession(restored)
        self.assertEqual(session.step({}, 0.04, domain="slow")["measured"], initial)

        sample = {"temperature": 24.0, "valid": True}
        session.step({"sample": sample}, 0.02, domain="fast")
        sample["temperature"] = 0.0
        checkpoint = json.loads(json.dumps(session.snapshot()))
        result = session.step({}, 0.04, domain="slow")["measured"]
        self.assertEqual(result, {"temperature": 24.0, "valid": True})
        result["valid"] = False
        self.assertIs(session.read_signal("thermal.sensor.sample.valid"), True)
        self.assertEqual(session.read_signal("thermal.sensor.sample.temperature"), 24.0)
        publication = next(event for event in reversed(session.events) if event["kind"] == "cdc_read")
        self.assertEqual(publication["value"], {"temperature": 24.0, "valid": True})

        session.step({"sample": {"temperature": 25.0, "valid": False}}, 0.02, domain="fast")
        session.restore(checkpoint)
        self.assertEqual(session.step({}, 0.04, domain="slow")["measured"], publication["value"])
        previous = session.snapshot()
        with self.assertRaisesRegex(ValueError, r"input sample\.valid.*bool"):
            session.step({"sample": {"temperature": 26.0, "valid": 1}}, 0.02, domain="fast")
        self.assertEqual(session.snapshot(), previous)
        receiver = slice_unit(model, "receiver")
        received = deserialize_model(serialize_model(receiver), resolve_type=lookup)
        self.assertEqual(received.boundary_cdc, receiver.boundary_cdc)
        self.assertEqual(received.boundary_cdc[0].dtype, sample_type)

    def test_latch_is_zoh_alias_and_rejects_fifo_capacity(self):
        session = ExecutionSession(crossing("latch"))
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], -5.0)
        session.step({"x": 3.0}, 0.01, domain="fast")
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 3.0)
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 3.0)
        with self.assertRaisesRegex(ValueError, "capacity is only valid for fifo"):
            CdcSpec("latch", capacity=2)

    def test_typed_samples_survive_table_execution_and_restore(self):
        port_types = {"enabled": "bool", "count": "u32", "reading": "f64"}

        class Relay(Node):
            input_ports = output_ports = tuple(port_types)
            input_types = output_types = port_types

            def step(self, *inputs, dt):
                return inputs

        model = Pipeline("typed", inputs=port_types, outputs=port_types)
        producer, consumer = Relay("producer"), Relay("consumer")
        producer.domain, consumer.domain = "fast", "slow"
        model.add(producer, inputs={port: f"in.{port}" for port in port_types})
        model.add(consumer)
        for port in port_types:
            spec = CdcSpec("fifo", init=True if port == "enabled" else None)
            model.connect(f"producer.{port}", f"consumer.{port}", cdc=spec)
            model.expose(port, f"consumer.{port}")

        session = ExecutionSession(model)
        self.assertIs(session.step({}, 0.02, domain="slow")["enabled"], True)
        sample = {"enabled": False, "count": 2**32 - 1, "reading": 1e100}
        session.step(sample, 0.01, domain="fast")
        saved = json.loads(json.dumps(session.snapshot()))
        result = session.step({}, 0.02, domain="slow")
        self.assertIs(result["enabled"], False)
        self.assertIs(type(result["count"]), int)
        self.assertEqual(result, sample)
        session.restore(saved)
        self.assertEqual(session.step({}, 0.02, domain="slow"), sample)
        session.rewind(1)
        self.assertEqual(session.snapshot(), saved)
        invalid = session.snapshot()
        flag_channel = next(channel for channel in invalid["channels"].values()
                            if channel["buffer"][0] is False)
        flag_channel["buffer"][0] = 1
        with self.assertRaisesRegex(ValueError, "bool"):
            session.restore(invalid)
        self.assertEqual(session.snapshot(), saved)
        with self.assertRaisesRegex(ValueError, "u32"):
            session.step({**sample, "count": True}, 0.01, domain="fast")

    def test_fifo_snapshots_copy_structured_python_samples(self):
        channel = FifoChannel({"values": []}, capacity=2)
        sample = {"values": [7]}
        channel.write(sample)
        sample["values"].append(8)
        saved = channel.snapshot()
        result = channel.read()
        self.assertEqual(result, {"values": [7]})
        result["values"].clear()
        self.assertEqual(channel.read(), {"values": [7]})
        channel.restore(saved)
        self.assertEqual(channel.read(), {"values": [7]})

    def test_rejects_mismatched_ports_on_cdc_link(self):
        model = crossing("fifo")
        model.children["consumer"].input_types = {"in": "bool"}
        with self.assertRaisesRegex(ValueError, r"producer\.out \(f32\).*consumer\.in \(bool\)"):
            ExecutionSession(model)

    def test_channel_modes_and_restore(self):
        expected = {
            "zoh": (1.0, 3.0, 3.0),
            "unit_delay": (-5.0, 2.0, 2.0),
            "fifo": (1.0, 2.0, 3.0),
            "pulse": (1.0, 3.0, -5.0),
        }
        for mode, (first, after_writes, next_read) in expected.items():
            with self.subTest(mode=mode):
                session = ExecutionSession(crossing(mode))
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], -5.0)
                session.step({"x": 1.0}, 0.01, domain="fast")
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], first)
                session.step({"x": 2.0}, 0.01, domain="fast")
                session.step({"x": 3.0}, 0.01, domain="fast")
                saved = session.snapshot()
                json.dumps(saved)
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], after_writes)
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], next_read)
                session.restore(saved)
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], after_writes)
                self.assertEqual(session.step({}, 0.02, domain="slow")["y"], next_read)

    def test_fifo_overflow_rewind_and_failure_restore_queue(self):
        session = ExecutionSession(crossing("fifo"))
        for value in (1.0, 2.0, 3.0):
            session.step({"x": value}, 0.01, domain="fast")
        checkpoint = session.snapshot()
        channel = next(iter(checkpoint["channels"].values()))
        self.assertEqual(channel["buffer"], [2.0, 3.0])
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 2.0)
        session.rewind(1)
        self.assertEqual(session.snapshot(), checkpoint)
        parameter = f"{session.pipeline.id}.consumer.k"
        session.apply_config({parameter: 2e38})
        with self.assertRaisesRegex(ValueError, "finite f32"):
            session.step({}, 0.02, domain="slow")
        self.assertEqual(session.snapshot(), {
            **checkpoint, "parameters": {**checkpoint["parameters"], parameter: 2e38},
        })
        session.apply_config({parameter: 1.0})
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 2.0)
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 3.0)

    def test_same_domain_feedback_uses_channel_state(self):
        model = Pipeline("loop", inputs=("x",), outputs=("y",))
        model.add(Adder("sum"))
        model.add(Integrator("i"), inputs={"in": "sum.out"})
        model.connect("in.x", "sum.in1")
        model.connect("i.out", "sum.in2", cdc={"type": "unit_delay", "init": 0.0})
        model.expose("y", "i.out")
        session = ExecutionSession(model)
        self.assertEqual(session.step({"x": 1.0}, 1.0)["y"], 1.0)
        self.assertEqual(session.step({"x": 1.0}, 1.0)["y"], 3.0)
        session.rewind(1)
        self.assertEqual(session.step({"x": 1.0}, 1.0)["y"], 3.0)

    def test_nested_model_round_trip_keeps_channel_on_parent_link(self):
        root = Pipeline("root", inputs=("x",), outputs=("y",))
        root.domains = {"fast": {}, "slow": {}}
        producer = Pipeline("producer", inputs=("x",), outputs=("y",))
        producer.domain = "fast"
        producer.add(Gain("scale", k=2.0), inputs={"in": "in.x"})
        producer.expose("y", "scale.out")
        consumer = Pipeline("consumer", inputs=("x",), outputs=("y",))
        consumer.domain = "slow"
        consumer.add(Gain("scale"), inputs={"in": "in.x"})
        consumer.expose("y", "scale.out")
        root.add(producer, inputs={"x": "in.x"})
        root.add(consumer)
        root.connect("producer.y", "consumer.x", cdc={"type": "fifo", "capacity": 2})
        root.expose("y", "consumer.y")
        restored = deserialize_model(serialize_model(root), resolve_type={"Gain": Gain}.get)
        session = ExecutionSession(restored)
        session.step({"x": 4.0}, 0.01, domain="fast")
        self.assertEqual(session.step({}, 0.02, domain="slow")["y"], 8.0)
        self.assertEqual(len(session.snapshot()["channels"]), 1)


if __name__ == "__main__":
    unittest.main()
