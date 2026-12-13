"""Deterministic multi-rate thermal chamber SIL scenario."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from control_model.compiler import SchemaCompiler
from control_model.execution import Pipeline


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_ROOT = PROJECT_ROOT / "config"
SCHEMA_DIRS = (
    CONFIG_ROOT / "library" / "controllers",
    CONFIG_ROOT / "library" / "plants",
    CONFIG_ROOT / "library" / "sensors",
    CONFIG_ROOT / "examples" / "thermal",
)
OUTPUTS = ("temperature", "measured", "heater", "target")


@dataclass(frozen=True)
class Action:
    tick: int
    domain: str
    inputs: dict[str, float]


def build_pipeline() -> Pipeline:
    return SchemaCompiler(SCHEMA_DIRS).compile("ThermalSil")


def scenario_actions(last_tick: int = 300) -> Iterator[Action]:
    """One tick is 20 ms; equal-time calls have this explicit priority order."""
    commands = {0: 26.0, 100: 24.0, 200: 21.0}
    for tick in range(last_tick + 1):
        if tick in commands:
            yield Action(tick, "command_irq", {"setpoint": commands[tick]})
        if tick % 5 == 0:
            yield Action(tick, "control_10hz", {})
        if tick % 2 == 0:
            yield Action(tick, "sensor_25hz", {})
        ambient = 20.0 if tick < 150 else 19.0
        yield Action(tick, "plant_50hz", {"ambient": ambient})


def sample_outputs(pipeline: Pipeline) -> dict[str, float]:
    return {name: pipeline.probe(f"out.{name}") for name in OUTPUTS}
