import unittest

from casf_control import Gain, Pipeline, export_model_descriptor


class ModelViewTests(unittest.TestCase):
    def test_exports_actual_pipeline_without_runtime_objects(self):
        model = Pipeline("controller", ("input",), ("output",))
        model.add(Gain("gain", k=2.0), inputs={"in": "in.input"})
        model.expose("output", "gain.out")

        view = export_model_descriptor(model)

        self.assertEqual(view["pipeline_id"], "controller")
        self.assertEqual(view["revision"], "authored")
        self.assertIn("controller.gain.k", {item["oid"] for item in view["parameters"]})
        parameter = next(item for item in view["parameters"] if item["oid"] == "controller.gain.k")
        self.assertTrue(parameter["mutable"])
        self.assertTrue(any(item["oid"] == "controller.gain.out" for item in view["signals"]))
        self.assertNotIn("deployment", view)


if __name__ == "__main__":
    unittest.main()
