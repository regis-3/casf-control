from __future__ import annotations

from models.pipeline import Pipeline
from .mediator import Event, EventMediator


class GimbalSupervisor:
    """Керує життєвим циклом контролера (ARM/DISARM) та таймаутом пульта (Failsafe)."""

    def __init__(self, ctrl: Pipeline, bus: EventMediator, joy_timeout_sec: float = 0.15) -> None:
        self.ctrl = ctrl
        self.bus = bus
        self.joy_timeout_sec = joy_timeout_sec
        self.state = "DISARMED"
        self.last_joy_ts = 0.0
        self._failsafe_triggered = False

        bus.subscribe("sys.arm", self._on_arm)
        bus.subscribe("can.joy", self._on_joy)

    def _on_arm(self, ev: Event) -> None:
        arm = bool(ev.data.get("armed", False))
        if arm and self.state != "ARMED":
            self.ctrl.reset()
            self.ctrl.enabled = True
            self.state = "ARMED"
            self.last_joy_ts = ev.timestamp
            self._failsafe_triggered = False
        elif not arm:
            self.ctrl.enabled = False
            self.ctrl.reset()
            self.state = "DISARMED"

    def _on_joy(self, ev: Event) -> None:
        self.last_joy_ts = ev.timestamp
        self._failsafe_triggered = False

    def check_health(self, now: float) -> None:
        if self.state == "ARMED" and (now - self.last_joy_ts) > self.joy_timeout_sec:
            if not self._failsafe_triggered:
                self._failsafe_triggered = True
                self.bus.publish("can.joy", {"joy_yaw": 0.0, "joy_pitch": 0.0}, dt=0.0, timestamp=now)