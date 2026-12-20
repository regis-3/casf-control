"""Transport-neutral event envelope for functional-schema data."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
import math
from typing import Any

from .object_tree import ObjectReference


EVENT_PROTOCOL_VERSION = 1


def _non_empty_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


@dataclass(frozen=True)
class Event:
    type: str
    source: ObjectReference
    payload: Any
    timestamp: float = 0.0
    sequence: int = 0
    metadata: Mapping[str, Any] = field(default_factory=dict)
    version: int = EVENT_PROTOCOL_VERSION

    def __post_init__(self) -> None:
        _non_empty_string(self.type, "event type")
        if not isinstance(self.source, ObjectReference):
            raise ValueError("source must be an ObjectReference")
        if (isinstance(self.timestamp, bool)
                or not isinstance(self.timestamp, (int, float))
                or not math.isfinite(float(self.timestamp))):
            raise ValueError("timestamp must be numeric")
        if not isinstance(self.sequence, int) or isinstance(self.sequence, bool) or self.sequence < 0:
            raise ValueError("sequence must be a non-negative integer")
        if not isinstance(self.metadata, Mapping):
            raise ValueError("metadata must be an object")
        if self.version != EVENT_PROTOCOL_VERSION:
            raise ValueError(f"unsupported event protocol version: {self.version}")

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Event":
        """Decode one event envelope without choosing a transport."""
        if not isinstance(raw, Mapping):
            raise ValueError("event must be an object")
        if raw.get("plane") != "events":
            raise ValueError("event must use the events plane")
        if "payload" not in raw:
            raise ValueError("event payload is required")
        version = raw.get("version", EVENT_PROTOCOL_VERSION)
        if type(version) is not int or version != EVENT_PROTOCOL_VERSION:
            raise ValueError(f"unsupported event protocol version: {version}")
        source = raw.get("source")
        if isinstance(source, ObjectReference):
            reference = source
        else:
            reference = ObjectReference(_non_empty_string(source, "source"))
        metadata = raw.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise ValueError("metadata must be an object")
        return cls(
            type=_non_empty_string(raw.get("type"), "event type"),
            source=reference,
            payload=raw.get("payload"),
            timestamp=raw.get("timestamp", 0.0),
            sequence=raw.get("sequence", 0),
            metadata=dict(metadata),
            version=version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "source": self.source.path,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "sequence": self.sequence,
            "metadata": dict(self.metadata),
            "version": self.version,
            "plane": "events",
        }
