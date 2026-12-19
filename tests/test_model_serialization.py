import json
import tempfile
import unittest
from pathlib import Path

from casf_control import (Clamp, ExecutionSession, Expression, Gain, Integrator, Node, StructType,
                           PID, Pipeline, Subtractor, UnitDelay, deserialize_model,
                           expanded_graph, export_manifest, load_pipeline, save_model, serialize_model,
                           validate_artifact_capabilities)
from casf_control.models.schema import NodeSpec


CONFIG = Path(__file__).resolve().parents[1] / "config"
TYPES = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}


class ModelSerializationTests(unittest.TestCase):
    def test_manifest_describes_expression_limits(self):
        model = Pipeline("ExpressionModel", inputs=("a", "b", "c", "d"), outputs=("result",))
        expression = Expression("sum", "a + b + c + d")
        model.add(expression, inputs={name: f"in.{name}" for name in expression.input_ports})
        model.expose("result", "sum.out")
        with tempfile.TemporaryDirectory() as directory:
            manifest = json.loads(export_manifest(model, Path(directory) / "manifest.json").read_text())
        limits = manifest["artifact"]["limits"]
        self.assertEqual(limits["expression_nodes"], 1)
        self.assertGreater(limits["max_expression_instructions"], 0)
        self.assertGreater(limits["max_expression_stack"], 0)
        self.assertEqual(manifest["artifact"]["required_node_types"], ["Expression"])

    def test_manifest_requirements_match_runtime_capabilities(self):
        model = load_pipeline(CONFIG / "examples/pid_gain/controller.json", resolve_type=TYPES.get)
        with tempfile.TemporaryDirectory() as directory:
            manifest = json.loads(export_manifest(model, Path(directory) / "manifest.json").read_text())
        capabilities = {
            "csn_version": 9, "max_node_inputs": 2,
            "max_expression_instructions": 128, "max_expression_stack": 32,
            "supports_runtime_table": True, "supports_expression": True,
            "node_types": ["PID", "Gain"],
        }
        validate_artifact_capabilities(manifest, capabilities)
        capabilities["max_node_inputs"] = 0
        with self.assertRaisesRegex(ValueError, "max_node_inputs"):
            validate_artifact_capabilities(manifest, capabilities)

    def test_runtime_manifest_has_versioned_signal_and_parameter_metadata(self):
        model = load_pipeline(CONFIG / "examples/pid_gain/controller.json", resolve_type=TYPES.get)
        with tempfile.TemporaryDirectory() as directory:
            path = export_manifest(model, Path(directory) / "manifest.json")
            manifest = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((manifest["format"], manifest["version"]), ("casf-control-manifest", 1))
        self.assertEqual(len(manifest["fingerprint"]), 64)
        self.assertEqual(manifest["artifact"]["modes"]["runtime_table"],
                         {"format": "csn", "version": 9, "status": "supported"})
        self.assertEqual(manifest["artifact"]["limits"]["nodes"], 2)
        self.assertEqual(manifest["artifact"]["limits"]["expression_nodes"], 0)
        self.assertEqual(set(manifest["artifact"]["required_node_types"]), {"Gain", "PID"})
        self.assertEqual({item["path"] for item in manifest["signals"]},
                         {"in.error", "PidGainController.pid.out", "PidGainController.gain.out"})
        self.assertTrue(all("producer_domain" in item and "consumer_domains" in item
                            for item in manifest["signals"]))
        self.assertIn("PidGainController.pid.kp", {item["path"] for item in manifest["parameters"]})
        pid = next(item for item in manifest["nodes"] if item["path"] == "PidGainController.pid")
        self.assertEqual((pid["id"], pid["parent"], pid["oid"], pid["oid_path"]),
                         ("pid", "PidGainController", None, None))

    def test_manifest_contains_hierarchical_addresses_for_model_objects(self):
        model = load_pipeline(CONFIG / "examples/pid_gain/controller.json", resolve_type=TYPES.get)
        model.oid = 1
        model.children["gain"].oid = 2
        model.children["pid"].oid = 3
        with tempfile.TemporaryDirectory() as directory:
            manifest = json.loads(export_manifest(model, Path(directory) / "manifest.json").read_text())
        objects = {item["path"]: item for item in manifest["objects"]}
        self.assertEqual(objects["PidGainController.pid"]["oid_path"], [1, 3])
        self.assertEqual(objects["PidGainController.pid.in"]["kind"], "port")
        self.assertEqual(objects["PidGainController.pid.in"]["oid_path"], [1, 3, 2, 1])
        self.assertEqual(objects["PidGainController.pid.kp"]["kind"], "parameter")
        self.assertEqual(objects["PidGainController.pid.kp"]["oid_path"], [1, 3, 4, 1])
        self.assertEqual(objects["in.error"]["kind"], "signal")

    def test_typed_pipeline_ports_round_trip(self):
        model = Pipeline("relay", inputs={"enabled": "bool"}, outputs={"enabled": "bool"})
        model.expose("enabled", "in.enabled")
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        session = ExecutionSession(restored)
        self.assertIs(session.step({"enabled": True}, 0.0)["enabled"], True)
        with self.assertRaisesRegex(ValueError, "bool"):
            session.step({"enabled": 1}, 0.0)

    def test_named_structures_load_from_json_and_yaml_and_expose_fields(self):
        sample_type = StructType("ImuSample", {"gx": "f32", "valid": "bool"})

        class Relay(Node):
            type_name = "Relay"
            input_ports = output_ports = ("sample",)
            input_types = output_types = {"sample": sample_type}

            def step(self, sample, *, dt):
                return sample

        schema = {
            "version": 1,
            "id": "Telemetry",
            "types": {"ImuSample": {"gx": "f32", "valid": "bool"}},
            "in": {"raw": "ImuSample"},
            "out": {"sample": "ImuSample"},
            "nodes": [{"id": "relay", "type": "Relay"}],
            "links": [
                {"from": "in.raw", "to": "relay.sample"},
                {"from": "relay.sample", "to": "out.sample"},
            ],
        }
        yaml_schema = """\
version: 1
id: Telemetry
types:
  ImuSample:
    gx: f32
    valid: bool
in: {raw: ImuSample}
out: {sample: ImuSample}
nodes:
  - {id: relay, type: Relay}
links:
  - {from: in.raw, to: relay.sample}
  - {from: relay.sample, to: out.sample}
"""
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            json_path = folder / "telemetry.json"
            yaml_path = folder / "telemetry.yaml"
            json_path.write_text(json.dumps(schema), encoding="utf-8")
            yaml_path.write_text(yaml_schema, encoding="utf-8")
            lookup = {"Relay": Relay}.get
            for path in (json_path, yaml_path):
                with self.subTest(path=path.suffix):
                    model = load_pipeline(path, resolve_type=lookup)
                    session = ExecutionSession(model)
                    self.assertEqual(
                        session.step({"raw": {"gx": 1.25, "valid": True}})["sample"],
                        {"gx": 1.25, "valid": True},
                    )
                    self.assertIs(session.read_signal("Telemetry.relay.sample.valid"), True)

    def test_hierarchical_node_oids_round_trip_with_local_ids(self):
        model = Pipeline("application", {"error": "f32"}, {"output": "f32"})
        model.oid = 3
        pid = PID("gyro_control", kp=1.0, ki=0.0, kd=0.0)
        pid.oid = 7
        model.add(pid)
        model.connect("in.error", "gyro_control.in")
        model.connect("gyro_control.out", "out.output")

        self.assertEqual(model.children["gyro_control"].path, "application.gyro_control")
        self.assertEqual(model.children["gyro_control"].oid_path, (3, 7))
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        self.assertEqual(restored.oid, 3)
        self.assertEqual(restored.children["gyro_control"].oid, 7)
        self.assertEqual(restored.children["gyro_control"].oid_path, (3, 7))

    def test_functional_artifact_event_catalog_round_trips(self):
        model = Pipeline("gyro", inputs=("x",), outputs=("y",))
        model.events = ("sample.ready", "control.fault")
        model.expose("y", "in.x")
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        self.assertEqual(restored.events, model.events)

    def test_schema_rejects_invalid_node_oid(self):
        with self.assertRaisesRegex(ValueError, "oid"):
            NodeSpec.from_dict({"id": "root", "oid": 65536})

    def test_model_round_trip_is_independent_of_runtime_snapshot(self):
        model = load_pipeline(CONFIG / "examples/energy/energy_meter.json", resolve_type=TYPES.get)
        encoded = serialize_model(model)
        session = ExecutionSession(model)
        session.step({"power_w": 100.0}, 0.1)
        self.assertEqual(serialize_model(model), encoded)
        self.assertEqual(session.snapshot()["nodes"]["accumulate"], 10.0)

        restored = deserialize_model(encoded, resolve_type=TYPES.get)
        self.assertIsNot(restored.children["accumulate"], model.children["accumulate"])
        self.assertEqual(restored.children["accumulate"].value, 0.0)
        self.assertEqual(serialize_model(restored), encoded)
        self.assertAlmostEqual(
            ExecutionSession(restored).step({"power_w": 100.0}, 0.1)["energy_kj"],
            0.01,
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            save_model(model, path)
            from_file = load_pipeline(path, resolve_type=TYPES.get)
        self.assertEqual(serialize_model(from_file), encoded)

    def test_expanded_hierarchy_and_cdc_round_trip_without_library_files(self):
        model = load_pipeline(CONFIG / "examples/thermal/thermal_sil.yaml", resolve_type=TYPES.get)
        encoded = serialize_model(model)
        restored = deserialize_model(encoded, resolve_type=TYPES.get)
        self.assertEqual(serialize_model(restored), encoded)
        self.assertEqual(expanded_graph(restored), expanded_graph(model))
        self.assertEqual(len(expanded_graph(restored)["channels"]), 4)
        self.assertEqual(
            restored.children["controller"].children["loop"].children["pid"].kp,
            0.9,
        )

    def test_yaml_composite_loads_from_json_root_and_exports_json(self):
        root = {
            "id": "Scale", "in": {"x": "f32"}, "out": {"y": "f32"},
            "nodes": [{"id": "stage", "type": "ScaleStage"}],
            "links": [{"from": "in.x", "to": "stage.x"}, {"from": "stage.y", "to": "out.y"}],
        }
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "root.json"
            path.write_text(json.dumps(root), encoding="utf-8")
            (folder / "stage.yml").write_text("""\
# This composite is shared with the JSON root.
id: ScaleStage
in: {x: f32}
out: {y: f32}
nodes:
  - {id: gain, type: Gain, params: {k: 3.0}}
links:
  - {from: in.x, to: gain.in}
  - {from: gain.out, to: out.y}
""", encoding="utf-8")
            model = load_pipeline(path, resolve_type=TYPES.get)
            exported = folder / "expanded.json"
            save_model(model, exported)
            self.assertEqual(json.loads(exported.read_text(encoding="utf-8"))["format"], "casf-model")
            for candidate in (path, exported):
                loaded = load_pipeline(candidate, resolve_type=TYPES.get)
                self.assertEqual(loaded.start().step({"x": 2.0}), {"y": 6.0})

    def test_yaml_rejects_invalid_documents(self):
        cases = (
            ("id: Model\nid: Repeated", "Duplicate YAML key"),
            ("id: Model\n1: value", "YAML keys must be strings"),
            ("id: Model\nparams: {k: .inf}", "Out of range float"),
            ("id: Model\nunexpected: true", "unknown fields"),
            ("[Model]", "Expected YAML mapping"),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.yaml"
            for text, message in cases:
                with self.subTest(text=text):
                    path.write_text(text, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        load_pipeline(path, resolve_type=TYPES.get)

    def test_rejects_unknown_version_and_invalid_cdc(self):
        model = load_pipeline(CONFIG / "examples/thermal/thermal_sil.yaml", resolve_type=TYPES.get)
        encoded = serialize_model(model)
        document = json.loads(encoded)
        document["version"] = 2
        with self.assertRaisesRegex(ValueError, "version"):
            deserialize_model(json.dumps(document), resolve_type=TYPES.get)
        document["version"] = 1
        document["model"]["links"][1]["cdc"] = {"type": "unknown"}
        with self.assertRaisesRegex(ValueError, "unknown type"):
            deserialize_model(json.dumps(document), resolve_type=TYPES.get)


if __name__ == "__main__":
    unittest.main()
