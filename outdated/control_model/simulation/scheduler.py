from __future__ import annotations

import heapq
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from .events import EventMediator
from .scenario import ScenarioTrace, execute_scenario_step, parse_scenario
from ..execution import Pipeline


class SimulationRunner:
    """Discrete-event priority scheduler for multi-rate runtime harnesses. / Дискретно-подієвий планувальник для мультирейт-запусків."""

    def __init__(self, bus: EventMediator) -> None:
        self.bus = bus
        self._heap: List[Tuple[float, int, int, Callable[[float], None]]] = []
        self._seq = 0
        self.now = 0.0

    def _push(self, at: float, priority: int, fn: Callable[[float], None]) -> None:
        heapq.heappush(self._heap, (at, priority, self._seq, fn))
        self._seq += 1

    def add_periodic(
        self,
        rate_hz: float,
        callback: Callable[[float, float], None],
        phase_sec: float = 0.0,
        priority: int = 10,
    ) -> None:
        if rate_hz <= 0.0:
            raise ValueError("rate_hz must be positive")
        dt = 1.0 / rate_hz

        def tick(t: float, step_idx: int = 0) -> None:
            callback(t, dt)
            self.bus.process_pending()
            next_idx = step_idx + 1
            next_t = phase_sec + (next_idx / rate_hz)
            self._push(next_t, priority, lambda nt, idx=next_idx: tick(nt, idx))

        self._push(phase_sec, priority, lambda t: tick(t, 0))

    def add_event(
        self,
        at: float,
        topic: str,
        data: Dict[str, Any],
        dt: float = 0.0,
        priority: int = 5,
    ) -> None:
        def trigger(t: float) -> None:
            self.bus.publish(topic, data, dt=dt, timestamp=t)
            self.bus.process_pending()

        self._push(at, priority, trigger)

    def add_scenario(self, pipe: Pipeline, path: str | Path,
                     on_record: Callable[[dict[str, Any]], None] | None = None,
                     priority: int = 10) -> ScenarioTrace:
        steps, observe = parse_scenario(Path(path), pipe)
        trace = ScenarioTrace()
        at = self.now
        for number, step in enumerate(steps):
            at = step["time"] if step["time"] is not None else at
            if at < self.now:
                raise ValueError(f"Scenario step[{number}] is earlier than SimulationRunner.now")

            def trigger(t: float, number: int = number, step: dict[str, Any] = step) -> None:
                record, failures = execute_scenario_step(pipe, number, step, observe)
                trace.records.append(record)
                trace.failures.extend(failures)
                if on_record is not None:
                    on_record(record)
                self.bus.process_pending()

            self._push(at, priority, trigger)
        return trace

    def run(self, duration_sec: float) -> None:
        while self._heap:
            t, prio, _, fn = heapq.heappop(self._heap)
            if t > duration_sec:
                heapq.heappush(self._heap, (t, prio, _, fn))
                break
            self.now = t
            fn(t)
