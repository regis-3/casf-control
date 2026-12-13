import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from control_model.compiler.c_exporter import export_pipeline_c
from control_model.compiler import SchemaCompiler
from control_model.execution import CompiledPlan, Pipeline
from examples.thermal_sil import SCHEMA_DIRS, build_pipeline, sample_outputs, scenario_actions


class PipelinePlanStateTests(unittest.TestCase):
    def test_compile_plan_separates_tables_from_execution_instances(self) -> None:
        compiler = SchemaCompiler(SCHEMA_DIRS)
        for unit in (None, "controller_mcu"):
            with self.subTest(unit=unit):
                plan = compiler.compile_plan("ThermalSil", target_unit=unit)
                self.assertIsInstance(plan, CompiledPlan)
                wrapped = compiler.compile("ThermalSil", target_unit=unit).plan
                self.assertEqual(plan.pool_size, wrapped.pool_size)
                self.assertEqual(plan.slot_names, wrapped.slot_names)
                self.assertEqual([(r.path, r.in_slots, r.out_slots) for r in plan.table],
                                 [(r.path, r.in_slots, r.out_slots) for r in wrapped.table])
                first, second = Pipeline(plan), Pipeline(plan)
                self.assertEqual(first.snapshot(), second.snapshot())
                self.assertIsNot(first.state.pool, second.state.pool)
                with tempfile.TemporaryDirectory() as directory:
                    from_plan = plan.export_c(Path(directory, "plan"), symbol="thermal")
                    from_pipeline = first.export_c(Path(directory, "pipeline"), symbol="thermal")
                    self.assertEqual(from_plan[0].read_bytes(), from_pipeline[0].read_bytes())
                    self.assertEqual(from_plan[1].read_bytes(), from_pipeline[1].read_bytes())

    def test_shared_plan_has_independent_execution_states(self) -> None:
        first = build_pipeline()
        second = Pipeline(first.plan)

        self.assertIs(first.plan, second.plan)
        self.assertIsNot(first.state, second.state)
        self.assertIsNot(first.state.pool, second.state.pool)
        self.assertTrue(all(left is not right for left, right in
                            zip(first.state.channels, second.state.channels)))
        self.assertEqual(first.snapshot(), second.snapshot())

        second_initial = second.snapshot()
        for action in scenario_actions(last_tick=11):
            first.step(index=action.domain, inputs=action.inputs)
        self.assertEqual(second.snapshot(), second_initial)
        self.assertNotEqual(first.snapshot(), second_initial)

        second.restore(first.snapshot())
        self.assertEqual(first.snapshot(), second.snapshot())
        for action in scenario_actions(last_tick=15):
            if action.tick < 12:
                continue
            first.step(index=action.domain, inputs=action.inputs)
            second.step(index=action.domain, inputs=action.inputs)
            self.assertEqual(sample_outputs(first), sample_outputs(second))

        first.apply_config({"controller.loop.pid.kp": 1.2})
        self.assertEqual(second.get_config()["controller.loop.pid.kp"], 0.9)
        first.reset()
        self.assertEqual(first.get_config()["controller.loop.pid.kp"], 1.2)
        self.assertEqual(second.get_config()["controller.loop.pid.kp"], 0.9)
        self.assertEqual(first.plan.init_values[first.resolve_slot("controller.loop.pid.kp")], 0.9)

    def test_plan_is_immutable_and_c_export_does_not_read_runtime_state(self) -> None:
        pipeline = build_pipeline()
        plan = pipeline.plan
        with self.assertRaises(FrozenInstanceError):
            plan.pool_size = 0
        with self.assertRaises(TypeError):
            plan.indices["plant_50hz"] = plan.indices["plant_50hz"]
        with self.assertRaises(TypeError):
            plan.indices["plant_50hz"].in_ports["ambient"] = 0
        with self.assertRaises(TypeError):
            plan.table[0].in_slots[0] = 0

        with tempfile.TemporaryDirectory() as directory:
            before = Path(directory) / "before"
            after = Path(directory) / "after"
            header_a, source_a = pipeline.export_c(before, symbol="thermal")
            pipeline.apply_config({"controller.loop.pid.kp": 1.2})
            for action in scenario_actions(last_tick=20):
                pipeline.step(index=action.domain, inputs=action.inputs)
            header_b, source_b = pipeline.export_c(after, symbol="thermal")
            self.assertEqual(header_a.read_bytes(), header_b.read_bytes())
            self.assertEqual(source_a.read_bytes(), source_b.read_bytes())
            header_c, source_c = export_pipeline_c(pipeline, Path(directory) / "legacy", symbol="thermal")
            self.assertEqual(header_a.read_bytes(), header_c.read_bytes())
            self.assertEqual(source_a.read_bytes(), source_c.read_bytes())


if __name__ == "__main__":
    unittest.main()
