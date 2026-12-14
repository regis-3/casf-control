import subprocess
import tempfile
import unittest
from pathlib import Path

from examples.stm32_thermal.export_model import ROOT, SYMBOL, load_controller


class Stm32ThermalTests(unittest.TestCase):
    def test_owner_task_polling_with_mock_pwm(self):
        example = ROOT / "examples/stm32_thermal"
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            _, source = load_controller().start().export_c(work, SYMBOL)
            runtime = sorted((work / "c_runtime").glob("*.c"))
            executable = work / "adapter"
            subprocess.run(
                ["cc", "-std=c11", "-O2", "-ffp-contract=off", "-Wall", "-Wextra", "-Werror", "-pedantic",
                 "-I", work, source, example / "thermal_adapter.c", example / "thermal_adapter_host.c",
                 *runtime, "-lm", "-o", executable],
                check=True,
            )
            subprocess.run([executable], check=True, capture_output=True)
