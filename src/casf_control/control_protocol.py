"""Transport-neutral data structures for the universal control protocol."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .object_tree import ObjectReference


CONTROL_PROTOCOL_VERSION = 1
CONTROL_STATUSES = frozenset({"accepted", "completed", "rejected", "failed"})


def _non_empty_string(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


@dataclass(frozen=True)
class ControlRequest:
    request_id: str
    target: ObjectReference
    command: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    correlation_id: str | None = None
    version: int = CONTROL_PROTOCOL_VERSION

    def __post_init__(self) -> None:
        _non_empty_string(self.request_id, "request_id")
        _non_empty_string(self.command, "command")
        if self.version != CONTROL_PROTOCOL_VERSION:
            raise ValueError(f"unsupported control protocol version: {self.version}")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be an object")
        if self.correlation_id is not None:
            _non_empty_string(self.correlation_id, "correlation_id")

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "version": self.version,
            "plane": "control",
            "request_id": self.request_id,
            "target": self.target.path,
            "command": self.command,
            "payload": dict(self.payload),
        }
        if self.correlation_id is not None:
            result["correlation_id"] = self.correlation_id
        return result


@dataclass(frozen=True)
class ControlResponse:
    request_id: str
    status: str
    payload: Mapping[str, Any] = field(default_factory=dict)
    error: str | None = None
    version: int = CONTROL_PROTOCOL_VERSION

    def __post_init__(self) -> None:
        _non_empty_string(self.request_id, "request_id")
        if self.status not in CONTROL_STATUSES:
            raise ValueError(f"unsupported control status: {self.status}")
        if self.version != CONTROL_PROTOCOL_VERSION:
            raise ValueError(f"unsupported control protocol version: {self.version}")
        if not isinstance(self.payload, Mapping):
            raise ValueError("payload must be an object")
        if self.error is not None:
            _non_empty_string(self.error, "error")
        if self.status in {"rejected", "failed"} and self.error is None:
            raise ValueError(f"{self.status} response requires error")

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "version": self.version,
            "plane": "control",
            "request_id": self.request_id,
            "status": self.status,
            "payload": dict(self.payload),
        }
        if self.error is not None:
            result["error"] = self.error
        return result
