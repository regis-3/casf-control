import tempfile
import unittest
from pathlib import Path

from casf_control import CsNode, export_node_schema, load_pipeline


class CsNodeSpecTests(unittest.TestCase):
    def test_interface_only_schema_builds_and_exports_without_python_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "motor_torque_mapping.json").write_text(
                '{"version": 1, "id": "MotorTorqueMapping", '
                '"in": {"control": "f32", "forward_current": "f32", "max_torque": "f32"}, '
                '"out": {"torque": "f32"}, "params": {"scale": 100000.0}}',
                encoding="utf-8",
            )
            (root / "pipeline.json").write_text(
                '{"version": 1, "id": "Pipeline", '
                '"in": {"control": "f32", "forward_current": "f32", "max_torque": "f32"}, '
                '"out": {"torque": "f32"}, '
                '"nodes": [{"id": "torque", "type": "MotorTorqueMapping"}], '
                '"links": [{"from": "in.control", "to": "torque.control"}, '
                '{"from": "in.forward_current", "to": "torque.forward_current"}, '
                '{"from": "in.max_torque", "to": "torque.max_torque"}, '
                '{"from": "torque.torque", "to": "out.torque"}]}',
                encoding="utf-8",
            )
            model = load_pipeline(root / "pipeline.json", resolve_type=lambda name: None)
            node = model.children["torque"]
            self.assertIsInstance(node, CsNode)
            self.assertEqual(node.type_name, "MotorTorqueMapping")
            self.assertEqual(node.input_types["control"], "f32")
            self.assertEqual(node.output_types["torque"], "f32")
            self.assertEqual(node.parameter_names, ("scale",))
            self.assertEqual(node.scale, 100000.0)
            artifact = export_node_schema(model, root / "pipeline.csn").read_bytes()
            self.assertIn(b"MotorTorqueMapping\0", artifact)
            with self.assertRaisesRegex(RuntimeError, "no implementation"):
                node.step(1.0, 0.0, 2.0, dt=0.001)


if __name__ == "__main__":
    unittest.main()
