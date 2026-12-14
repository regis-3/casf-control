import json
import tempfile
import unittest
from pathlib import Path

from casf_control import (Clamp, ExecutionSession, Gain, Integrator,
                           PID, Pipeline, Subtractor, UnitDelay, deserialize_model,
                           expanded_graph, export_manifest, load_pipeline, save_model, serialize_model)


CONFIG = Path(__file__).resolve().parents[1] / "config"
TYPES = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}


class ModelSerializationTests(unittest.TestCase):
    def test_runtime_manifest_has_versioned_signal_and_parameter_metadata(self):
        model = load_pipeline(CONFIG / "examples/pid_gain/controller.json", resolve_type=TYPES.get)
        with tempfile.TemporaryDirectory() as directory:
            path = export_manifest(model, Path(directory) / "manifest.json")
            manifest = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((manifest["format"], manifest["version"]), ("casf-control-manifest", 1))
        self.assertEqual(len(manifest["fingerprint"]), 64)
        self.assertEqual({item["path"] for item in manifest["signals"]},
                         {"in.error", "PidGainController.pid.out", "PidGainController.gain.out"})
        self.assertTrue(all("producer_domain" in item and "consumer_domains" in item
                            for item in manifest["signals"]))
        self.assertIn("PidGainController.pid.kp", {item["path"] for item in manifest["parameters"]})

    def test_typed_pipeline_ports_round_trip(self):
        model = Pipeline("relay", inputs={"enabled": "bool"}, outputs={"enabled": "bool"})
        model.expose("enabled", "in.enabled")
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        session = ExecutionSession(restored)
        self.assertIs(session.step({"enabled": True}, 0.0)["enabled"], True)
        with self.assertRaisesRegex(ValueError, "bool"):
            session.step({"enabled": 1}, 0.0)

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
