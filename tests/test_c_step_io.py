import ctypes
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler


ROOT = Path(__file__).resolve().parents[1]


class PortValue(ctypes.Structure):
    _fields_ = [("slot", ctypes.c_uint32), ("value", ctypes.c_float)]


class CStepIoTests(unittest.TestCase):
    def test_packet_validation_and_repeated_table_execution(self) -> None:
        schema = {
            "id": "Pair", "domains": {"tick": {"dt": 0.01}},
            "in": {"a": "f32", "b": "f32"}, "out": {"difference": "f32"},
            "nodes": [{"id": "subtract", "type": "Subtractor", "domain": "tick"}],
            "links": [
                {"from": "in.a", "to": "subtract.in1"},
                {"from": "in.b", "to": "subtract.in2"},
                {"from": "subtract.out", "to": "out.difference"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "pair.json").write_text(json.dumps(schema), encoding="utf-8")
            pipe = SchemaCompiler(directory).compile("Pair")
            _, source = pipe.export_c(directory, "pair")
            library = Path(directory, "libpair.so")
            subprocess.run([
                "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                "-I", str(ROOT / "c_runtime"), "-I", directory,
                *(str(ROOT / "c_runtime" / name) for name in (
                    "control_model_cdc.c", "control_model_ops.c", "control_model_pipeline.c")),
                str(source), "-lm", "-o", str(library),
            ], check=True, capture_output=True, text=True)
            c = ctypes.CDLL(str(library))
            c.pair_init.restype = ctypes.c_bool
            c.pair_step_io.argtypes = [ctypes.c_uint32, ctypes.c_float, ctypes.c_bool,
                                       ctypes.POINTER(PortValue), ctypes.c_uint32,
                                       ctypes.POINTER(PortValue), ctypes.c_uint32]
            c.pair_step_io.restype = ctypes.c_bool
            self.assertTrue(c.pair_init())
            index = pipe.indices["tick"]
            result = PortValue(index.out_ports["difference"], 0.0)

            def tick(a, b):
                values = (PortValue * 2)(PortValue(index.in_ports["a"], a),
                                         PortValue(index.in_ports["b"], b))
                return c.pair_step_io(0, 0.0, False, values, 2, ctypes.byref(result), 1)

            for a, b in ((11.0, 1.0), (22.0, 2.0), (33.0, 3.0)):
                self.assertTrue(tick(a, b))
                self.assertEqual(result.value, a - b)
            self.assertFalse(tick(44.0, math.nan))
            self.assertTrue(c.pair_step_io(0, 0.0, False, None, 0, ctypes.byref(result), 1))
            self.assertEqual(result.value, 30.0)


if __name__ == "__main__":
    unittest.main()
