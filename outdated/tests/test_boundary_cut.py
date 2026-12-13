import math
import json
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import GraphCompilationError, SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS, scenario_actions
from test_generated_pipeline_c import compile_generated


class BoundaryCutTests(unittest.TestCase):
    def test_cross_unit_cdc_is_explicit_external_transport(self) -> None:
        for mode in ("zoh", "unit_delay", "fifo", "pulse"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                schema = {
                    "id": "CrossUnitCdc", "domains": {"producer": {"dt": 0.01},
                                                          "consumer": {"dt": 0.02}},
                    "in": {"x": "f32"}, "out": {"y": "f32"},
                    "nodes": [
                        {"id": "source", "type": "Gain", "domain": "producer", "unit": "host"},
                        {"id": "sink", "type": "Gain", "domain": "consumer", "unit": "target",
                         "params": {"k": 2.0}},
                    ],
                    "links": [
                        {"from": "in.x", "to": "source.in"},
                        {"from": "source.out", "to": "sink.in",
                         "cdc": {"type": mode, "init": -1.0, "capacity": 2}},
                        {"from": "sink.out", "to": "out.y"},
                    ],
                }
                Path(directory, "cross.json").write_text(json.dumps(schema), encoding="utf-8")
                compiler = SchemaCompiler(directory)
                full = compiler.compile("CrossUnitCdc")
                host = compiler.compile("CrossUnitCdc", target_unit="host")
                target = compiler.compile("CrossUnitCdc", target_unit="target")
                self.assertEqual(len(full.plan.cdc_links), 1)
                self.assertEqual(len(host.plan.cdc_links), 0)
                self.assertEqual(len(target.plan.cdc_links), 0)
                outbound, = host.plan.boundary_cdc
                inbound, = target.plan.boundary_cdc
                self.assertEqual((outbound.direction, inbound.direction), ("output", "input"))
                self.assertEqual((outbound.port, inbound.port), ("source.out", "source.out"))
                for link in (outbound, inbound):
                    self.assertEqual((link.mode, link.init, link.capacity),
                                     (mode, -1.0, 2 if mode == "fifo" else 0))
                    self.assertEqual((link.producer_domain, link.consumer_domain),
                                     ("producer", "consumer"))
                self.assertEqual(host.step(index="producer", inputs={"x": 4.0})["source.out"], 4.0)
                self.assertEqual(target.step(index="consumer", inputs={"source.out": 4.0})["y"], 8.0)

    def test_cross_unit_cdc_fanout_to_two_domains_keeps_two_ports(self) -> None:
        schema = {
            "id": "CrossUnitFanout", "domains": {"source_tick": {"dt": 0.01},
                                                   "left_tick": {"dt": 0.02},
                                                   "right_tick": {"dt": 0.03}},
            "in": {"x": "f32"}, "out": {"left": "f32", "right": "f32"},
            "nodes": [
                {"id": "source", "type": "Gain", "domain": "source_tick", "unit": "host"},
                {"id": "left", "type": "Gain", "domain": "left_tick", "unit": "target"},
                {"id": "right", "type": "Gain", "domain": "right_tick", "unit": "target"},
            ],
            "links": [
                {"from": "in.x", "to": "source.in"},
                {"from": "source.out", "to": "left.in", "cdc": "zoh"},
                {"from": "source.out", "to": "right.in", "cdc": "zoh"},
                {"from": "left.out", "to": "out.left"},
                {"from": "right.out", "to": "out.right"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "fanout.json").write_text(json.dumps(schema), encoding="utf-8")
            cut = SchemaCompiler(directory).compile("CrossUnitFanout", target_unit="target")
            self.assertEqual({link.port for link in cut.plan.boundary_cdc},
                             {"source.out", "right.in"})
            self.assertEqual(cut.step(index="left_tick", inputs={"source.out": 2.0})["left"], 2.0)
            self.assertEqual(cut.step(index="right_tick", inputs={"right.in": 3.0})["right"], 3.0)

    def test_external_signal_fanout_reaches_every_cut_input(self) -> None:
        schema = {
            "id": "FanoutCut", "domains": {"tick": {"dt": 0.1}},
            "in": {"x": "f32"}, "out": {"left": "f32", "right": "f32"},
            "nodes": [
                {"id": "source", "type": "Gain", "domain": "tick", "unit": "host"},
                {"id": "left", "type": "Gain", "domain": "tick", "unit": "target",
                 "params": {"k": 2.0}},
                {"id": "right", "type": "Gain", "domain": "tick", "unit": "target",
                 "params": {"k": 3.0}},
            ],
            "links": [
                {"from": "in.x", "to": "source.in"},
                {"from": "source.out", "to": "left.in"},
                {"from": "source.out", "to": "right.in"},
                {"from": "left.out", "to": "out.left"},
                {"from": "right.out", "to": "out.right"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "fanout.json").write_text(json.dumps(schema), encoding="utf-8")
            cut = SchemaCompiler(directory).compile("FanoutCut", target_unit="target")
            self.assertEqual(cut.step(index="tick", inputs={"source.out": 2.0}),
                             {"left": 4.0, "right": 6.0})
            c_step, _, c_pool, _ = compile_generated(cut, directory, "fanout_cut")
            index = cut.indices["tick"]
            c_pool[index.in_ports["source.out"]] = 2.0
            self.assertTrue(c_step(0, 0.0, False))
            self.assertEqual(c_pool[index.out_ports["left"]], 4.0)
            self.assertEqual(c_pool[index.out_ports["right"]], 6.0)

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
