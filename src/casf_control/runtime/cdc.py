"""Typed channels that carry samples between execution domains.

The executor advances producer-side delays and reads incoming channels at
the start of a tick. A successful producer tick writes its outgoing samples.
Each channel owns its buffer and can save and restore it for rollback.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any, Generic, TypeVar

from ..models.ports import PortType, SignalValue, initial_value, validate_value
from ..models.schema import CdcSpec

T = TypeVar("T")


class Channel(ABC, Generic[T]):
    """Typed sample boundary with explicit snapshot/restore semantics.

    ``write`` and ``read`` mean different temporal policies in each concrete
    channel. ``commit`` is a producer-tick phase hook used by unit delay.
    """
    kind: str

    def __init__(self, validate: Callable[[T], T] | None = None) -> None:
        self._validate = validate

    def _sample(self, sample: T) -> T:
        return deepcopy(sample) if self._validate is None else self._validate(sample)

    def _check_snapshot_type(self, state: Mapping[str, Any]) -> None:
        if state.get("type") != self.kind:
            raise ValueError("CDC snapshot type mismatch")

    def commit(self) -> None:
        """Advance producer-tick state before the executor runs channel reads."""

    @abstractmethod
    def write(self, value: T) -> None: ...

    @abstractmethod
    def read(self) -> T: ...

    @abstractmethod
    def snapshot(self) -> dict[str, Any]: ...

    @abstractmethod
    def restore(self, state: Mapping[str, Any]) -> None: ...


class ZohChannel(Channel[T]):
    """Hold the most recent sample."""

    kind = "zoh"

    def __init__(self, init: T, *, validate: Callable[[T], T] | None = None) -> None:
        super().__init__(validate)
        self._value = self._sample(init)

    def write(self, value: T) -> None:
        self._value = self._sample(value)

    def read(self) -> T:
        return deepcopy(self._value)

    def snapshot(self) -> dict[str, Any]:
        return {"type": self.kind, "value": deepcopy(self._value)}

    def restore(self, state: Mapping[str, Any]) -> None:
        self._check_snapshot_type(state)
        self._value = self._sample(state["value"])


class PulseChannel(ZohChannel[T]):
    """Return to the initial value after one read."""

    kind = "pulse"

    def __init__(self, init: T, *, validate: Callable[[T], T] | None = None) -> None:
        super().__init__(init, validate=validate)
        self._initial = deepcopy(self._value)

    def read(self) -> T:
        sample = super().read()
        self._value = self._initial
        return sample


class UnitDelayChannel(Channel[T]):
    """Expose the last write at the beginning of the next producer tick."""

    kind = "unit_delay"

    def __init__(self, init: T, *, validate: Callable[[T], T] | None = None) -> None:
        super().__init__(validate)
        self._current = self._next = self._sample(init)

    def write(self, value: T) -> None:
        self._next = self._sample(value)

    def read(self) -> T:
        return deepcopy(self._current)

    def commit(self) -> None:
        self._current = self._next

    def snapshot(self) -> dict[str, Any]:
        return {"type": self.kind, "current": deepcopy(self._current), "next": deepcopy(self._next)}

    def restore(self, state: Mapping[str, Any]) -> None:
        self._check_snapshot_type(state)
        current_sample = self._sample(state["current"])
        next_sample = self._sample(state["next"])
        self._current, self._next = current_sample, next_sample


class FifoChannel(Channel[T]):
    """Evict the oldest sample on overflow and hold the last read on underflow."""

    kind = "fifo"

    def __init__(self, init: T, capacity: int = 8, *,
                 validate: Callable[[T], T] | None = None) -> None:
        super().__init__(validate)
        if type(capacity) is not int or capacity < 1:
            raise ValueError("FIFO capacity must be a positive integer")
        self._queue: deque[T] = deque(maxlen=capacity)
        self._last = self._sample(init)

    def write(self, value: T) -> None:
        self._queue.append(self._sample(value))

    def read(self) -> T:
        if self._queue:
            self._last = self._queue.popleft()
        return deepcopy(self._last)

    def snapshot(self) -> dict[str, Any]:
        return {"type": self.kind, "capacity": self._queue.maxlen,
                "last": deepcopy(self._last), "buffer": deepcopy(list(self._queue))}

    def restore(self, state: Mapping[str, Any]) -> None:
        self._check_snapshot_type(state)
        capacity = self._queue.maxlen
        assert capacity is not None
        if state.get("capacity") != capacity:
            raise ValueError("FIFO snapshot capacity mismatch")
        buffer = state["buffer"]
        if not isinstance(buffer, (list, tuple)) or len(buffer) > capacity:
            raise ValueError("Invalid FIFO snapshot buffer")
        queue = deque((self._sample(sample) for sample in buffer), maxlen=capacity)
        last_sample = self._sample(state["last"])
        self._queue, self._last = queue, last_sample


def create_channel(spec: CdcSpec, dtype: PortType, label: str) -> Channel[SignalValue]:
    def validate(sample: SignalValue) -> SignalValue:
        return validate_value(sample, dtype, label)

    init = initial_value(dtype) if spec.init is None else spec.init
    if spec.type == "fifo":
        return FifoChannel(init, spec.capacity or 8, validate=validate)
    if spec.type == "unit_delay":
        return UnitDelayChannel(init, validate=validate)
    if spec.type == "pulse":
        return PulseChannel(init, validate=validate)
    return ZohChannel(init, validate=validate)
