import json
import tempfile
import unittest
from pathlib import Path

from control_model.execution.plan import ResolvedLeaf, ResolvedWire, SlicedModel
from control_model.compiler.schema import SchemaCompiler
from control_model.model.schema import Domain
from control_model.execution.runners import DirectRunner, TableRunner
from control_model.simulation.recorder import FlightRecorder


def sliced_model(spec):
    return SlicedModel(
        "CdcParity",
        {"fast": Domain("fast", dt=0.01), "slow": Domain("slow", dt=0.02)},
        [
            ResolvedLeaf("producer", "Gain", "fast", {"k": 1.0}, {}, {}),
            ResolvedLeaf("consumer", "Gain", "slow", {"k": 1.0}, {}, {}),
        ],
        [ResolvedWire("producer.out.out", "consumer.in.in", spec)],
        ["producer.in.in"], ["consumer.out.out"],
    )


def compiled_pipeline(spec, directory):
    schema = {
        "id": "CdcParity",
        "domains": {"fast": {"dt": 0.01}, "slow": {"dt": 0.02}},
        "in": {"x": "f32"}, "out": {"y": "f32"},
        "nodes": [
            {"id": "producer", "type": "Gain", "domain": "fast", "params": {"k": 1.0}},
            {"id": "consumer", "type": "Gain", "domain": "slow", "params": {"k": 1.0}},
        ],
        "links": [
            {"from": "in.x", "to": "producer.in"},
            {"from": "producer.out", "to": "consumer.in", "cdc": spec},
            {"from": "consumer.out", "to": "out.y"},
        ],
    }
    Path(directory, "cdc.json").write_text(json.dumps(schema), encoding="utf-8")
    return SchemaCompiler(directory).compile("CdcParity")


class CdcParityTests(unittest.TestCase):
    def test_all_channel_modes_and_restore(self):
        expected_first_read = {"zoh": 1.0, "unit_delay": -5.0, "fifo": 1.0, "pulse": 1.0}
        expected_after_two_writes = {"zoh": 3.0, "unit_delay": 2.0, "fifo": 2.0, "pulse": 3.0}
        expected_next_read = {"zoh": 3.0, "unit_delay": 2.0, "fifo": 3.0, "pulse": -5.0}
        for mode in expected_after_two_writes:
            spec = {"type": mode, "init": -5.0, "capacity": 2}
            with tempfile.TemporaryDirectory() as directory:
                runners = [DirectRunner(sliced_model(spec)), TableRunner(sliced_model(spec)), compiled_pipeline(spec, directory)]
                for runner in runners:
                    with self.subTest(mode=mode, runner=type(runner).__name__):
                        is_pipeline = type(runner).__name__ == "Pipeline"

                        def fast(value):
                            if is_pipeline:
                                runner.step(index="fast", inputs={"x": value})
                            else:
                                runner.step_domain("fast", inputs={"producer.in.in": value})

                        def slow():
                            if is_pipeline:
                                return runner.step(index="slow")["y"]
                            return runner.step_domain("slow")["consumer.out.out"]

                        self.assertEqual(slow(), -5.0)
                        fast(1.0)
                        self.assertEqual(slow(), expected_first_read[mode])
                        fast(2.0)
                        fast(3.0)
                        saved = runner.snapshot()
                        self.assertIsInstance(json.dumps(saved), str)
                        self.assertEqual(slow(), expected_after_two_writes[mode])
                        self.assertEqual(slow(), expected_next_read[mode])
                        runner.restore(saved)
                        self.assertEqual(slow(), expected_after_two_writes[mode])
                        self.assertEqual(slow(), expected_next_read[mode])
                        fast(4.0)
                        self.assertEqual(slow(), 3.0 if mode == "unit_delay" else 4.0)
                        runner.reset()
                        self.assertEqual(slow(), -5.0)

    def test_fifo_overflow_drops_oldest_and_pulse_keeps_latest(self):
        for mode in ("fifo", "pulse"):
            spec = {"type": mode, "capacity": 2, "init": -5.0}
            with tempfile.TemporaryDirectory() as directory:
                runners = [DirectRunner(sliced_model(spec)), TableRunner(sliced_model(spec)), compiled_pipeline(spec, directory)]
                for runner in runners:
                    with self.subTest(mode=mode, runner=type(runner).__name__):
                        for value in (1.0, 2.0, 3.0):
                            if type(runner).__name__ == "Pipeline":
                                runner.step(index="fast", inputs={"x": value})
                            else:
                                runner.step_domain("fast", inputs={"producer.in.in": value})
                        def read():
                            if type(runner).__name__ == "Pipeline":
                                return runner.step(index="slow")["y"]
                            return runner.step_domain("slow")["consumer.out.out"]
                        expected = (2.0, 3.0) if mode == "fifo" else (3.0, -5.0)
                        self.assertEqual((read(), read()), expected)

    def test_flight_recorder_rewinds_channel_state(self):
        with tempfile.TemporaryDirectory() as directory:
            pipe = compiled_pipeline({"type": "fifo", "capacity": 2, "init": -5.0}, directory)
            recorder = FlightRecorder(pipe, [])
            pipe.step(index="fast", inputs={"x": 1.0})
            recorder.record(0.01, "fast")
            pipe.step(index="fast", inputs={"x": 2.0})
            self.assertEqual(pipe.step(index="slow")["y"], 1.0)
            recorder.rewind_to(0.01)
            self.assertEqual(pipe.step(index="slow")["y"], 1.0)
            self.assertEqual(pipe.step(index="slow")["y"], 1.0)


if __name__ == "__main__":
    unittest.main()
