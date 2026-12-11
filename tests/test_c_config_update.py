import ctypes
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from test_runtime_config_validation import SCHEMA


ROOT = Path(__file__).resolve().parents[1]


class Update(ctypes.Structure):
    _fields_ = [("index", ctypes.c_uint32), ("value", ctypes.c_float)]


class CConfigUpdateTests(unittest.TestCase):
    def test_c_and_python_accept_and_reject_the_same_updates(self):
        with tempfile.TemporaryDirectory() as directory:
            schema = dict(SCHEMA, **{
                "in": {"x": "f32"}, "out": {"y": "f32"},
                "links": [{"from": "in.x", "to": "gain.in"},
                          {"from": "gain.out", "to": "out.y"}],
            })
            Path(directory, "model.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("ConfigRules")
            header, source = pipe.export_c(directory, symbol="config_rules")
            header_text = header.read_text(encoding="utf-8")
            self.assertIn("CONFIG_RULES_CONFIG_MOTOR_J", header_text)
            library = Path(directory, "libconfig_rules.so")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                "-I", str(ROOT / "c_runtime"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "control_model_cdc.c", "control_model_ops.c", "control_model_pipeline.c")),
                str(source), "-lm", "-o", str(library),
            ], check=True, capture_output=True, text=True)
            c = ctypes.CDLL(str(library))
            init = c.config_rules_init
            init.restype = ctypes.c_bool
            self.assertTrue(init())
            apply = c.config_rules_apply_config
            apply.argtypes = [ctypes.POINTER(Update), ctypes.c_uint32]
            apply.restype = ctypes.c_bool
            get = c.config_rules_get_config
            get.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
            get.restype = ctypes.c_bool
            reset = c.config_rules_reset
            step = c.config_rules_step
            step.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_bool]
            step.restype = ctypes.c_bool
            pool = c.config_rules_pool_data
            pool.restype = ctypes.POINTER(ctypes.c_float)
            c_pool = pool()
            ids = {path: index for index, path in enumerate(pipe.plan.cfg_slot_names)}

            def c_apply(items):
                updates = (Update * len(items))(*(Update(ids[path], value) for path, value in items))
                return apply(updates, len(items))

            def c_get(path):
                value = ctypes.c_float()
                self.assertTrue(get(ids[path], ctypes.byref(value)))
                return value.value

            invalid = [
                ("gain.k", float("nan")), ("gain.k", float("inf")),
                ("motor.J", 0.0), ("motor.b", -0.1),
                ("cos.min_cos", 0.0),
                ("pid.i_limit", -1.0), ("advanced.i_limit", -1.0),
                ("clamp.limit", -1.0),
            ]
            for path, value in invalid:
                with self.subTest(path=path, value=value):
                    before = pipe.get_config()
                    with self.assertRaises(ValueError):
                        pipe.apply_config({path: value})
                    self.assertFalse(c_apply([(path, value)]))
                    self.assertEqual(pipe.get_config(), before)
                    self.assertAlmostEqual(c_get(path), before[path], places=5)

            for value in (1e100, 1e-100):
                with self.assertRaises(ValueError):
                    pipe.apply_config({"gain.k": value})
            with self.assertRaises(ValueError):
                pipe.apply_config({"cos.min_cos": 1.0000000001})

            self.assertFalse(apply(None, 1))
            self.assertFalse(apply((Update * 1)(Update(len(ids), 1.0)), 1))
            self.assertFalse(apply((Update * 2)(Update(ids["gain.k"], 2.0),
                                                Update(ids["gain.k"], 3.0)), 2))
            self.assertFalse(get(len(ids), ctypes.byref(ctypes.c_float())))
            self.assertFalse(get(ids["gain.k"], None))
            self.assertTrue(apply(None, 0))

            before_gain = c_get("gain.k")
            with self.assertRaises(ValueError):
                pipe.apply_config({"gain.k": 2.0, "motor.J": 0.0})
            self.assertFalse(c_apply([("gain.k", 2.0), ("motor.J", 0.0)]))
            self.assertEqual(c_get("gain.k"), before_gain)

            good = {"gain.k": 2.5, "motor.J": 0.02, "motor.b": 0.0,
                    "cos.min_cos": 1.0, "clamp.limit": 0.0}
            self.assertEqual(pipe.apply_config(good), len(good))
            self.assertTrue(c_apply(list(good.items())))
            for path, value in good.items():
                self.assertTrue(math.isclose(c_get(path), value, rel_tol=1e-6, abs_tol=1e-7))
            pipe.reset()
            reset()
            self.assertAlmostEqual(c_get("gain.k"), 2.5)
            input_slot = pipe.indices["tick"].in_ports["x"]
            output_slot = pipe.indices["tick"].out_ports["y"]
            c_pool[input_slot] = 4.0
            expected = pipe.step(index="tick", inputs={"x": 4.0})["y"]
            self.assertTrue(step(0, 0.0, False))
            self.assertAlmostEqual(c_pool[output_slot], expected, places=5)


if __name__ == "__main__":
    unittest.main()
