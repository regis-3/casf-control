import json
import tempfile
import unittest
from pathlib import Path

from control_model import (Clamp, ExecutionSession, Gain, Integrator,
                           PID, Pipeline, Subtractor, TableExecutor, UnitDelay, deserialize_model,
                           expanded_graph, load_pipeline, save_model, serialize_model)


CONFIG = Path(__file__).resolve().parents[1] / "config"
TYPES = {cls.type_name: cls for cls in (Clamp, Gain, Integrator, PID, Subtractor, UnitDelay)}


class ModelSerializationTests(unittest.TestCase):
    def test_typed_pipeline_ports_round_trip(self):
        model = Pipeline("relay", inputs={"enabled": "bool"}, outputs={"enabled": "bool"})
        model.expose("enabled", "in.enabled")
        restored = deserialize_model(serialize_model(model), resolve_type=TYPES.get)
        runner = TableExecutor(ExecutionSession(restored))
        self.assertIs(runner.step({"enabled": True}, 0.0)["enabled"], True)
        with self.assertRaisesRegex(ValueError, "bool"):
            runner.step({"enabled": 1}, 0.0)

    def test_model_round_trip_is_independent_of_runtime_snapshot(self):
        model = load_pipeline(CONFIG / "examples/energy/energy_meter.json", resolve_type=TYPES.get)
        encoded = serialize_model(model)
        session = ExecutionSession(model)
        TableExecutor(session).step({"power_w": 100.0}, 0.1)
        self.assertEqual(serialize_model(model), encoded)
        self.assertEqual(session.snapshot()["nodes"]["accumulate"], 10.0)

        restored = deserialize_model(encoded, resolve_type=TYPES.get)
        self.assertIsNot(restored.children["accumulate"], model.children["accumulate"])
        self.assertEqual(restored.children["accumulate"].value, 0.0)
        self.assertEqual(serialize_model(restored), encoded)
        self.assertAlmostEqual(
            TableExecutor(ExecutionSession(restored)).step({"power_w": 100.0}, 0.1)["energy_kj"],
            0.01,
        )

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            save_model(model, path)
            from_file = load_pipeline(path, resolve_type=TYPES.get)
        self.assertEqual(serialize_model(from_file), encoded)

    def test_expanded_hierarchy_and_cdc_round_trip_without_library_files(self):
        model = load_pipeline(CONFIG / "examples/thermal/thermal_sil.json", resolve_type=TYPES.get)
        encoded = serialize_model(model)
        restored = deserialize_model(encoded, resolve_type=TYPES.get)
        self.assertEqual(serialize_model(restored), encoded)
        self.assertEqual(expanded_graph(restored), expanded_graph(model))
        self.assertEqual(len(expanded_graph(restored)["channels"]), 4)
        self.assertEqual(
            restored.children["controller"].children["loop"].children["pid"].kp,
            0.9,
        )

    def test_rejects_unknown_version_and_invalid_cdc(self):
        model = load_pipeline(CONFIG / "examples/thermal/thermal_sil.json", resolve_type=TYPES.get)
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
