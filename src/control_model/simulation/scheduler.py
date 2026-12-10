from __future__ import annotations

import heapq
from typing import Any, Callable, Dict, List, Tuple

from .events import EventMediator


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
        dt = 1.0 / rate_hz

        def tick(t: float) -> None:
            callback(t, dt)
            self.bus.process_pending()
            self._push(t + dt, priority, tick)

        self._push(phase_sec, priority, tick)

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

    def run(self, duration_sec: float) -> None:
        while self._heap:
            t, prio, _, fn = heapq.heappop(self._heap)
            if t > duration_sec:
                break
            self.now = t
            fn(t)
