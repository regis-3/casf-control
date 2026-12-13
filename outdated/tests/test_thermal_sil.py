import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from examples.thermal_sil import OUTPUTS, build_pipeline, sample_outputs, scenario_actions
from test_generated_pipeline_c import compile_generated


ROOT = Path(__file__).resolve().parent.parent


class ThermalSilTests(unittest.TestCase):
    def test_python_and_generated_c_trajectories(self) -> None:
        pipeline = build_pipeline()
        self.assertEqual(pipeline.get_config()["controller.loop.pid.kp"], 0.9)
        self.assertEqual(len(pipeline.indices), 4)
        self.assertEqual(pipeline.cdc_static_layout()["channel_count"], 4)

        with tempfile.TemporaryDirectory() as directory:
            c_step, _, c_pool, _ = compile_generated(pipeline, directory, "thermal_sil")
            domains = pipeline.cdc_static_layout()["domains"]
            output_slots = {name: pipeline.resolve_slot(f"out.{name}") for name in OUTPUTS}
            checkpoints = {}
            max_error = 0.0
            frames = 0

            for action in scenario_actions():
                pipeline.step(index=action.domain, inputs=action.inputs)
                for name, value in action.inputs.items():
                    c_pool[pipeline.indices[action.domain].in_ports[name]] = value
                self.assertTrue(c_step(domains[action.domain], 0.0, False))

                frame = sample_outputs(pipeline)
                for name, expected in frame.items():
                    actual = c_pool[output_slots[name]]
                    error = abs(actual - expected)
                    max_error = max(max_error, error)
                    self.assertTrue(
                        math.isclose(actual, expected, rel_tol=2e-4, abs_tol=0.002),
                        f"tick={action.tick}, domain={action.domain}, signal={name}, "
                        f"Python={expected}, C={actual}",
                    )

                if action.domain == "plant_50hz":
                    frames += 1
                    if action.tick in (0, 50, 100, 150, 200, 250, 300):
                        checkpoints[action.tick] = frame

            self.assertEqual(frames, 301)
            self.assertLess(max_error, 0.002)
            self.assertAlmostEqual(checkpoints[0]["temperature"], 21.994, delta=0.01)
            self.assertGreater(checkpoints[100]["temperature"], 25.0)
            self.assertLess(checkpoints[100]["heater"], 0.0)
            self.assertEqual(checkpoints[200]["target"], 21.0)
            self.assertEqual(checkpoints[200]["heater"], -1.0)
            self.assertAlmostEqual(checkpoints[300]["temperature"], 21.05, delta=0.1)

    def test_demo_runs_and_exports_c(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
            result = subprocess.run(
                [sys.executable, str(ROOT / "src" / "examples" / "demo.py"), "--export-c", directory],
                cwd=ROOT, env=env, capture_output=True, text=True, check=True,
            )
            self.assertIn("6.00", result.stdout)
            self.assertIn("thermal_sil_pipeline.c", result.stdout)
            self.assertTrue((Path(directory) / "thermal_sil_pipeline.h").is_file())
            self.assertTrue((Path(directory) / "thermal_sil_pipeline.c").is_file())


if __name__ == "__main__":
    unittest.main()
