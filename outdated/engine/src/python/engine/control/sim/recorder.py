from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

from models.pipeline import Pipeline


@dataclass
class FrameSnapshot:
    timestamp: float
    index: str
    pool: List[float]
    metrics: Dict[str, float]


class FlightRecorder:
    """Збирає телеметрію та повні знімки pool[] для детермінованої перемотки часу (Rewind)."""

    def __init__(self, pipe: Pipeline, probe_paths: List[str]) -> None:
        self.pipe = pipe
        self.probe_paths = probe_paths
        self.history: List[FrameSnapshot] = []

    def record(self, timestamp: float, index: str) -> None:
        self.history.append(
            FrameSnapshot(
                timestamp=timestamp,
                index=index,
                pool=self.pipe.snapshot(),
                metrics={p: self.pipe.probe(p) for p in self.probe_paths},
            )
        )

    def rewind_to(self, target_time: float) -> FrameSnapshot:
        """Відновлює стан Pipeline до найближчого кадру <= target_time та обрізає історію після нього."""
        if not self.history:
            raise RuntimeError("History is empty.")
        snap = next((s for s in reversed(self.history) if s.timestamp <= target_time), self.history[0])
        self.pipe.restore(snap.pool)
        idx = self.history.index(snap)
        del self.history[idx + 1 :]
        return snap