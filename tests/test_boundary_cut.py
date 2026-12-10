import math
import tempfile
import unittest

from control_model.compiler import GraphCompilationError, SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS, scenario_actions
from test_generated_pipeline_c import compile_generated


class BoundaryCutTests(unittest.TestCase):
    def test_environment_cut_retains_only_its_internal_cdc(self) -> None:
        compiler = SchemaCompiler(SCHEMA_DIRS)
        full = compiler.compile("ThermalSil")
        cut = compiler.compile("ThermalSil", target_unit="sil_environment")
        self.assertEqual(full.plan.pool_size, 53)
        self.assertEqual(cut.plan.pool_size, 19)
        self.assertEqual(len(cut.table), 8)
        self.assertEqual(set(cut.indices), {"command_irq", "sensor_25hz", "plant_50hz"})
        self.assertEqual(cut.cdc_static_layout()["channel_count"], 1)
        self.assertIn("controller.out.heater", cut.indices["plant_50hz"].in_ports)
        self.assertIn("sensor.out.measured", cut.indices["sensor_25hz"].out_ports)
        with tempfile.TemporaryDirectory() as directory:
            c_step, _, c_pool, header = compile_generated(cut, directory, "thermal_environment_cut")
            self.assertIn("#define THERMAL_ENVIRONMENT_CUT_POOL_SIZE 19u", header)
            domain_ids = {name: number for number, name in enumerate(cut.indices)}
            heater_held = heater_pending = 0.0
            for action in scenario_actions():
                full.step(index=action.domain, inputs=action.inputs)
                if action.domain == "control_10hz":
                    heater_held, heater_pending = heater_pending, full.probe("out.heater")
                    continue
                inputs = dict(action.inputs)
                if action.domain == "plant_50hz":
                    inputs["controller.out.heater"] = heater_held
                result = cut.step(index=action.domain, inputs=inputs)
                index = cut.indices[action.domain]
                for name, value in inputs.items():
                    c_pool[index.in_ports[name]] = value
                self.assertTrue(c_step(domain_ids[action.domain], 0.0, False))
                for name, value in result.items():
                    self.assertTrue(math.isclose(c_pool[index.out_ports[name]], value,
                                                 rel_tol=2e-4, abs_tol=0.002), name)
                for name in ("target", "measured", "temperature"):
                    if name in result:
                        self.assertTrue(math.isclose(result[name], full.probe(f"out.{name}"),
                                                     rel_tol=2e-4, abs_tol=0.002), name)

        saved = cut.snapshot()
        self.assertEqual((len(saved["pool"]), len(saved["channels"])), (19, 1))
        cut.step(index="plant_50hz", inputs={"ambient": 18.0, "controller.out.heater": 0.3})
        cut.restore(saved)
        self.assertEqual(cut.snapshot(), saved)

    def test_controller_unit_cut_matches_full_thermal_model_and_c(self) -> None:
        compiler = SchemaCompiler(SCHEMA_DIRS)
        with self.assertRaisesRegex(GraphCompilationError, "has no operators"):
            compiler.compile("ThermalSil", target_unit="missing_unit")
        full = compiler.compile("ThermalSil")
        cut = compiler.compile("ThermalSil", target_unit="controller_mcu")
        self.assertEqual(full.plan.pool_size, 53)
        self.assertEqual(cut.plan.pool_size, 10)

        self.assertEqual([row.path for row in cut.table],
                         ["controller.error", "controller.loop.pid", "controller.loop.limit"])
        self.assertEqual(set(cut.indices), {"control_10hz"})
        self.assertEqual(cut.cdc_static_layout()["channel_count"], 0)
        index = cut.indices["control_10hz"]
        self.assertEqual(set(index.in_ports), {"command.out", "sensor.out.measured"})
        self.assertEqual(set(index.out_ports), {"heater", "controller.out.heater"})
        self.assertEqual(set(cut.plan.top_out_ports), {"heater"})

        with tempfile.TemporaryDirectory() as directory:
            c_step, _, c_pool, header = compile_generated(cut, directory, "thermal_controller_cut")
            self.assertIn("#define THERMAL_CONTROLLER_CUT_POOL_SIZE 10u", header)
            target = measurement = 22.0
            control_ticks = 0
            for action in scenario_actions():
                full_result = full.step(index=action.domain, inputs=action.inputs)
                if action.domain == "command_irq":
                    target = full.probe("out.target")
                elif action.domain == "sensor_25hz":
                    measurement = full.probe("out.measured")
                elif action.domain == "control_10hz":
                    inputs = {"command.out": target, "sensor.out.measured": measurement}
                    cut_result = cut.step(index="control_10hz", inputs=inputs)
                    for name, value in inputs.items():
                        c_pool[index.in_ports[name]] = value
                    self.assertTrue(c_step(0, 0.0, False))
                    self.assertEqual(cut_result["heater"], full_result["heater"])
                    self.assertTrue(math.isclose(c_pool[index.out_ports["heater"]],
                                                 full_result["heater"], rel_tol=2e-4, abs_tol=0.002))
                    control_ticks += 1
            self.assertEqual(control_ticks, 61)

        saved = cut.snapshot()
        self.assertEqual(len(saved["pool"]), 10)
        cut.step(index="control_10hz", inputs={"command.out": 28.0, "sensor.out.measured": 21.0})
        cut.restore(saved)
        self.assertEqual(cut.snapshot(), saved)
        self.assertEqual(set(cut.get_config()), {"controller.loop.pid.kp", "controller.loop.pid.ki",
                                                 "controller.loop.pid.i_limit", "controller.loop.limit.limit"})


if __name__ == "__main__":
    unittest.main()
