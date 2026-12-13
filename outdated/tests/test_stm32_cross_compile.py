import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from control_model.compiler import SchemaCompiler
from examples.thermal_sil import SCHEMA_DIRS


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT.parent / "casf-runtime"


@unittest.skipUnless(shutil.which("arm-none-eabi-gcc") and
                     (RUNTIME / "include/casf/runtime/ipc.h").is_file(),
                     "ARM toolchain and sibling casf-runtime are required")
class Stm32CrossCompileTests(unittest.TestCase):
    def test_static_controller_and_owner_compile_for_cortex_m4(self):
        with tempfile.TemporaryDirectory() as directory:
            generated_dir = Path(directory)
            firmware = SchemaCompiler(SCHEMA_DIRS).compile("ThermalControllerFirmware")
            _, generated = firmware.export_c(generated_dir, "thermal_controller")
            sources = [
                *(ROOT / "c_runtime" / name for name in (
                    "cs_cdc.c", "cs_ops.c", "cs_pipeline.c")),
                generated,
                ROOT / "system/cs_owner.c",
                ROOT / "stm32cube/thermal_controller/thermal_controller_board.c",
                ROOT / "stm32cube/thermal_controller/thermal_controller_owner.c",
                RUNTIME / "core/ipc.c",
            ]
            for source in sources:
                with self.subTest(source=source.name):
                    target = generated_dir / f"{source.stem}.o"
                    subprocess.run([
                        "arm-none-eabi-gcc", "-std=c11", "-O2", "-Wall", "-Wextra",
                        "-Werror", "-ffreestanding", "-mcpu=cortex-m4", "-mthumb",
                        "-mfloat-abi=soft", "-I", str(ROOT / "c_runtime"),
                        "-I", str(ROOT / "system"),
                        "-I", str(ROOT / "stm32cube/thermal_controller"),
                        "-I", str(RUNTIME / "include"), "-I", directory,
                        "-c", str(source), "-o", str(target),
                    ], check=True, capture_output=True, text=True)
                    self.assertGreater(target.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
