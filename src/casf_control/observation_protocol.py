"""Transport-neutral data structure for functional-schema observations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .object_tree import ObjectReference


OBSERVATION_PROTOCOL_VERSION = 1
OBSERVATION_KINDS = frozenset({"signal", "metric", "log", "diagnostic", "trace", "state"})


@dataclass(frozen=True)
class ObservationEvent:
    event_id: str
    source: ObjectReference
    kind: str
    value: Any = None
    timestamp: float = 0.0
    sequence: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)
    event_name: str | None = None
    version: int = OBSERVATION_PROTOCOL_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.event_id, str) or not self.event_id:
            raise ValueError("event_id must be a non-empty string")
        if not isinstance(self.kind, str) or not self.kind:
            raise ValueError("observation kind must be a non-empty string")
        if not isinstance(self.timestamp, (int, float)):
            raise ValueError("timestamp must be numeric")
        if not isinstance(self.sequence, int) or isinstance(self.sequence, bool) or self.sequence < 0:
            raise ValueError("sequence must be a non-negative integer")
        if not isinstance(self.metadata, Mapping):
            raise ValueError("metadata must be an object")
        if self.event_name is not None and (not isinstance(self.event_name, str) or not self.event_name):
            raise ValueError("event_name must be a non-empty string when provided")
        if self.version != OBSERVATION_PROTOCOL_VERSION:
            raise ValueError(f"unsupported observation protocol version: {self.version}")

    def to_dict(self) -> dict[str, Any]:
        result = {
            "version": self.version,
            "plane": "observation",
            "event_id": self.event_id,
            "source": self.source.path,
            "kind": self.kind,
            "value": self.value,
            "timestamp": self.timestamp,
            "sequence": self.sequence,
            "metadata": dict(self.metadata),
        }
        if self.event_name is not None:
            result["event_name"] = self.event_name
        return result
