"""Configurable observation, metrics, diagnostics, and trace policies.

The configuration describes what may be observed; it does not alter a control graph
or execute transport. Runtime backends can use the validated contract to bind
signal/node selectors to event taps and bounded sinks.
"""

from __future__ import annotations

import json
import math
import re
from collections import deque
from fnmatch import fnmatchcase
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .event_protocol import Event
from .object_tree import ObjectReference


_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
_MODES = {"summary", "metrics", "trace", "replay"}
_KINDS = {"signal", "metric", "diagnostic", "event", "trace"}
_DESTINATIONS = {"stream", "ring_buffer"}
_PRIORITIES = {"fault", "command", "normal", "metrics"}
_OVERFLOW = {"drop_low_priority", "stop_trace", "fault"}
_OID_SELECTOR = re.compile(r"^oid:(?:[0-9]+|[*?])(?:\.(?:[0-9]+|[*?]))*$")
_TRIGGER_KINDS = {"event", "threshold"}
_TRIGGER_DIRECTIONS = {"above", "below"}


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


def _validate_selector(value: object, label: str) -> str:
    selector = _text(value, label)
    if selector.startswith("oid:") and not _OID_SELECTOR.fullmatch(selector):
        raise ValueError(f"{label} has an invalid logical OID selector")
    if selector.startswith("event:") and not selector[6:]:
        raise ValueError(f"{label} has an empty functional event selector")
    return selector


def _validate_trigger(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{label} must be an object")
    kind = _text(value.get("kind"), f"{label}.kind")
    if kind not in _TRIGGER_KINDS:
        raise ValueError(f"{label}.kind is unsupported")
    if kind == "event":
        _identifier(value.get("name"), f"{label}.name")
    else:
        raw_threshold = value.get("value")
        if type(raw_threshold) not in (int, float) or not math.isfinite(float(raw_threshold)):
            raise ValueError(f"{label}.value must be a finite number")
        direction = value.get("direction", "above")
        if direction not in _TRIGGER_DIRECTIONS:
            raise ValueError(f"{label}.direction is unsupported")
    return dict(value)


@dataclass(frozen=True)
class ObservationSubscription:
    id: str
    selectors: tuple[str, ...]
    kind: str
    rate_hz: float | None
    decimation: int
    trigger: Mapping[str, Any] | None
    max_records_per_subscription: int | None
    destination: str
    priority: str
    overflow: str

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any], index: int) -> "ObservationSubscription":
        if not isinstance(raw, Mapping):
            raise ValueError(f"subscriptions[{index}] must be an object")
        subscription_id = _identifier(raw.get("id"), f"subscriptions[{index}].id")
        if "select" in raw:
            raise ValueError("select is not supported; use selectors")
        for field in ("aggregation", "window", "threshold", "burst_events"):
            if field in raw:
                raise ValueError(f"subscriptions[{index}].{field} is not supported; observations remain raw")
        selectors_raw = raw.get("selectors")
        if isinstance(selectors_raw, str):
            selectors = (selectors_raw,)
        elif isinstance(selectors_raw, list) and selectors_raw:
            selectors = tuple(_validate_selector(item, f"subscriptions[{index}].selectors") for item in selectors_raw)
        else:
            raise ValueError(f"subscriptions[{index}].selectors must be a non-empty string list")
        selectors = tuple(_validate_selector(item, f"subscriptions[{index}].selectors") for item in selectors)
        kind = _text(raw.get("kind", "signal"), f"subscriptions[{index}].kind")
        if kind not in _KINDS:
            raise ValueError(f"subscriptions[{index}].kind is unsupported")
        rate_hz = None if raw.get("rate_hz") is None else _positive_float(raw["rate_hz"], f"subscriptions[{index}].rate_hz")
        decimation = _positive_int(raw.get("decimation", 1), f"subscriptions[{index}].decimation")
        trigger = raw.get("trigger")
        if trigger is not None:
            trigger = _validate_trigger(trigger, f"subscriptions[{index}].trigger")
        max_records = raw.get("max_records_per_subscription")
        max_records_per_subscription = (None if max_records is None else
                                        _positive_int(max_records, f"subscriptions[{index}].max_records_per_subscription"))
        destination = _text(raw.get("destination", "stream"), f"subscriptions[{index}].destination")
        if destination not in _DESTINATIONS:
            raise ValueError(f"subscriptions[{index}].destination is unsupported")
        priority = _text(raw.get("priority", "normal"), f"subscriptions[{index}].priority")
        if priority not in _PRIORITIES:
            raise ValueError(f"subscriptions[{index}].priority is unsupported")
        overflow = _text(raw.get("overflow", "drop_low_priority"), f"subscriptions[{index}].overflow")
        if overflow not in _OVERFLOW:
            raise ValueError(f"subscriptions[{index}].overflow is unsupported")
        return cls(subscription_id, selectors, kind, rate_hz, decimation,
                   dict(trigger) if trigger is not None else None, max_records_per_subscription,
                   destination, priority, overflow)


@dataclass(frozen=True)
class ObservationConfig:
    version: int
    id: str
    pipeline: str | None
    mode: str
    max_buffer_bytes: int
    max_events: int
    max_event_rate: float
    subscriptions: tuple[ObservationSubscription, ...]

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "ObservationConfig":
        if not isinstance(raw, Mapping):
            raise ValueError("observation configuration must be an object")
        version = raw.get("version", 1)
        if type(version) is not int or version != 1:
            raise ValueError("unsupported observation configuration version")
        config_id = _identifier(raw.get("id"), "id")
        if "rules" in raw:
            raise ValueError("rules is not supported; use subscriptions")
        if "artifact" in raw:
            raise ValueError("artifact is not supported; use pipeline")
        pipeline_raw = raw.get("pipeline")
        pipeline = None if pipeline_raw is None else _text(pipeline_raw, "pipeline")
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
        subscriptions_raw = raw.get("subscriptions", [])
        if not isinstance(subscriptions_raw, list):
            raise ValueError("subscriptions must be a list")
        subscriptions = tuple(ObservationSubscription.from_mapping(item, index)
                             for index, item in enumerate(subscriptions_raw))
        ids = [subscription.id for subscription in subscriptions]
        if len(ids) != len(set(ids)):
            raise ValueError("observation subscription ids must be unique")
        return cls(version, config_id, pipeline, mode, max_buffer, max_events,
                   float(max_rate), subscriptions)

def load_observation_config(source: str | Path | Mapping[str, Any]) -> ObservationConfig:
    """Load and validate observation configuration without resolving selectors or transport."""
    if isinstance(source, Mapping):
        raw = source
    else:
        raw = json.loads(Path(source).read_text(encoding="utf-8"))
    return ObservationConfig.from_mapping(raw)


def _selector_matches(selector: str, signal: str, oid: object) -> bool:
    if signal.startswith("event:") and not selector.startswith("event:"):
        return False
    if not selector.startswith("oid:"):
        return fnmatchcase(signal, selector)
    if not isinstance(oid, (tuple, list)) or not all(type(component) is int and component >= 0 for component in oid):
        return False
    return fnmatchcase("oid:" + ".".join(str(component) for component in oid), selector)


def _trigger_matches(trigger: Mapping[str, Any] | None, event: Mapping[str, Any], value: object) -> bool:
    if trigger is None:
        return True
    kind = trigger["kind"]
    if kind == "event":
        return event.get("event_name") == trigger["name"]
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return False
    threshold = float(trigger["value"])
    return float(value) >= threshold if trigger.get("direction", "above") == "above" else float(value) <= threshold


class ObservationOverflowError(RuntimeError):
    """A configured observation buffer cannot accept another record."""


class ObservationBuffer:
    """Bounded, transport-neutral buffer for selected observation records."""

    def __init__(self, *, max_events: int = 0, max_buffer_bytes: int = 0) -> None:
        self.max_events = _nonnegative_int(max_events, "max_events")
        self.max_buffer_bytes = _nonnegative_int(max_buffer_bytes, "max_buffer_bytes")
        self._records: deque[tuple[dict[str, Any], int, str]] = deque()
        self.bytes_used = 0
        self.accepted = 0
        self.dropped = 0
        self.stopped = False

    @staticmethod
    def record_size(record: Mapping[str, Any]) -> int:
        """Return the deterministic encoded-size budget for one record."""
        return len(json.dumps(record, separators=(",", ":"), sort_keys=True).encode("utf-8"))

    @property
    def records(self) -> list[dict[str, Any]]:
        return [record for record, _, _ in self._records]

    @property
    def pending_count(self) -> int:
        return len(self._records)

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
            self.accepted += 1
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
                    self.accepted += 1
                    self.dropped += 1
                    return True
        self.dropped += 1
        return False

    def drain(self, max_records: int | None = None) -> list[dict[str, Any]]:
        if max_records is not None:
            max_records = _positive_int(max_records, "max_records")
        count = len(self._records) if max_records is None else min(max_records, len(self._records))
        records = []
        for _ in range(count):
            record, size, _ = self._records.popleft()
            records.append(record)
            self.bytes_used -= size
        return records


class ObservationCollector:
    """Bind observation subscriptions to execution ``node_step`` events.

    The collector is deliberately transport-neutral.  An execution session can
    subscribe this callable to its existing event stream; selected node outputs
    are handed to a later stream or ring-buffer
    backend.  It is bounded by the configured event count and never changes
    control execution.
    """

    def __init__(self, config: ObservationConfig, pipeline: Any | None = None, *,
                 declared_events: Iterable[str] | None = None) -> None:
        self.config = config
        if pipeline is not None and declared_events is not None:
            raise ValueError("provide pipeline or declared_events, not both")
        if pipeline is not None and config.pipeline is not None:
            pipeline_id = getattr(pipeline, "id", None)
            if pipeline_id != config.pipeline:
                raise ValueError(
                    f"observation configuration targets pipeline {config.pipeline!r}, "
                    f"got {pipeline_id!r}"
                )
        if pipeline is not None:
            declared_events = getattr(pipeline, "events", ())
        event_triggers = {
            subscription.trigger["name"]
            for subscription in config.subscriptions
            if subscription.trigger is not None and subscription.trigger["kind"] == "event"
        }
        if event_triggers and declared_events is None:
            raise ValueError("declared_events are required for event triggers")
        self.declared_events = None if declared_events is None else frozenset(
            _identifier(event, "declared event") for event in declared_events
        )
        unknown_events = event_triggers - (self.declared_events or frozenset())
        if unknown_events:
            raise ValueError(f"observation references undeclared events: {sorted(unknown_events)}")
        event_selectors = {
            selector[6:]
            for subscription in config.subscriptions
            for selector in subscription.selectors
            if selector.startswith("event:")
        }
        if event_selectors and declared_events is None:
            raise ValueError("declared_events are required for event selectors")
        unmatched_selectors = sorted(
            selector for selector in event_selectors
            if not any(fnmatchcase(event, selector) for event in self.declared_events or ())
        )
        if unmatched_selectors:
            raise ValueError(
                f"observation references no declared events for selectors: {unmatched_selectors}"
            )
        self._seen = {subscription.id: 0 for subscription in config.subscriptions}
        self._last_sample_time: dict[str, float | None] = {subscription.id: None for subscription in config.subscriptions}
        self._last_global_sample_time: float | None = None
        self._protocol_sequence = 0
        self._burst_remaining: dict[str, int | None] = {
            subscription.id: subscription.max_records_per_subscription for subscription in config.subscriptions
        }
        self.buffer = ObservationBuffer(max_events=config.max_events,
                                        max_buffer_bytes=config.max_buffer_bytes)

    @property
    def records(self) -> list[dict[str, Any]]:
        return self.buffer.records

    @property
    def dropped(self) -> int:
        return self.buffer.dropped

    @property
    def accepted_count(self) -> int:
        return self.buffer.accepted

    @property
    def pending_count(self) -> int:
        return self.buffer.pending_count

    def __call__(self, event: Mapping[str, Any]) -> None:
        self.handle(event)

    def handle(self, event: Mapping[str, Any]) -> None:
        """Consume one execution event and retain selected raw observations."""
        event_kind = event.get("kind")
        functional_event = event_kind == "functional_event"
        if functional_event:
            event_name = event.get("event_name")
            if not isinstance(event_name, str) or not event_name:
                return
            observations = [(f"event:{event_name}", event.get("payload"), None)]
        else:
            if event_kind != "node_step":
                return
            signals = event.get("output_signals", ())
            values = event.get("outputs", ())
            if not isinstance(signals, (tuple, list)) or not isinstance(values, (tuple, list)):
                return
            signal_oids = event.get("signal_oids", {})
            if not isinstance(signal_oids, Mapping):
                signal_oids = {}
            observations = [(signal, value, signal_oids.get(signal)) for signal, value in zip(signals, values)]
            state = event.get("state_after", {})
            if isinstance(state, Mapping):
                node_path = str(event.get("node", ""))
                observations.extend((f"{node_path}.state.{name}", value, None)
                                    for name, value in state.items())
        global_sample_eligible = True
        if self.config.max_event_rate:
            if (type(event.get("timestamp")) not in (int, float) or
                    not math.isfinite(float(event["timestamp"]))):
                raise ValueError("event timestamp is required for max_event_rate")
            timestamp = float(event["timestamp"])
            if (self._last_global_sample_time is not None and
                    timestamp < self._last_global_sample_time):
                raise ValueError("event timestamp moved backwards for max_event_rate")
            global_sample_eligible = (self._last_global_sample_time is None or
                                      timestamp - self._last_global_sample_time >= 1.0 / self.config.max_event_rate)
        for subscription in self.config.subscriptions:
            if self._burst_remaining[subscription.id] == 0:
                continue
            self._seen[subscription.id] += 1
            if (self._seen[subscription.id] - 1) % subscription.decimation:
                continue
            if not global_sample_eligible:
                continue
            sample_eligible = True
            if subscription.rate_hz is not None:
                if (type(event.get("timestamp")) not in (int, float) or
                        not math.isfinite(float(event["timestamp"]))):
                    raise ValueError(f"event timestamp is required for rate_hz subscription '{subscription.id}'")
                timestamp = float(event["timestamp"])
                previous = self._last_sample_time[subscription.id]
                if previous is not None and timestamp < previous:
                    raise ValueError(f"event timestamp moved backwards for subscription '{subscription.id}'")
                sample_eligible = previous is None or timestamp - previous >= 1.0 / subscription.rate_hz
            for signal, value, oid in observations:
                for selector in subscription.selectors:
                    if self._burst_remaining[subscription.id] == 0:
                        break
                    if not _selector_matches(selector, str(signal), oid):
                        continue
                    if not _trigger_matches(subscription.trigger, event, value):
                        continue
                    if not sample_eligible:
                        continue
                    if subscription.rate_hz is not None:
                        self._last_sample_time[subscription.id] = float(event["timestamp"])
                        sample_eligible = False
                    accepted = self.buffer.append({
                        "kind": subscription.kind,
                        "subscription": subscription.id,
                        "signal": signal,
                        "value": value,
                        "tick": event.get("tick"),
                        "sequence": event.get("sequence", event.get("tick")),
                        "timestamp": event.get("timestamp"),
                        "dt": event.get("dt"),
                        "attempt_id": event.get("attempt_id"),
                        **({"event_name": event["event_name"]} if functional_event else {}),
                    }, priority=subscription.priority, overflow=subscription.overflow)
                    if accepted and self._burst_remaining[subscription.id] is not None:
                        self._burst_remaining[subscription.id] -= 1
                    if accepted and self.config.max_event_rate:
                        self._last_global_sample_time = float(event["timestamp"])
                        global_sample_eligible = False

    def drain(self, max_records: int | None = None) -> list[dict[str, Any]]:
        """Return at most a bounded batch for an external sink."""
        return self.buffer.drain(max_records)

    def drain_events(self, max_records: int | None = None,
                     *, source_prefix: str = "pipeline") -> list[Event]:
        """Drain records as transport-neutral events."""
        prefix = ObjectReference(source_prefix).path
        protocol_events = []
        for record in self.drain(max_records):
            self._protocol_sequence += 1
            signal = str(record["signal"])
            source_path = prefix if record["kind"] == "event" else f"{prefix}.{signal.replace(':', '.')}"
            timestamp = record["timestamp"]
            if type(timestamp) not in (int, float) or not math.isfinite(float(timestamp)):
                timestamp = 0.0
            sequence = record["sequence"]
            if type(sequence) is not int or sequence < 0:
                sequence = 0
            metadata = {key: record[key] for key in ("subscription", "tick", "dt", "attempt_id")
                        if record.get(key) is not None}
            kind = record["kind"]
            event_type = "functional.event" if kind == "event" else f"{kind}.sample"
            payload = record["value"]
            if kind == "event":
                payload = {"name": record.get("event_name"), "value": payload}
            protocol_events.append(Event(
                type=event_type,
                source=ObjectReference(source_path),
                payload=payload,
                timestamp=float(timestamp),
                sequence=sequence,
                metadata=metadata,
            ))
        return protocol_events
