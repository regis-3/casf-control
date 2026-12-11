import ctypes
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS, scenario_actions


ROOT = Path(__file__).resolve().parents[1]
READ = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.POINTER(ctypes.c_float))
WRITE = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_float)


class BoardIo(ctypes.Structure):
    _fields_ = [
        ("context", ctypes.c_void_p),
        ("read_target", READ),
        ("read_temperature", READ),
        ("write_heater", WRITE),
    ]


class ThermalControllerBoardTests(unittest.TestCase):
    def test_one_generated_c_plan_matches_full_sil_controller(self):
        compiler = SchemaCompiler(SCHEMA_DIRS)
        full = compiler.compile("ThermalSil")
        firmware = compiler.compile("ThermalControllerFirmware")
        self.assertEqual((len(firmware.table), len(firmware.indices), len(firmware.plan.cdc_links)),
                         (3, 1, 0))
        with tempfile.TemporaryDirectory() as directory:
            _, generated = firmware.export_c(directory, "thermal_controller")
            library = Path(directory, "libcontroller_board.so")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                "-I", str(ROOT / "c_runtime"),
                "-I", str(ROOT / "stm32cube" / "thermal_controller"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "control_model_cdc.c", "control_model_ops.c", "control_model_pipeline.c")),
                str(generated),
                str(ROOT / "stm32cube" / "thermal_controller" / "thermal_controller_board.c"),
                "-lm", "-o", str(library),
            ], check=True, capture_output=True, text=True)
            c = ctypes.CDLL(str(library))
            c.thermal_controller_board_init.argtypes = [ctypes.POINTER(BoardIo)]
            c.thermal_controller_board_init.restype = ctypes.c_bool
            c.thermal_controller_board_tick.restype = ctypes.c_bool
            c.thermal_controller_board_reset.restype = ctypes.c_bool
            c.thermal_controller_board_apply_pid.argtypes = [ctypes.c_float] * 3
            c.thermal_controller_board_apply_pid.restype = ctypes.c_bool

            signals = {"target": 22.0, "measured": 22.0, "heater": None,
                       "valid": True, "write_valid": True}

            @READ
            def read_target(_context, value):
                if not signals["valid"]:
                    return False
                value[0] = signals["target"]
                return True

            @READ
            def read_temperature(_context, value):
                value[0] = signals["measured"]
                return True

            @WRITE
            def write_heater(_context, value):
                signals["heater"] = float(value)
                return signals["write_valid"]

            io = BoardIo(None, read_target, read_temperature, write_heater)
            self.assertFalse(c.thermal_controller_board_tick())
            self.assertFalse(c.thermal_controller_board_apply_pid(0.4, 0.0, 2.0))
            self.assertTrue(c.thermal_controller_board_init(ctypes.byref(io)))
            self.assertEqual(signals["heater"], 0.0)

            count = 0
            for action in scenario_actions():
                expected = full.step(index=action.domain, inputs=action.inputs)
                if action.domain == "command_irq":
                    signals["target"] = full.probe("out.target")
                elif action.domain == "sensor_25hz":
                    signals["measured"] = full.probe("out.measured")
                elif action.domain == "control_10hz":
                    self.assertTrue(c.thermal_controller_board_tick())
                    self.assertTrue(math.isclose(signals["heater"], expected["heater"],
                                                 rel_tol=2e-4, abs_tol=0.002))
                    count += 1
            self.assertEqual(count, 61)

            self.assertTrue(c.thermal_controller_board_init(ctypes.byref(io)))
            signals["target"], signals["measured"] = 23.0, 22.0

            def compare_controller_tick():
                expected = firmware.step(index="control_10hz", inputs={
                    "target": signals["target"], "measurement": signals["measured"]})["heater"]
                self.assertTrue(c.thermal_controller_board_tick())
                self.assertTrue(math.isclose(signals["heater"], expected,
                                             rel_tol=2e-5, abs_tol=2e-5))
                return expected

            before = compare_controller_tick()
            self.assertTrue(c.thermal_controller_board_apply_pid(0.4, 0.0, 2.0))
            self.assertEqual(firmware.apply_config({
                "controller.loop.pid.kp": 0.4,
                "controller.loop.pid.ki": 0.0,
                "controller.loop.pid.i_limit": 2.0,
            }), 3)
            after = compare_controller_tick()
            self.assertLess(after, before)
            self.assertFalse(c.thermal_controller_board_apply_pid(0.1, 0.0, -1.0))
            with self.assertRaises(ValueError):
                firmware.apply_config({"controller.loop.pid.kp": 0.1,
                                       "controller.loop.pid.i_limit": -1.0})
            self.assertFalse(c.thermal_controller_board_apply_pid(float("nan"), 0.0, 2.0))
            self.assertAlmostEqual(compare_controller_tick(), after)
            firmware.reset()
            self.assertTrue(c.thermal_controller_board_reset())
            self.assertEqual(signals["heater"], 0.0)
            self.assertAlmostEqual(compare_controller_tick(), 0.4, places=5)

            self.assertFalse(c.thermal_controller_board_init(None))
            self.assertEqual(signals["heater"], 0.0)
            self.assertTrue(c.thermal_controller_board_init(ctypes.byref(io)))
            self.assertTrue(c.thermal_controller_board_reset())
            self.assertEqual(signals["heater"], 0.0)
            signals["valid"] = False
            self.assertFalse(c.thermal_controller_board_tick())
            self.assertEqual(signals["heater"], 0.0)
            signals["valid"] = True
            self.assertFalse(c.thermal_controller_board_tick())
            self.assertTrue(c.thermal_controller_board_init(ctypes.byref(io)))
            signals["write_valid"] = False
            self.assertFalse(c.thermal_controller_board_tick())
            self.assertFalse(c.thermal_controller_board_tick())
            signals["write_valid"] = True
            self.assertTrue(c.thermal_controller_board_init(ctypes.byref(io)))
            signals["measured"] = float("nan")
            self.assertFalse(c.thermal_controller_board_tick())
            self.assertEqual(signals["heater"], 0.0)


if __name__ == "__main__":
    unittest.main()
