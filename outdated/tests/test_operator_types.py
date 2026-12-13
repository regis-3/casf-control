import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from control_model.compiler.operator_catalog_codegen import render
from control_model.execution.operators import OPS
from control_model.model.operator_types import OPERATOR_TYPES
from examples.thermal_sil import SCHEMA_DIRS
from test_generated_pipeline_c import compile_generated
import tempfile


ROOT = Path(__file__).resolve().parents[1]


class OperatorTypeTests(unittest.TestCase):
    def test_generated_c_metadata_matches_python_type_catalog(self):
        header, implementation = render()
        self.assertEqual(header, (ROOT / "c_runtime/cs_operator_catalog.h").read_text())
        self.assertEqual(implementation, (ROOT / "c_runtime/cs_operator_catalog.inc").read_text())
        self.assertEqual(set(OPS), set(OPERATOR_TYPES))
        for name, implementation_type in OPS.items():
            with self.subTest(operator=name):
                self.assertIs(implementation_type.definition, OPERATOR_TYPES[name])

    def test_integrator_pid_and_composite_have_distinct_instance_state(self):
        integrator = OPERATOR_TYPES["Integrator"]
        pid = OPERATOR_TYPES["PID_Basic"]
        self.assertEqual([field.name for field in integrator.state], ["val"])
        self.assertEqual([field.name for field in pid.state], ["integ"])
        self.assertEqual([field.name for field in pid.parameters], ["kp", "ki", "i_limit"])
        plan = SchemaCompiler(SCHEMA_DIRS).compile_plan("ThermalControllerFirmware")
        self.assertEqual([row.op_type for row in plan.table], ["Subtractor", "PID_Basic", "Clamp"])
        self.assertEqual(len(plan.state_slot_names), 1)
        self.assertIn("controller.loop.pid.state.integ", plan.state_slot_names)

    def test_parallel_pi_composite_runs_in_python_and_c(self):
        pipeline = SchemaCompiler(SCHEMA_DIRS).compile("ParallelPI")
        self.assertEqual([row.op_type for row in pipeline.table], ["Gain", "Integrator", "Adder"])
        self.assertEqual(len(pipeline.plan.state_slot_names), 1)
        with tempfile.TemporaryDirectory() as directory:
            step, _, pool, _ = compile_generated(pipeline, directory, "parallel_pi")
            domain = pipeline.cdc_static_layout()["domains"]["default"]
            input_slot = pipeline.indices["default"].in_ports["error"]
            output_slot = pipeline.resolve_slot("out.command")
            for value in (1.0, 2.0, -1.0):
                expected = pipeline.step(index="default", dt=0.1, inputs={"error": value})["command"]
                pool[input_slot] = value
                self.assertTrue(step(domain, 0.1, True))
                self.assertAlmostEqual(pool[output_slot], expected, places=5)


if __name__ == "__main__":
    unittest.main()
