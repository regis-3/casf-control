"""Configurable observation, metrics, diagnostics, and trace profiles.

The profile describes what may be observed; it does not alter a control graph
or execute transport. Runtime backends can use the validated contract to bind
signal/node selectors to event taps and bounded reducers.
"""

from __future__ import annotations

import json
import math
import re
from collections import deque
from fnmatch import fnmatchcase
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
_MODES = {"summary", "metrics", "trace", "replay"}
_KINDS = {"metric", "diagnostic", "event", "trace"}
_AGGREGATIONS = {"none", "last", "counter", "rate", "min", "max", "mean", "rms", "on_change"}
_DESTINATIONS = {"stream", "ring_buffer"}
_PRIORITIES = {"fault", "command", "normal", "metrics"}
_OVERFLOW = {"drop_low_priority", "stop_trace", "fault"}


def _text(value: object, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a non-empty string")
    return value


def _identifier(value: object, label: str) -> str:
    value = _text(value, label)
    if not _ID.fullmatch(value):
        raise ValueError(f"{label} contains unsupported characters")
    return value


def _positive_int(value: object, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def _nonnegative_int(value: object, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"{label} must be a nonnegative integer")
    return value


def _positive_float(value: object, label: str) -> float:
    if type(value) not in (int, float) or value <= 0:
        raise ValueError(f"{label} must be positive")
    return float(value)


@dataclass(frozen=True)
class ObservationSubscription:
    id: str
    selectors: tuple[str, ...]
    kind: str
    aggregation: str
    rate_hz: float | None
    decimation: int
    window: int
    threshold: float | None
    trigger: Mapping[str, Any] | None
    burst_events: int | None
    destination: str
    priority: str
    overflow: str

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], index: int) -> "ObservationSubscription":
        if not isinstance(raw, Mapping):
            raise ValueError(f"rules[{index}] must be an object")
        rule_id = _identifier(raw.get("id"), f"rules[{index}].id")
        selectors_raw = raw.get("selectors", raw.get("select"))
        if isinstance(selectors_raw, str):
            selectors = (selectors_raw,)
        elif isinstance(selectors_raw, list) and selectors_raw and all(isinstance(item, str) and item for item in selectors_raw):
            selectors = tuple(selectors_raw)
        else:
            raise ValueError(f"rules[{index}].selectors must be a non-empty string list")
        kind = _text(raw.get("kind", "metric"), f"rules[{index}].kind")
        if kind not in _KINDS:
            raise ValueError(f"rules[{index}].kind is unsupported")
        aggregation = _text(raw.get("aggregation", "last"), f"rules[{index}].aggregation")
        if aggregation not in _AGGREGATIONS:
            raise ValueError(f"rules[{index}].aggregation is unsupported")
        rate_hz = None if raw.get("rate_hz") is None else _positive_float(raw["rate_hz"], f"rules[{index}].rate_hz")
        decimation = _positive_int(raw.get("decimation", 1), f"rules[{index}].decimation")
        window = _positive_int(raw.get("window", 1), f"rules[{index}].window")
        threshold_raw = raw.get("threshold")
        threshold = None if threshold_raw is None else _positive_float(threshold_raw, f"rules[{index}].threshold")
        trigger = raw.get("trigger")
        if trigger is not None and not isinstance(trigger, Mapping):
            raise ValueError(f"rules[{index}].trigger must be an object")
        burst = raw.get("burst_events")
        burst_events = None if burst is None else _positive_int(burst, f"rules[{index}].burst_events")
        destination = _text(raw.get("destination", "stream"), f"rules[{index}].destination")
        if destination not in _DESTINATIONS:
            raise ValueError(f"rules[{index}].destination is unsupported")
        priority = _text(raw.get("priority", "normal"), f"rules[{index}].priority")
        if priority not in _PRIORITIES:
            raise ValueError(f"rules[{index}].priority is unsupported")
        overflow = _text(raw.get("overflow", "drop_low_priority"), f"rules[{index}].overflow")
        if overflow not in _OVERFLOW:
            raise ValueError(f"rules[{index}].overflow is unsupported")
        if aggregation == "on_change" and threshold is None:
            raise ValueError(f"rules[{index}].threshold is required for on_change")
        return cls(rule_id, selectors, kind, aggregation, rate_hz, decimation, window, threshold,
                   dict(trigger) if trigger is not None else None, burst_events,
                   destination, priority, overflow)


@dataclass(frozen=True)
class ObservationConfig:
    version: int
    id: str
    artifact: str | None
    mode: str
    max_buffer_bytes: int
    max_events: int
    max_event_rate: float
    rules: tuple[ObservationSubscription, ...]

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "ObservationProfile":
        if not isinstance(raw, Mapping):
            raise ValueError("observation profile must be an object")
        version = raw.get("version", 1)
        if type(version) is not int or version != 1:
            raise ValueError("unsupported observation profile version")
        profile_id = _identifier(raw.get("id"), "id")
        artifact_raw = raw.get("artifact")
        artifact = None if artifact_raw is None else _text(artifact_raw, "artifact")
        mode = _text(raw.get("mode", "summary"), "mode")
        if mode not in _MODES:
            raise ValueError("mode is unsupported")
        limits = raw.get("limits", {})
        if not isinstance(limits, Mapping):
            raise ValueError("limits must be an object")
        max_buffer = _nonnegative_int(limits.get("max_buffer_bytes", 0), "limits.max_buffer_bytes")
        max_events = _nonnegative_int(limits.get("max_events", 0), "limits.max_events")
        max_rate = limits.get("max_event_rate", 0)
        if type(max_rate) not in (int, float) or max_rate < 0:
            raise ValueError("limits.max_event_rate must be nonnegative")
        rules_raw = raw.get("rules", [])
        if not isinstance(rules_raw, list):
            raise ValueError("rules must be a list")
        rules = tuple(ObservationSubscription.from_mapping(item, index) for index, item in enumerate(rules_raw))
        ids = [rule.id for rule in rules]
        if len(ids) != len(set(ids)):
            raise ValueError("observation rule ids must be unique")
        return cls(version, profile_id, artifact, mode, max_buffer, max_events,
                   float(max_rate), rules)


def load_observation_config(source: str | Path | Mapping[str, Any]) -> ObservationConfig:
    """Load and validate a profile without resolving selectors or transport."""
    if isinstance(source, Mapping):
        raw = source
    else:
        raw = json.loads(Path(source).read_text(encoding="utf-8"))
    return ObservationConfig.from_mapping(raw)


# Compatibility aliases for callers that use a named debug preset as a profile.
ObservationRule = ObservationSubscription
ObservationProfile = ObservationConfig
load_observation_profile = load_observation_config


class ObservationReducer:
    """Small stateful reducer independent from control execution."""

    def __init__(self, aggregation: str, *, window: int = 1, threshold: float | None = None) -> None:
        if aggregation not in _AGGREGATIONS:
            raise ValueError(f"unsupported aggregation {aggregation!r}")
        self.aggregation = aggregation
        self.window = _positive_int(window, "window")
        self.threshold = threshold
        if threshold is not None and threshold <= 0:
            raise ValueError("threshold must be positive")
        self.reset()

    def reset(self) -> None:
        self._count = 0
        self._total = 0.0
        self._minimum: float | None = None
        self._maximum: float | None = None
        self._sum_squares = 0.0
        self._last: object = None
        self._has_last = False
        self._previous_value: float | None = None
        self._previous_time: float | None = None

    def update(self, value: object, *, timestamp: float | None = None) -> object | None:
        if self.aggregation in {"none", "last"}:
            return value
        if self.aggregation == "on_change":
            if not self._has_last:
                changed = True
            elif isinstance(value, (int, float)) and isinstance(self._last, (int, float)):
                changed = abs(float(value) - float(self._last)) >= float(self.threshold)
            else:
                changed = value != self._last
            if changed:
                self._last, self._has_last = value, True
                return value
            return None
        if self.aggregation == "counter":
            self._total += self._number(value)
            return self._total
        if self.aggregation == "rate":
            current = self._number(value)
            if timestamp is None or self._previous_time is None:
                self._previous_value, self._previous_time = current, timestamp
                return None
            elapsed = float(timestamp) - self._previous_time
            previous = self._previous_value
            self._previous_value, self._previous_time = current, float(timestamp)
            if elapsed <= 0.0 or previous is None:
                return None
            return (current - previous) / elapsed

        number = self._number(value)
        self._count += 1
        self._total += number
        self._minimum = number if self._minimum is None else min(self._minimum, number)
        self._maximum = number if self._maximum is None else max(self._maximum, number)
        self._sum_squares += number * number
        if self._count < self.window:
            return None
        count = float(self._count)
        result: float
        if self.aggregation == "min":
            result = float(self._minimum)
        elif self.aggregation == "max":
            result = float(self._maximum)
        elif self.aggregation == "mean":
            result = self._total / count
        elif self.aggregation == "rms":
            result = math.sqrt(self._sum_squares / count)
        else:
            raise AssertionError("unreachable aggregation")
        self._count = 0
        self._total = 0.0
        self._minimum = self._maximum = None
        self._sum_squares = 0.0
        return result

    @staticmethod
    def _number(value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError("observation reducer expects a finite numeric value")
        return float(value)


def create_observation_reducer(subscription: ObservationSubscription) -> ObservationReducer:
    return ObservationReducer(subscription.aggregation, window=subscription.window,
                              threshold=subscription.threshold)


class ObservationOverflowError(RuntimeError):
    """A configured observation buffer cannot accept another record."""


class ObservationBuffer:
    """Bounded, transport-neutral buffer for reduced observation records."""

    def __init__(self, *, max_events: int = 0, max_buffer_bytes: int = 0) -> None:
        self.max_events = _nonnegative_int(max_events, "max_events")
        self.max_buffer_bytes = _nonnegative_int(max_buffer_bytes, "max_buffer_bytes")
        self._records: deque[tuple[dict[str, Any], int, str]] = deque()
        self.bytes_used = 0
        self.dropped = 0
        self.stopped = False

    @staticmethod
    def record_size(record: Mapping[str, Any]) -> int:
        """Return the deterministic encoded-size budget for one record."""
        return len(json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8"))

    @property
    def records(self) -> list[dict[str, Any]]:
        return [record for record, _, _ in self._records]

    def _fits(self, size: int) -> bool:
        return ((not self.max_events or len(self._records) < self.max_events) and
                (not self.max_buffer_bytes or self.bytes_used + size <= self.max_buffer_bytes))

    def append(self, record: Mapping[str, Any], *, priority: str = "normal",
               overflow: str = "drop_low_priority") -> bool:
        if self.stopped:
            self.dropped += 1
            return False
        item = dict(record)
        size = self.record_size(item)
        if self._fits(size):
            self._records.append((item, size, priority))
            self.bytes_used += size
            return True
        if overflow == "stop_trace":
            self.stopped = True
            self.dropped += 1
            return False
        if overflow == "fault":
            raise ObservationOverflowError("observation buffer budget exceeded")
        # Prefer retaining fault/command records when a low-priority item can
        # be evicted.  If no such item exists, drop the incoming record.
        if priority in {"fault", "command"}:
            removable = next(((index, item) for index, item in enumerate(self._records)
                              if item[2] in {"metrics", "normal"}), None)
            if removable is not None:
                index, (_, old_size, _) = removable
                del self._records[index]
                self.bytes_used -= old_size
                if self._fits(size):
                    self._records.append((item, size, priority))
                    self.bytes_used += size
                    self.dropped += 1
                    return True
        self.dropped += 1
        return False

    def drain(self) -> list[dict[str, Any]]:
        records = self.records
        self._records.clear()
        self.bytes_used = 0
        return records


class ObservationCollector:
    """Bind observation subscriptions to execution ``node_step`` events.

    The collector is deliberately transport-neutral.  An execution session can
    subscribe this callable to its existing event stream; selected node outputs
    are reduced before they are handed to a later stream or ring-buffer
    backend.  It is bounded by the configured event count and never changes
    control execution.
    """

    def __init__(self, config: ObservationConfig) -> None:
        self.config = config
        self._reducers = {
            (subscription.id, selector): create_observation_reducer(subscription)
            for subscription in config.rules
            for selector in subscription.selectors
        }
        self._seen = {subscription.id: 0 for subscription in config.rules}
        self.buffer = ObservationBuffer(max_events=config.max_events,
                                        max_buffer_bytes=config.max_buffer_bytes)

    @property
    def records(self) -> list[dict[str, Any]]:
        return self.buffer.records

    @property
    def dropped(self) -> int:
        return self.buffer.dropped

    def __call__(self, event: Mapping[str, Any]) -> None:
        self.handle(event)

    def handle(self, event: Mapping[str, Any]) -> None:
        """Consume one execution event and retain only reduced observations."""
        if event.get("kind") != "node_step":
            return
        signals = event.get("output_signals", ())
        values = event.get("outputs", ())
        if not isinstance(signals, (tuple, list)) or not isinstance(values, (tuple, list)):
            return
        observations = list(zip(signals, values))
        state = event.get("state_after", {})
        if isinstance(state, Mapping):
            node_path = str(event.get("node", ""))
            observations.extend((f"{node_path}.state.{name}", value)
                                for name, value in state.items())
        timestamp = event.get("timestamp", event.get("tick"))
        for subscription in self.config.rules:
            self._seen[subscription.id] += 1
            if (self._seen[subscription.id] - 1) % subscription.decimation:
                continue
            for signal, value in observations:
                for selector in subscription.selectors:
                    if not fnmatchcase(str(signal), selector):
                        continue
                    reduced = self._reducers[(subscription.id, selector)].update(
                        value, timestamp=timestamp if isinstance(timestamp, (int, float)) else None)
                    if reduced is None:
                        continue
                    self.buffer.append({
                        "kind": subscription.kind,
                        "rule": subscription.id,
                        "signal": signal,
                        "value": reduced,
                        "tick": event.get("tick"),
                        "sequence": event.get("sequence", event.get("tick")),
                        "timestamp": event.get("timestamp"),
                        "dt": event.get("dt"),
                        "attempt_id": event.get("attempt_id"),
                    }, priority=subscription.priority, overflow=subscription.overflow)

    def drain(self) -> list[dict[str, Any]]:
        """Return and clear reduced records without affecting reducer state."""
        return self.buffer.drain()
