from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Dict, List


@dataclass(frozen=True)
class Event:
    """Timestamped runtime event message. / Подія рантайму з міткою часу."""

    topic: str
    data: Dict[str, Any]
    dt: float = 0.0
    timestamp: float = 0.0


class EventMediator:
    """FIFO event queue and topic dispatcher. / Черга подій та маршрутизатор підписників за топіками."""

    def __init__(self) -> None:
        self._queue: deque[Event] = deque()
        self._subs: Dict[str, List[Callable[[Event], None]]] = {}

    def subscribe(self, topic: str, handler: Callable[[Event], None]) -> None:
        self._subs.setdefault(topic, []).append(handler)

    def publish(self, topic: str, data: Dict[str, Any], dt: float = 0.0, timestamp: float = 0.0) -> None:
        self._queue.append(Event(topic=topic, data=data, dt=dt, timestamp=timestamp))

    def process_pending(self) -> int:
        count = 0
        while self._queue:
            ev = self._queue.popleft()
            for handler in self._subs.get(ev.topic, ()):
                handler(ev)
            count += 1
        return count
