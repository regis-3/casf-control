import json
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import GraphCompilationError, SchemaCompiler


SCHEMA = {
    "version": 1,
    "id": "ConfigRules",
    "domains": {"tick": {"dt": 0.1}},
    "nodes": [
        {"id": "gain", "type": "Gain", "domain": "tick"},
        {"id": "clamp", "type": "Clamp", "domain": "tick"},
        {"id": "pid", "type": "PID_Basic", "domain": "tick"},
        {"id": "advanced", "type": "PID_Advanced", "domain": "tick"},
        {"id": "motor", "type": "MotorInertia1D", "domain": "tick"},
        {"id": "cos", "type": "KinematicsCos", "domain": "tick"},
    ],
}


class RuntimeConfigValidationTests(unittest.TestCase):
    def test_runtime_and_compiler_reject_the_same_invalid_values(self):
        cases = [
            ("gain.k", True, "finite number"),
            ("gain.k", "2.0", "finite number"),
            ("gain.k", None, "finite number"),
            ("gain.k", float("nan"), "finite number"),
            ("gain.k", float("inf"), "finite number"),
            ("gain.k", 1e100, "does not fit C float"),
            ("gain.k", 10 ** 1000, "finite number"),
            ("gain.k", 1e-100, "does not fit C float"),
            ("motor.J", 0.0, "J > 0"),
            ("motor.b", -0.1, "b >= 0"),
            ("cos.min_cos", 0.0, "min_cos"),
            ("cos.min_cos", 1.1, "min_cos"),
            ("pid.i_limit", -1.0, "i_limit"),
            ("advanced.i_limit", -1.0, "i_limit"),
            ("clamp.limit", -1.0, "limit"),
        ]
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "config_rules.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            compiler = SchemaCompiler(directory)
            pipe = compiler.compile("ConfigRules")
            for path, value, message in cases:
                with self.subTest(path=path, value=value):
                    before = pipe.snapshot()
                    with self.assertRaisesRegex(GraphCompilationError, message):
                        compiler.compile("ConfigRules", param_overrides={path: value})
                    with self.assertRaisesRegex(ValueError, message):
                        pipe.apply_config({path: value})
                    self.assertEqual(pipe.snapshot(), before)

    def test_batch_is_atomic_and_valid_boundaries_apply(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "config_rules.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("ConfigRules")
            before = pipe.snapshot()
            with self.assertRaisesRegex(ValueError, "Unknown configuration parameter"):
                pipe.apply_config({"gain.k": 2.0, "missing.k": 3.0})
            self.assertEqual(pipe.snapshot(), before)
            with self.assertRaisesRegex(ValueError, "limit >= 0"):
                pipe.apply_config({"gain.k": 2.0, "clamp.limit": -1.0})
            self.assertEqual(pipe.snapshot(), before)
            self.assertEqual(pipe.apply_config({"gain.k": 2.0, "clamp.limit": 0.0,
                                                "cos.min_cos": 1.0, "motor.b": 0.0}), 4)
            self.assertEqual(pipe.apply_config({}), 0)
            self.assertEqual(pipe.get_config()["gain.k"], 2.0)
            pipe.reset()
            self.assertEqual(pipe.get_config()["gain.k"], 2.0)

    def test_restore_cannot_insert_invalid_configuration(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "config_rules.json").write_text(json.dumps(SCHEMA), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("ConfigRules")
            before = pipe.snapshot()
            invalid = pipe.snapshot()
            invalid["pool"][pipe.plan.cfg_slot_names["motor.J"]] = 0.0
            with self.assertRaisesRegex(ValueError, "J > 0"):
                pipe.restore(invalid)
            self.assertEqual(pipe.snapshot(), before)
            invalid["pool"][pipe.plan.cfg_slot_names["motor.J"]] = True
            with self.assertRaisesRegex(ValueError, "finite number"):
                pipe.restore(invalid)
            self.assertEqual(pipe.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
