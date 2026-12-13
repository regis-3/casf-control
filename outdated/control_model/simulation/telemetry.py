from __future__ import annotations

import csv
import json
import socket
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional

from ..execution.pipeline import Pipeline
from .events import EventMediator


@dataclass(frozen=True)
class LogRecord:
    """Structured event/state/metric log entry. / Структурований запис події, стану або метрики."""

    t: float
    kind: str  # "EVENT" | "STATE" | "METRIC"
    name: str
    payload: Dict[str, Any]


class LiveTelemetry:
    """Collects step timing (WCET), event logs, and signal samples without core overhead. / Збирає час виконання (WCET), логи подій та вибірки сигналів."""

    def __init__(
        self,
        pipe: Pipeline,
        bus: Optional[EventMediator] = None,
        watch_signals: Optional[Dict[str, str]] = None,
        udp_addr: Optional[tuple[str, int]] = ("127.0.0.1", 9870),
        history_len: int = 50_000,
    ) -> None:
        self.pipe = pipe
        self.bus = bus
        self._slots: Dict[str, int] = {
            alias: pipe.resolve_slot(path) for alias, path in (watch_signals or {}).items()
        }
        self.logs: Deque[LogRecord] = deque(maxlen=history_len)
        self.samples: Deque[Dict[str, float]] = deque(maxlen=history_len)
        self._exec_ns: Dict[str, List[int]] = {}

        self._sock: Optional[socket.socket] = None
        self._udp_addr = udp_addr
        if udp_addr is not None:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None

    def __enter__(self) -> LiveTelemetry:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def log_event(self, t: float, kind: str, name: str, **payload: Any) -> None:
        rec = LogRecord(t=t, kind=kind, name=name, payload=payload)
        self.logs.append(rec)
        if self._sock and self._udp_addr:
            packet = {"timestamp": t, "event": f"{kind}:{name}", **payload}
            self._sock.sendto(json.dumps(packet).encode("utf-8"), self._udp_addr)

    def wrap_step(self, index: str) -> Callable[..., Dict[str, float]]:
        stats = self._exec_ns.setdefault(index, [])

        def timed_step(dt: Optional[float] = None, inputs: Optional[Dict[str, float]] = None) -> Dict[str, float]:
            t0 = time.perf_counter_ns()
            res = self.pipe.step(dt=dt, index=index, inputs=inputs)
            stats.append(time.perf_counter_ns() - t0)
            return res

        return timed_step

    def sample_and_stream(self, t: float, extra: Optional[Dict[str, float]] = None) -> Dict[str, float]:
        pool = self.pipe.state.pool
        frame: Dict[str, float] = {"timestamp": t, "enabled": 1.0 if self.pipe.enabled else 0.0}
        for alias, slot_id in self._slots.items():
            frame[alias] = pool[slot_id]
        if extra:
            frame.update(extra)

        self.samples.append(frame)
        if self._sock and self._udp_addr:
            self._sock.sendto(json.dumps(frame).encode("utf-8"), self._udp_addr)
        return frame

    def print_timing_report(self) -> None:
        print("\n--- Execution Timing Profile ---")
        for idx, durations in self._exec_ns.items():
            if not durations:
                continue
            avg_us = (sum(durations) / len(durations)) / 1000.0
            max_us = max(durations) / 1000.0
            print(f"  {idx:<15} | calls: {len(durations):<6} | avg: {avg_us:6.2f} us | max (WCET): {max_us:6.2f} us")

    def export_csv(self, filepath: str | Path) -> None:
        if not self.samples:
            return
        keys = list(self.samples[0].keys())
        with Path(filepath).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=keys)
            writer.writeheader()
            writer.writerows(self.samples)
