from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from mediator import EventMediator
from simulator import SimulationRunner


@dataclass(frozen=True)
class MissionStep:
    at: float
    action: str
    params: Dict[str, Any]


class GimbalMissionTask:
    """Декларативний сценарій команд місії (Рівень 3), незалежний від заліза чи симуляції."""

    def __init__(self, bus: EventMediator) -> None:
        self.bus = bus
        self._steps: List[MissionStep] = []

    def add_step(self, at: float, action: str, **params: Any) -> GimbalMissionTask:
        self._steps.append(MissionStep(at=at, action=action.upper(), params=params))
        return self

    def attach(self, runner: SimulationRunner) -> None:
        """Планує всі кроки місії у дискретно-подієвому симуляторі."""
        for step in self._steps:
            if step.action == "ARM":
                runner.add_event(
                    at=step.at,
                    topic="sys.arm",
                    data={"armed": bool(step.params.get("armed", True))},
                    priority=3,
                )
            elif step.action == "DISARM":
                runner.add_event(
                    at=step.at,
                    topic="sys.disarm",
                    data={},
                    priority=3,
                )
            elif step.action == "SLEW":
                runner.add_event(
                    at=step.at,
                    topic="can.joy",
                    data={
                        "joy_yaw": float(step.params.get("yaw", 0.0)),
                        "joy_pitch": float(step.params.get("pitch", 0.0)),
                    },
                    dt=float(step.params.get("dt", 0.02)),
                    priority=4,
                )
            else:
                raise ValueError(f"Unknown mission action: '{step.action}'")
