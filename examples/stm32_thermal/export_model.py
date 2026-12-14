"""Generate the model used by the STM32 thermal adapter."""

from pathlib import Path
import sys

from control_model import Clamp, PID, Subtractor, load_pipeline

ROOT = Path(__file__).resolve().parents[2]
SYMBOL = "thermal_controller"


def load_controller():
    types = {kind.type_name: kind for kind in (Clamp, PID, Subtractor)}
    return load_pipeline(ROOT / "config/examples/thermal/thermal_controller_firmware.json",
                         resolve_type=types.get)


if __name__ == "__main__":
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build/stm32_thermal"
    load_controller().start().export_c(output, SYMBOL)
