import json
import math
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from test_cdc_parity import compiled_pipeline
from test_generated_pipeline_c import compile_generated


SCHEMA = {
    "id": "Safety", "domains": {"tick": {"dt": 0.1, "max_dt": 0.2}},
    "in": {"x": "f32"}, "out": {"y": "f32"},
    "nodes": [
        {"id": "gain", "type": "Gain", "domain": "tick"},
        {"id": "integrator", "type": "Integrator", "domain": "tick"},
        {"id": "clamp", "type": "Clamp", "domain": "tick"},
    ],
    "links": [
        {"from": "in.x", "to": "gain.in"},
        {"from": "gain.out", "to": "integrator.in"},
        {"from": "integrator.out", "to": "clamp.in"},
        {"from": "clamp.out", "to": "out.y"},
    ],
}


class StepSafetyTests(unittest.TestCase):
    def test_python_rejects_nonfinite_inputs_dt_results_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "safety.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("Safety")
            self.assertAlmostEqual(pipe.step(index="tick", inputs={"x": 0.5})["y"], 0.05)
            state_slot = pipe.plan.state_slot_names["integrator.state.val"]
            state_before = pipe.state.pool[state_slot]

            for dt in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(dt=dt), self.assertRaisesRegex(ValueError, "finite number"):
                    pipe.step(index="tick", dt=dt, inputs={"x": 0.5})
                self.assertEqual(pipe.state.pool[state_slot], state_before)
                self.assertEqual(pipe.probe("out.y"), 0.0)

            for value in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "finite number"):
                    pipe.step(index="tick", inputs={"x": value})
                self.assertEqual(pipe.state.pool[state_slot], state_before)
                self.assertEqual(pipe.probe("out.y"), 0.0)

            pipe.apply_config({"gain.k": 1e38})
            with self.assertRaisesRegex(ValueError, "C float"):
                pipe.step(index="tick", inputs={"x": 1e38})
            self.assertEqual(pipe.state.pool[state_slot], state_before)
            self.assertEqual(pipe.probe("out.y"), 0.0)

            pipe.apply_config({"gain.k": 1.0})
            pipe.state.pool[state_slot] = float("nan")
            with self.assertRaisesRegex(ValueError, "finite number"):
                pipe.step(index="tick", inputs={"x": 0.5})
            self.assertEqual(pipe.probe("out.y"), 0.0)
            pipe.reset()
            self.assertAlmostEqual(pipe.step(index="tick", inputs={"x": 0.5})["y"], 0.05)

    def test_python_restores_consumed_cdc_sample_after_failed_tick(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            pipe = compiled_pipeline({"type": "fifo", "init": -1.0, "capacity": 2}, directory)
            pipe.step(index="fast", inputs={"x": 2.0})
            channel_before = pipe.state.channels[0].snapshot()
            pipe.state.pool[pipe.plan.cfg_slot_names["consumer.k"]] = float("nan")
            with self.assertRaisesRegex(ValueError, "finite number"):
                pipe.step(index="slow")
            self.assertEqual(pipe.state.channels[0].snapshot(), channel_before)
            self.assertEqual(pipe.probe("out.y"), 0.0)
            pipe.state.pool[pipe.plan.cfg_slot_names["consumer.k"]] = 1.0
            self.assertEqual(pipe.step(index="slow")["y"], 2.0)

    def test_generated_c_rejects_nonfinite_input_dt_and_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "safety.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("Safety")
            step, reset, pool, _ = compile_generated(pipe, directory, "safety")
            index = pipe.indices["tick"]
            input_slot = index.in_ports["x"]
            output_slot = index.out_ports["y"]
            state_slot = pipe.plan.state_slot_names["integrator.state.val"]
            pool[input_slot] = 0.5
            self.assertTrue(step(0, 0.0, False))
            state_before = pool[state_slot]

            for value in (float("nan"), float("inf"), -float("inf")):
                with self.subTest(input=value):
                    pool[input_slot] = value
                    self.assertFalse(step(0, 0.0, False))
                    self.assertEqual(pool[output_slot], 0.0)
                    self.assertEqual(pool[state_slot], state_before)
                with self.subTest(dt=value):
                    pool[input_slot] = 0.5
                    self.assertFalse(step(0, value, True))
                    self.assertEqual(pool[output_slot], 0.0)
                    self.assertEqual(pool[state_slot], state_before)

            pool[state_slot] = math.nan
            self.assertFalse(step(0, 0.0, False))
            self.assertEqual(pool[output_slot], 0.0)
            reset()
            pool[input_slot] = 0.5
            self.assertTrue(step(0, 0.0, False))


if __name__ == "__main__":
    unittest.main()
