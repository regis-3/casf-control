import json
import tempfile
import unittest
from pathlib import Path

from control_model.compiler.schema import GraphCompilationError, SchemaCompiler


def base_schema():
    return {
        "id": "Validated",
        "domains": {"fast": {"dt": 0.01, "max_dt": 0.1}},
        "in": {"x": "f32"}, "out": {"y": "f32"},
        "nodes": [{"id": "gain", "type": "Gain", "domain": "fast", "params": {"k": 2.0}}],
        "links": [{"from": "in.x", "to": "gain.in"},
                  {"from": "gain.out", "to": "out.y"}],
    }


def compile_schema(schema, extra=None, overrides=None):
    with tempfile.TemporaryDirectory() as directory:
        Path(directory, "root.json").write_text(json.dumps(schema), encoding="utf-8")
        for number, item in enumerate(extra or ()):
            Path(directory, f"extra_{number}.json").write_text(json.dumps(item), encoding="utf-8")
        return SchemaCompiler(directory).compile(schema["id"], param_overrides=overrides)


class SchemaValidationTests(unittest.TestCase):
    def test_versioned_schema_format_rejects_typos_and_duplicate_ids(self):
        cases = [
            ({"version": 2}, "schema.version must be 1"),
            ({"nodse": []}, "unknown fields"),
            ({"domains": {"fast": {"dt": 0.01, "max_dt": 0.1, "dtt": 0.1}}},
             "schema.domains.fast has unknown fields"),
            ({"nodes": [{"id": "gain", "type": "Gain"},
                        {"id": "gain", "type": "Gain"}]}, "duplicate node ID"),
            ({"links": [{"from": "in.x", "to": "gain.in", "cdcc": "zoh"}]},
             "schema.links\\[0\\] has unknown fields"),
            ({"links": [{"from": "in.x", "to": "gain.in",
                         "cdc": {"type": "fifo", "capacity": 0}}]}, "positive integer"),
        ]
        for change, message in cases:
            with self.subTest(change=change):
                schema = {**base_schema(), "version": 1, **change}
                with self.assertRaisesRegex(GraphCompilationError, message):
                    compile_schema(schema)

    def test_duplicate_json_keys_report_source_file(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory, "duplicate.json")
            file.write_text('{"id":"A","id":"B"}', encoding="utf-8")
            with self.assertRaisesRegex(GraphCompilationError, "duplicate.json.*Duplicate JSON key 'id'"):
                SchemaCompiler(directory)

    def test_port_existence_and_direction(self):
        invalid = [
            ({"from": "gain.missing", "to": "out.y"}, "Endpoint"),
            ({"from": "gain.in", "to": "out.y"}, "Invalid source port"),
            ({"from": "in.x", "to": "gain.out"}, "Invalid destination port"),
            ({"from": "out.y", "to": "gain.in"}, "Invalid source port"),
            ({"from": "gain.out", "to": "in.x"}, "Invalid destination port"),
        ]
        for link, message in invalid:
            with self.subTest(link=link):
                schema = base_schema()
                schema["links"] = [link]
                with self.assertRaisesRegex(GraphCompilationError, message):
                    compile_schema(schema)

    def test_port_types_and_multiple_drivers(self):
        schema = base_schema()
        schema["in"]["x"] = "u16"
        with self.assertRaisesRegex(GraphCompilationError, "Type mismatch"):
            compile_schema(schema)

        schema = base_schema()
        schema["out"]["y"] = "u16"
        schema["links"] = []
        with self.assertRaisesRegex(GraphCompilationError, "Unsupported port type"):
            compile_schema(schema)

        schema = base_schema()
        schema["nodes"].append({"id": "constant", "type": "ConstSource", "domain": "fast"})
        schema["links"].append({"from": "constant.out", "to": "gain.in"})
        with self.assertRaisesRegex(GraphCompilationError, "Multiple drivers"):
            compile_schema(schema)

    def test_unknown_and_conflicting_domains(self):
        schema = base_schema()
        schema["nodes"][0]["domain"] = "typo"
        with self.assertRaisesRegex(GraphCompilationError, "Unknown domain 'typo'"):
            compile_schema(schema)

        root = {"id": "Root", "nodes": [{"id": "a", "type": "A"}, {"id": "b", "type": "B"}]}
        a = {"id": "A", "domain": "fast", "domains": {"fast": {"dt": 0.01}},
             "nodes": [{"id": "gain", "type": "Gain"}]}
        b = {"id": "B", "domain": "fast", "domains": {"fast": {"dt": 0.02}},
             "nodes": [{"id": "gain", "type": "Gain"}]}
        with self.assertRaisesRegex(GraphCompilationError, "Conflicting domain definition"):
            compile_schema(root, [a, b])

        root["nodes"] = [{"id": "a", "type": "A"}]
        pipeline = compile_schema(root, [a])
        self.assertEqual(pipeline.indices["fast"].spec.dt, 0.01)

    def test_invalid_domain_timing(self):
        cases = [
            ({"dt": -0.01}, "dt is outside"),
            ({"dt": 0.2, "max_dt": 0.1}, "dt is outside"),
            ({"dt": 0.01, "min_dt": 0.1, "max_dt": 0.05}, "invalid dt bounds"),
            ({"dt": 0.01, "max_dt": float("nan")}, "finite number"),
            ({"dt": 0.01, "mode": "sporadic"}, "unknown mode"),
        ]
        for timing, message in cases:
            with self.subTest(timing=timing):
                schema = base_schema()
                schema["domains"]["fast"] = timing
                with self.assertRaisesRegex(GraphCompilationError, message):
                    compile_schema(schema)

    def test_invalid_operator_parameters_and_state(self):
        cases = [
            ("Gain", {"kk": 2.0}, {}, "Unknown parameter"),
            ("Gain", {"k": float("nan")}, {}, "finite number"),
            ("Gain", {"k": 1e100}, {}, "does not fit C float"),
            ("MotorInertia1D", {"J": 1e-100}, {}, "does not fit C float"),
            ("MotorInertia1D", {"J": 0.0}, {}, "J > 0"),
            ("MotorInertia1D", {"b": -1.0}, {}, "b >= 0"),
            ("KinematicsCos", {"min_cos": 0.0}, {}, "min_cos"),
            ("PID_Basic", {"i_limit": -1.0}, {}, "i_limit"),
            ("Clamp", {"limit": -1.0}, {}, "limit"),
            ("UnitDelay", {}, {"previous": 1.0}, "Unknown state"),
            ("UnitDelay", {}, {"prev": float("inf")}, "finite number"),
        ]
        for op_type, params, state, message in cases:
            with self.subTest(op_type=op_type, params=params, state=state):
                schema = base_schema()
                schema["nodes"][0] = {"id": "gain", "type": op_type, "domain": "fast",
                                      "params": params, "state_init": state}
                schema["links"] = []
                with self.assertRaisesRegex(GraphCompilationError, message):
                    compile_schema(schema)

    def test_unknown_nested_and_runtime_overrides(self):
        controller = {"id": "Controller", "nodes": [{"id": "gain", "type": "Gain"}]}
        root = {"id": "Root", "domains": {"fast": {"dt": 0.01}},
                "nodes": [{"id": "controller", "type": "Controller", "domain": "fast",
                           "params": {"gain.kk": 2.0}}]}
        with self.assertRaisesRegex(GraphCompilationError, "Unknown parameter"):
            compile_schema(root, [controller])
        root["nodes"][0]["params"] = {"gain.k": 2.0}
        with self.assertRaisesRegex(GraphCompilationError, "Unknown parameter"):
            compile_schema(root, [controller], overrides={"controller.gain.kk": 3.0})
        with self.assertRaisesRegex(GraphCompilationError, "Unknown parameter override"):
            compile_schema(root, [controller], overrides={"controller.missing.k": 3.0})
        pipeline = compile_schema(root, [controller])
        self.assertEqual(pipeline.get_config()["controller.gain.k"], 2.0)

    def test_composite_cycle_reports_compilation_error(self):
        root = {"id": "A", "nodes": [{"id": "b", "type": "B"}]}
        other = {"id": "B", "nodes": [{"id": "a", "type": "A"}]}
        with self.assertRaisesRegex(GraphCompilationError, "Cyclic composite schema reference"):
            compile_schema(root, [other])

    def test_composite_defaults_and_invalid_children(self):
        controller = {"id": "Controller", "params": {"gain.k": 2.0},
                      "nodes": [{"id": "gain", "type": "Gain"}]}
        root = {"id": "Root", "domains": {"fast": {"dt": 0.01}},
                "nodes": [{"id": "controller", "type": "Controller", "domain": "fast"}]}
        pipeline = compile_schema(root, [controller])
        self.assertEqual(pipeline.get_config()["controller.gain.k"], 2.0)
        root["nodes"][0]["state_init"] = {"gain.val": 1.0}
        with self.assertRaisesRegex(GraphCompilationError, "cannot define state_init"):
            compile_schema(root, [controller])
        root["nodes"] = [{"id": "gain", "type": "Gain", "domain": "fast",
                          "nodes": [{"id": "child", "type": "Gain"}]}]
        with self.assertRaisesRegex(GraphCompilationError, "cannot have child nodes"):
            compile_schema(root)


if __name__ == "__main__":
    unittest.main()
