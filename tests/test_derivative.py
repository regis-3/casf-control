import tempfile
import unittest
from pathlib import Path

from casf_control import Constant, Derivative, ExecutionSession, Pipeline, TimeScale


class DerivativeTests(unittest.TestCase):
    def test_constant_is_stateless_math_node(self):
        self.assertEqual(Constant("c", value=2.5).start().step()["out"], 2.5)

    def test_constant_exports_to_c_without_an_input_port(self):
        model = Pipeline("constant", inputs=(), outputs=("value",))
        model.add(Constant("value", value=2.5))
        model.expose("value", "value.out")

        with tempfile.TemporaryDirectory() as directory:
            header, source = model.start().export_c(Path(directory), "constant")
            self.assertTrue(header.is_file())
            self.assertTrue(source.is_file())

    def test_first_sample_and_finite_difference(self):
        model = Pipeline("derivative", inputs=("x",), outputs=("dx",))
        model.add(Derivative("dx"), inputs={"in": "in.x"})
        model.expose("dx", "dx.out")
        session = ExecutionSession(model)

        self.assertEqual(session.step({"x": 10.0}, dt=0.1)["dx"], 0.0)
        self.assertAlmostEqual(session.step({"x": 10.5}, dt=0.1)["dx"], 5.0, places=5)

    def test_zero_dt_does_not_advance_state(self):
        model = Pipeline("derivative", inputs=("x",), outputs=("dx",))
        model.add(Derivative("dx"), inputs={"in": "in.x"})
        model.expose("dx", "dx.out")
        session = ExecutionSession(model)

        session.step({"x": 1.0}, dt=0.1)
        self.assertEqual(session.step({"x": 2.0}, dt=0.0)["dx"], 0.0)
        self.assertAlmostEqual(session.step({"x": 2.5}, dt=0.1)["dx"], 15.0, places=5)

    def test_failed_tick_restores_state(self):
        model = Pipeline("derivative", inputs=("x",), outputs=("dx",))
        model.add(Derivative("dx"), inputs={"in": "in.x"})
        model.expose("dx", "dx.out")
        session = ExecutionSession(model)

        session.step({"x": 1.0}, dt=0.1)
        with self.assertRaises(ValueError):
            session.step({"x": float("nan")}, dt=0.1)
        self.assertAlmostEqual(session.step({"x": 2.0}, dt=0.1)["dx"], 10.0, places=5)

    def test_time_scale_uses_tick_dt(self):
        model = Pipeline("time_scale", inputs=("x",), outputs=("scaled",))
        model.add(TimeScale("scale"), inputs={"in": "in.x"})
        model.expose("scaled", "scale.out")
        session = model.start()
        self.assertAlmostEqual(session.step({"x": 4.0}, dt=0.25)["scaled"], 1.0, places=5)


if __name__ == "__main__":
    unittest.main()
