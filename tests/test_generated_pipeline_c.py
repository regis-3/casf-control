import ctypes
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler.schema import SchemaCompiler
from control_model.execution.operators import OPS
from test_cdc_parity import compiled_pipeline


ROOT = Path(__file__).resolve().parent.parent
C_SOURCES = [ROOT / "c_runtime" / name for name in (
    "control_model_cdc.c", "control_model_ops.c", "control_model_pipeline.c"
)]


def compile_generated(pipe, directory, symbol="test_model"):
    header, source = pipe.export_c(directory, symbol)
    library = Path(directory, "libmodel.so")
    subprocess.run([
        "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
        "-I", str(ROOT / "c_runtime"), "-I", str(directory),
        *(str(path) for path in C_SOURCES), str(source), "-lm", "-o", str(library),
    ], check=True, capture_output=True, text=True)
    c = ctypes.CDLL(str(library))
    init = getattr(c, f"{symbol}_init")
    init.restype = ctypes.c_bool
    step = getattr(c, f"{symbol}_step")
    step.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_bool]
    step.restype = ctypes.c_bool
    reset = getattr(c, f"{symbol}_reset")
    pool_data = getattr(c, f"{symbol}_pool_data")
    pool_data.restype = ctypes.POINTER(ctypes.c_float)
    assert init()
    return step, reset, pool_data(), header.read_text(encoding="utf-8")


class GeneratedPipelineCTests(unittest.TestCase):
    def test_all_built_in_operators_match_python(self):
        config = {
            "ConstSource": {"val": 2.5},
            "Integrator": {"gain": 0.5},
            "KinematicsCos": {"min_cos": 0.08},
            "PID_Advanced": {"kp": 2.0, "ki": 0.5, "i_limit": 1.0},
            "PID_Basic": {"kp": 1.5, "ki": 0.25, "i_limit": 2.0},
            "Clamp": {"limit": 1.5},
            "MotorInertia1D": {"J": 0.015, "b": 0.02, "torque_scale": 1.0},
            "Gain": {"k": 2.0},
        }
        values = {
            "Integrator": {"in": 2.0},
            "KinematicsCos": {"in": 1.0, "theta": 1.2},
            "PID_Advanced": {"in": 3.0},
            "PID_Basic": {"in": -2.0},
            "Subtractor": {"in1": 5.0, "in2": 2.0},
            "Clamp": {"in": 3.0},
            "MotorInertia1D": {"torque": 0.5},
            "Gain": {"in": 3.0},
            "Mux2": {"sel": 1.0, "in0": 4.0, "in1": 9.0},
            "ZOH": {"in": -4.0},
            "UnitDelay": {"in": 6.0},
            "Adder": {"in1": 2.0, "in2": 3.0},
            "Multiplier": {"in1": 2.0, "in2": 3.0},
            "Divider": {"num": 6.0, "den": 2.0},
            "LPF": {"in": 3.0},
            "Derivative": {"in": 3.0},
            "RateLimiter": {"in": 3.0},
            "Deadband": {"in": 3.0},
            "SaturateAsym": {"in": 3.0},
        }
        schema = {"id": "AllOps", "domains": {"fast": {"dt": 0.02, "max_dt": 0.1}},
                  "in": {}, "out": {}, "nodes": [], "links": []}
        inputs = {}
        for op_name, spec in OPS.items():
            node_id = op_name.lower()
            schema["nodes"].append({"id": node_id, "type": op_name, "domain": "fast",
                                    "params": config.get(op_name, {}),
                                    "state_init": {"prev": 1.0} if op_name == "UnitDelay" else {}})
            for port in spec.in_ports:
                name = f"{node_id}_{port}"
                schema["in"][name] = "f32"
                schema["links"].append({"from": f"in.{name}", "to": f"{node_id}.{port}"})
                inputs[name] = values[op_name][port]
            for port in spec.out_ports:
                name = f"{node_id}_{port}"
                schema["out"][name] = "f32"
                schema["links"].append({"from": f"{node_id}.{port}", "to": f"out.{name}"})
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "all_ops.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("AllOps")
            c_step, c_reset, c_pool, header = compile_generated(pipe, directory)
            self.assertIn("TEST_MODEL_DOMAIN_FAST", header)
            self.assertIn("TEST_MODEL_IN_FAST_GAIN_IN", header)
            self.assertIn("TEST_MODEL_OUT_FAST_GAIN_OUT", header)
            idx = pipe.indices["fast"]
            for dt in (0.02, 0.2, 0.01):
                expected = pipe.step(index="fast", dt=dt, inputs=inputs)
                for name, value in inputs.items():
                    c_pool[idx.in_ports[name]] = value
                self.assertTrue(c_step(0, dt, True))
                for name, value in expected.items():
                    with self.subTest(output=name, dt=dt):
                        self.assertTrue(math.isclose(c_pool[idx.out_ports[name]], value,
                                                     rel_tol=2e-5, abs_tol=2e-5))
            pipe.apply_config({"gain.k": 5.0})
            class ConfigUpdate(ctypes.Structure):
                _fields_ = [("index", ctypes.c_uint32), ("value", ctypes.c_float)]
            apply_config = ctypes.CDLL(str(Path(directory, "libmodel.so"))).test_model_apply_config
            apply_config.argtypes = [ctypes.POINTER(ConfigUpdate), ctypes.c_uint32]
            apply_config.restype = ctypes.c_bool
            gain_id = list(pipe.plan.cfg_slot_names).index("gain.k")
            updates = (ConfigUpdate * 1)(ConfigUpdate(gain_id, 5.0))
            self.assertTrue(apply_config(updates, 1))
            pipe.reset()
            c_reset()
            expected = pipe.step(index="fast", inputs=inputs)
            for name, value in inputs.items():
                c_pool[idx.in_ports[name]] = value
            self.assertTrue(c_step(0, 0.0, False))
            self.assertAlmostEqual(c_pool[idx.out_ports["gain_out"]], expected["gain_out"], places=5)

    def test_multidomain_cdc_in_generated_model(self):
        for mode in ("zoh", "unit_delay", "fifo", "pulse"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                pipe = compiled_pipeline({"type": mode, "init": -5.0, "capacity": 2}, directory)
                c_step, _, c_pool, _ = compile_generated(pipe, directory)
                layout = pipe.cdc_static_layout()
                fast_id, slow_id = layout["domains"]["fast"], layout["domains"]["slow"]
                input_slot = pipe.indices["fast"].in_ports["x"]
                output_slot = pipe.indices["slow"].out_ports["y"]

                def fast(value):
                    pipe.step(index="fast", inputs={"x": value})
                    c_pool[input_slot] = value
                    self.assertTrue(c_step(fast_id, 0.0, False))

                def slow():
                    expected = pipe.step(index="slow")["y"]
                    self.assertTrue(c_step(slow_id, 0.0, False))
                    self.assertAlmostEqual(c_pool[output_slot], expected, places=5)

                slow()
                for value in (1.0, 2.0, 3.0):
                    fast(value)
                slow()
                slow()
                fast(4.0)
                slow()

    def test_unit_delay_feedback_in_generated_model(self):
        schema = {
            "id": "Feedback", "domains": {"fast": {"dt": 0.01}}, "out": {"y": "f32"},
            "nodes": [
                {"id": "amp", "type": "Gain", "domain": "fast", "params": {"k": 2.0}},
                {"id": "delay", "type": "UnitDelay", "domain": "fast", "state_init": {"prev": 1.0}},
            ],
            "links": [
                {"from": "delay.out", "to": "amp.in"},
                {"from": "amp.out", "to": "delay.in"},
                {"from": "amp.out", "to": "out.y"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "feedback.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("Feedback")
            c_step, _, c_pool, _ = compile_generated(pipe, directory)
            output_slot = pipe.indices["fast"].out_ports["y"]
            for expected in (2.0, 4.0, 8.0):
                self.assertEqual(pipe.step(index="fast")["y"], expected)
                self.assertTrue(c_step(0, 0.0, False))
                self.assertEqual(c_pool[output_slot], expected)


if __name__ == "__main__":
    unittest.main()
