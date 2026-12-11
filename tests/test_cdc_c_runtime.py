import ctypes
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_cdc_parity import compiled_pipeline


ROOT = Path(__file__).resolve().parent.parent


class CdcDesc(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint32) for name in (
        "mode", "src_slot", "dst_slot", "producer_domain", "consumer_domain", "fifo_offset", "fifo_capacity"
    )] + [("init", ctypes.c_float)]


class CdcState(ctypes.Structure):
    _fields_ = [("current", ctypes.c_float), ("next", ctypes.c_float), ("last", ctypes.c_float),
                ("head", ctypes.c_uint32), ("count", ctypes.c_uint32)]


class CdcRuntime(ctypes.Structure):
    _fields_ = [
        ("descs", ctypes.POINTER(CdcDesc)), ("states", ctypes.POINTER(CdcState)),
        ("channel_count", ctypes.c_uint32), ("fifo", ctypes.POINTER(ctypes.c_float)),
        ("fifo_size", ctypes.c_uint32), ("pool", ctypes.POINTER(ctypes.c_float)),
        ("pool_size", ctypes.c_uint32), ("domain_count", ctypes.c_uint32),
    ]


@unittest.skipUnless(shutil.which("cc"), "C compiler required for C runtime parity")
class CdcCRuntimeTests(unittest.TestCase):
    def test_static_c_runtime_matches_python_pipeline(self):
        for mode in ("zoh", "unit_delay", "fifo", "pulse"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                library = Path(directory, "libcontrol_model_cdc.so")
                subprocess.run([
                    "cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                    str(ROOT / "c_runtime" / "control_model_cdc.c"), "-o", str(library),
                ], check=True, capture_output=True, text=True)
                c = ctypes.CDLL(str(library))
                c.control_model_cdc_validate.argtypes = [ctypes.POINTER(CdcRuntime)]
                c.control_model_cdc_validate.restype = ctypes.c_bool
                c.control_model_cdc_init.argtypes = [ctypes.POINTER(CdcRuntime)]
                c.control_model_cdc_init.restype = ctypes.c_bool
                c.control_model_cdc_begin_domain.argtypes = [ctypes.POINTER(CdcRuntime), ctypes.c_uint32]
                c.control_model_cdc_begin_domain.restype = ctypes.c_bool
                c.control_model_cdc_end_domain.argtypes = [ctypes.POINTER(CdcRuntime), ctypes.c_uint32]
                c.control_model_cdc_end_domain.restype = ctypes.c_bool

                pipe = compiled_pipeline({"type": mode, "init": -5.0, "capacity": 2}, directory)
                layout = pipe.cdc_static_layout()
                self.assertEqual(layout["channel_count"], 1)
                descriptors = (CdcDesc * 1)(*[
                    CdcDesc(**item) for item in layout["channels"]
                ])
                states = (CdcState * 1)()
                fifo = (ctypes.c_float * max(1, layout["fifo_size"]))()
                pool = (ctypes.c_float * layout["pool_size"])()
                runtime = CdcRuntime(
                    descriptors, states, layout["channel_count"], fifo, layout["fifo_size"],
                    pool, layout["pool_size"], layout["domain_count"],
                )
                self.assertTrue(c.control_model_cdc_validate(ctypes.byref(runtime)))
                self.assertTrue(c.control_model_cdc_init(ctypes.byref(runtime)))
                fast_id, slow_id = layout["domains"]["fast"], layout["domains"]["slow"]
                src, dst = layout["channels"][0]["src_slot"], layout["channels"][0]["dst_slot"]

                def fast(value):
                    pipe.step(index="fast", inputs={"x": value})
                    self.assertTrue(c.control_model_cdc_begin_domain(ctypes.byref(runtime), fast_id))
                    pool[src] = value  # Gain(k=1) from this test schema.
                    self.assertTrue(c.control_model_cdc_end_domain(ctypes.byref(runtime), fast_id))

                def slow():
                    expected = pipe.step(index="slow")["y"]
                    self.assertTrue(c.control_model_cdc_begin_domain(ctypes.byref(runtime), slow_id))
                    actual = pool[dst]  # Gain(k=1) from this test schema.
                    self.assertTrue(c.control_model_cdc_end_domain(ctypes.byref(runtime), slow_id))
                    self.assertAlmostEqual(actual, expected, places=5)
                    return actual

                slow()
                fast(1.0)
                slow()
                fast(2.0)
                fast(3.0)
                slow()
                saved_python = pipe.snapshot()
                saved_pool = list(pool)
                saved_states = ctypes.string_at(ctypes.addressof(states), ctypes.sizeof(states))
                saved_fifo = list(fifo)
                slow()
                fast(4.0)
                result = slow()
                pipe.restore(saved_python)
                pool[:] = saved_pool
                ctypes.memmove(ctypes.addressof(states), saved_states, len(saved_states))
                fifo[:] = saved_fifo
                slow()
                fast(4.0)
                self.assertEqual(slow(), result)
                if mode == "fifo":
                    for value in (5.0, 6.0, 7.0):
                        fast(value)
                    self.assertEqual((slow(), slow()), (6.0, 7.0))

    def test_invalid_static_layout_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            library = Path(directory, "libcontrol_model_cdc.so")
            subprocess.run(["cc", "-std=c11", "-shared", "-fPIC", str(ROOT / "c_runtime" / "control_model_cdc.c"),
                            "-o", str(library)], check=True, capture_output=True, text=True)
            c = ctypes.CDLL(str(library))
            c.control_model_cdc_validate.argtypes = [ctypes.POINTER(CdcRuntime)]
            c.control_model_cdc_validate.restype = ctypes.c_bool
            desc = (CdcDesc * 1)(CdcDesc(mode=2, src_slot=0, dst_slot=1, producer_domain=0,
                                         consumer_domain=1, fifo_offset=0, fifo_capacity=0, init=0.0))
            states = (CdcState * 1)()
            pool = (ctypes.c_float * 2)()
            runtime = CdcRuntime(desc, states, 1, None, 0, pool, 2, 2)
            self.assertFalse(c.control_model_cdc_validate(ctypes.byref(runtime)))


if __name__ == "__main__":
    unittest.main()
