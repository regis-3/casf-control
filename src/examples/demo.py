"""Run the thermal chamber SIL example with PYTHONPATH=src."""

from __future__ import annotations

import argparse
from pathlib import Path

from examples.thermal_sil import build_pipeline, sample_outputs, scenario_actions


def main() -> None:
    parser = argparse.ArgumentParser(description="Thermal chamber control-model SIL demo")
    parser.add_argument("--export-c", type=Path, metavar="DIR", help="write generated C model data to DIR")
    args = parser.parse_args()

    pipeline = build_pipeline()
    if args.export_c is not None:
        header, source = pipeline.export_c(args.export_c, symbol="thermal_sil")
        print(f"C model: {header} and {source}")

    print("time_s  target_C  chamber_C  sensor_C  heater")
    for action in scenario_actions():
        pipeline.step(index=action.domain, inputs=action.inputs)
        if action.domain == "plant_50hz" and action.tick % 25 == 0:
            sample = sample_outputs(pipeline)
            print(
                f"{action.tick * 0.02:6.2f}  {sample['target']:8.2f}  "
                f"{sample['temperature']:9.2f}  {sample['measured']:8.2f}  {sample['heater']:6.2f}"
            )


if __name__ == "__main__":
    main()
