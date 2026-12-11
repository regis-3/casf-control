import subprocess
import tempfile
import unittest
from pathlib import Path

from examples.thermal_sil import build_pipeline


ROOT = Path(__file__).resolve().parent.parent
C_RUNTIME = tuple(ROOT / "c_runtime" / name for name in (
    "control_model_cdc.c", "control_model_ops.c", "control_model_pipeline.c"
))


class CArtifactContractTests(unittest.TestCase):
    def test_version_memory_sizes_and_public_cube_calls(self) -> None:
        pipeline = build_pipeline()
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            header, source = pipeline.export_c(output, symbol="thermal_sil")
            header_text = header.read_text(encoding="utf-8")
            self.assertIn("#define THERMAL_SIL_ARTIFACT_VERSION 4u", header_text)
            self.assertIn("#define THERMAL_SIL_FIFO_SIZE 0u", header_text)

            program = output / "firmware_adapter.c"
            program.write_text('''
#include <stddef.h>
#include <stdio.h>
#include "thermal_sil_pipeline.c"

_Static_assert(THERMAL_SIL_ARTIFACT_VERSION == CONTROL_MODEL_C_ARTIFACT_VERSION, "version");
_Static_assert(THERMAL_SIL_POOL_SIZE > 0u, "pool");
_Static_assert(THERMAL_SIL_DOMAIN_COUNT == 4u, "domains");
_Static_assert(THERMAL_SIL_CDC_CHANNEL_COUNT == 4u, "channels");

int main(void) {
    const size_t actual_ram = sizeof(thermal_sil_pool) + sizeof(thermal_sil_next)
        + sizeof(thermal_sil_cdc_states) + sizeof(thermal_sil_fifo)
        + sizeof(thermal_sil_runtime);
    const size_t actual_flash = sizeof(thermal_sil_initial) + sizeof(thermal_sil_slots)
        + sizeof(thermal_sil_rows) + sizeof(thermal_sil_domain_rows)
        + sizeof(thermal_sil_domains) + sizeof(thermal_sil_config_slots)
        + sizeof(thermal_sil_top_outputs) + sizeof(thermal_sil_input_slots)
        + sizeof(thermal_sil_output_slots) + sizeof(thermal_sil_cdc_desc)
        + sizeof(thermal_sil_plan);
    if (THERMAL_SIL_RAM_OBJECT_BYTES != actual_ram ||
        THERMAL_SIL_FLASH_OBJECT_BYTES != actual_flash) return 1;
    if (!thermal_sil_init()) return 2;
    float *pool = thermal_sil_pool_data();
    if (pool != thermal_sil_instance()->pool) return 3;
    pool[THERMAL_SIL_IN_COMMAND_IRQ_SETPOINT] = 26.0f;
    if (!thermal_sil_step(THERMAL_SIL_DOMAIN_COMMAND_IRQ, 0.0f, false)) return 4;
    if (pool[THERMAL_SIL_OUT_COMMAND_IRQ_TARGET] != 26.0f) return 5;
    thermal_sil_reset();
    printf("%zu %zu\\n", actual_ram, actual_flash);
    return 0;
}
''', encoding="utf-8")
            binary = output / "firmware_adapter"
            subprocess.run([
                "cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(ROOT / "c_runtime"),
                "-I", str(output), *(str(path) for path in C_RUNTIME), str(program),
                "-lm", "-o", str(binary),
            ], check=True, capture_output=True, text=True)
            ram, flash = map(int, subprocess.run([str(binary)], check=True, capture_output=True,
                                                 text=True).stdout.split())
            self.assertGreater(ram, 0)
            self.assertGreater(flash, 0)

            header.write_text(header_text.replace("THERMAL_SIL_ARTIFACT_VERSION 4u",
                                                  "THERMAL_SIL_ARTIFACT_VERSION 5u"), encoding="utf-8")
            mismatch = subprocess.run([
                "cc", "-std=c11", "-fsyntax-only", "-I", str(ROOT / "c_runtime"),
                "-I", str(output), str(source),
            ], capture_output=True, text=True)
            self.assertNotEqual(mismatch.returncode, 0)
            self.assertIn("artifact versions differ", mismatch.stderr)


if __name__ == "__main__":
    unittest.main()
