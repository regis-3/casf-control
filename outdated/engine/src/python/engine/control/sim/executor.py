from __future__ import annotations

from typing import Any, Callable, Dict, Optional

from mediator import Event, EventMediator
from models.pipeline import Pipeline
from simulator import SimulationRunner


class PipelineExecutor:
    """Зв'язує події та таймери рантайму з індексами виконання Pipeline + контролює failsafe."""

    def __init__(
        self,
        pipeline: Pipeline,
        bus: EventMediator,
        joy_timeout_sec: float = 0.15,
    ) -> None:
        self.pipeline = pipeline
        self.bus = bus
        self.joy_timeout_sec = joy_timeout_sec

        self.state: str = "DISARMED"
        self.pipeline.enabled = False

        self._last_joy_ts: Optional[float] = None
        self._last_outputs: Dict[str, Dict[str, float]] = {}

        # Системні підписки на керування станом підвісу
        self.bus.subscribe("sys.arm", self._on_arm)
        self.bus.subscribe("sys.disarm", self._on_disarm)

    def _on_arm(self, ev: Event) -> None:
        armed = bool(ev.data.get("armed", True))
        if armed:
            self.state = "ARMED"
            self.pipeline.enabled = True
        else:
            self._on_disarm(ev)

    def _on_disarm(self, ev: Event) -> None:
        self.state = "DISARMED"
        self.pipeline.enabled = False
        self.pipeline.reset()

    def bind_event_domain(
        self,
        topic: str,
        domain: str,
        default_dt: Optional[float] = None,
    ) -> None:
        """Прив'язує подію EventMediator до запуску конкретного індексу Pipeline."""
        def handler(ev: Event) -> None:
            if topic == "can.joy":
                self._last_joy_ts = ev.timestamp
                if self.state == "FAILSAFE":
                    self.state = "ARMED"
                    self.pipeline.enabled = True

            dt = ev.dt if ev.dt > 0.0 else default_dt
            inputs = {k: float(v) for k, v in ev.data.items() if isinstance(v, (int, float))}
            self._last_outputs[domain] = self.pipeline.step(dt=dt, index=domain, inputs=inputs)

        self.bus.subscribe(topic, handler)

    def schedule_domain(
        self,
        runner: SimulationRunner,
        domain: str,
        rate_hz: float,
        phase_sec: float = 0.0,
        priority: int = 10,
    ) -> None:
        """Реєструє періодичний тік індексу у SimulationRunner + перевірку таймауту."""
        def tick(t: float, dt: float) -> None:
            if (
                self.state == "ARMED"
                and self._last_joy_ts is not None
                and (t - self._last_joy_ts) > self.joy_timeout_sec
            ):
                self.state = "FAILSAFE"
                self.pipeline.enabled = False

            self._last_outputs[domain] = self.pipeline.step(dt=dt, index=domain)

        runner.add_periodic(rate_hz=rate_hz, callback=tick, phase_sec=phase_sec, priority=priority)

    def on_telemetry(
        self,
        period_sec: float,
        callback: Callable[[float, str, Dict[str, float]], None],
    ) -> None:
        """Підписка на періодичний зріз телеметрії зі слотів Pipeline."""
        def tel_tick(t: float, _dt: float) -> None:
            snapshot: Dict[str, float] = {}
            for outs in self._last_outputs.values():
                snapshot.update(outs)
            for key in ("gyro_z", "gyro_y", "enc_pitch", "cmd_yaw", "cmd_pitch"):
                if key not in snapshot:
                    try:
                        snapshot[key] = self.pipeline.probe(f"out.{key}")
                    except KeyError:
                        pass
            callback(t, self.state, snapshot)

        # Використовуємо подію таймера, якщо runner передасть її, або окремий періодичний виклик
        self._telemetry_cfg = (period_sec, tel_tick)

    def attach_telemetry(self, runner: SimulationRunner) -> None:
        """Підключає налаштовану телеметрію до SimulationRunner."""
        if hasattr(self, "_telemetry_cfg"):
            period_sec, tel_tick = self._telemetry_cfg
            runner.add_periodic(rate_hz=1.0 / period_sec, callback=tel_tick, phase_sec=0.0, priority=50)

    def last_outputs(self, domain: str) -> Dict[str, float]:
        return dict(self._last_outputs.get(domain, {}))