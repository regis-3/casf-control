import ctypes
import json
import math
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS
from test_generated_pipeline_c import compile_generated


ROOT = Path(__file__).resolve().parents[1]
SCENARIO = ROOT / "config" / "scenarios" / "thermal_reconfigure.json"


class Update(ctypes.Structure):
    _fields_ = [("index", ctypes.c_uint32), ("value", ctypes.c_float)]


class CliReconfigureParityTests(unittest.TestCase):
    def test_scenario_actions_match_python_and_generated_c(self):
        scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
        pipe = SchemaCompiler(SCHEMA_DIRS).compile(scenario["schema"])
        with tempfile.TemporaryDirectory() as directory:
            c_step, _, c_pool, _ = compile_generated(pipe, directory, symbol="sil_reconfigure")
            c = ctypes.CDLL(str(Path(directory, "libmodel.so")))
            c_apply = c.sil_reconfigure_apply_config
            c_apply.argtypes = [ctypes.POINTER(Update), ctypes.c_uint32]
            c_apply.restype = ctypes.c_bool
            c_get = c.sil_reconfigure_get_config
            c_get.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
            c_get.restype = ctypes.c_bool
            domains = pipe.cdc_static_layout()["domains"]
            config_ids = {name: index for index, name in enumerate(pipe.plan.cfg_slot_names)}
            for number, action in enumerate(scenario["steps"]):
                if "config" in action:
                    values = action["config"]
                    self.assertEqual(pipe.apply_config(values), len(values))
                    updates = (Update * len(values))(
                        *(Update(config_ids[name], value) for name, value in values.items()))
                    self.assertTrue(c_apply(updates, len(values)))
                    for name, expected in values.items():
                        actual = ctypes.c_float()
                        self.assertTrue(c_get(config_ids[name], ctypes.byref(actual)))
                        self.assertTrue(math.isclose(actual.value, expected, rel_tol=1e-6))
                else:
                    domain = action["domain"]
                    for name, value in action.get("inputs", {}).items():
                        c_pool[pipe.indices[domain].in_ports[name]] = value
                    pipe.step(index=domain, dt=action.get("dt"), inputs=action.get("inputs", {}))
                    self.assertTrue(c_step(domains[domain], action.get("dt", 0.0), "dt" in action))
                for name in scenario["observe"]:
                    expected = pipe.probe(name)
                    actual = c_pool[pipe.resolve_slot(name)]
                    with self.subTest(step=number, signal=name):
                        self.assertTrue(math.isclose(actual, expected, rel_tol=2e-5,
                                                     abs_tol=2e-5), (actual, expected))


if __name__ == "__main__":
    unittest.main()
