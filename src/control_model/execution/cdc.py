from __future__ import annotations

from collections import deque
from typing import Any, Dict, Optional, Union


class CdcChannel:
    """Base interface for cross-domain crossing channels. / Базовий інтерфейс каналу переходу між доменами."""

    def write(self, value: float) -> None:
        raise NotImplementedError

    def read(self) -> float:
        raise NotImplementedError

    def commit(self) -> None:
        pass

    def reset(self) -> None:
        pass

    def snapshot(self) -> Dict[str, Any]:
        raise NotImplementedError

    def restore(self, state: Dict[str, Any]) -> None:
        raise NotImplementedError


# Backward-compatible alias for existing callers.
ChannelBase = CdcChannel


class ZohChannel(CdcChannel):
    """Zero-Order Hold: holds the last written sample. / Утримує останнє записане значення."""

    def __init__(self, init: float = 0.0) -> None:
        self.init = float(init)
        self._val = self.init

    def write(self, value: float) -> None:
        self._val = float(value)

    def read(self) -> float:
        return self._val

    def reset(self) -> None:
        self._val = self.init

    def snapshot(self) -> Dict[str, Any]:
        return {"type": "zoh", "value": self._val}

    def restore(self, state: Dict[str, Any]) -> None:
        if state.get("type") != "zoh":
            raise ValueError("ZOH snapshot type mismatch")
        self._val = float(state["value"])


class UnitDelayChannel(CdcChannel):
    """Double-buffered 1-tick delay channel. / Канал із подвійним буфером та затримкою на 1 такт."""

    def __init__(self, init: float = 0.0) -> None:
        self.init = float(init)
        self._curr = self.init
        self._next = self.init

    def write(self, value: float) -> None:
        self._next = float(value)

    def read(self) -> float:
        return self._curr

    def commit(self) -> None:
        self._curr = self._next

    def reset(self) -> None:
        self._curr = self.init
        self._next = self.init

    def snapshot(self) -> Dict[str, Any]:
        return {"type": "unit_delay", "current": self._curr, "next": self._next}

    def restore(self, state: Dict[str, Any]) -> None:
        if state.get("type") != "unit_delay":
            raise ValueError("UnitDelay snapshot type mismatch")
        self._curr = float(state["current"])
        self._next = float(state["next"])


class FifoChannel(CdcChannel):
    """Bounded FIFO queue for streaming values across domains. / Черга з обмеженою ємністю для потоків між доменами."""

    def __init__(self, capacity: int = 8, init: float = 0.0) -> None:
        self.init = float(init)
        self._last = self.init
        self._buf: deque[float] = deque(maxlen=max(1, int(capacity)))

    @property
    def capacity(self) -> int:
        return self._buf.maxlen

    def write(self, value: float) -> None:
        self._buf.append(float(value))

    def read(self) -> float:
        if self._buf:
            self._last = self._buf.popleft()
        return self._last

    def reset(self) -> None:
        self._buf.clear()
        self._last = self.init

    def snapshot(self) -> Dict[str, Any]:
        return {"type": "fifo", "capacity": self._buf.maxlen, "last": self._last, "buffer": list(self._buf)}

    def restore(self, state: Dict[str, Any]) -> None:
        if state.get("type") != "fifo" or state.get("capacity") != self._buf.maxlen:
            raise ValueError("FIFO snapshot type or capacity mismatch")
        values = [float(value) for value in state["buffer"]]
        if len(values) > self._buf.maxlen:
            raise ValueError("FIFO snapshot exceeds capacity")
        self._buf.clear()
        self._buf.extend(values)
        self._last = float(state["last"])


class PulseChannel(CdcChannel):
    """Single-read pulse channel: resets to init after read. / Одноразовий канал: після читання повертається у init."""

    def __init__(self, init: float = 0.0) -> None:
        self.init = float(init)
        self._val = self.init

    def write(self, value: float) -> None:
        self._val = float(value)

    def read(self) -> float:
        out = self._val
        self._val = self.init
        return out

    def reset(self) -> None:
        self._val = self.init

    def snapshot(self) -> Dict[str, Any]:
        return {"type": "pulse", "value": self._val}

    def restore(self, state: Dict[str, Any]) -> None:
        if state.get("type") != "pulse":
            raise ValueError("Pulse snapshot type mismatch")
        self._val = float(state["value"])


def create_cdc(spec: Optional[Union[str, Dict[str, Any]]]) -> CdcChannel:
    if spec is None:
        return ZohChannel(0.0)
    cfg = {"type": spec} if isinstance(spec, str) else dict(spec)
    ctype = str(cfg.get("type", "zoh")).lower()
    init = float(cfg.get("init", 0.0))

    if ctype in ("zoh", "latch"):
        return ZohChannel(init=init)
    if ctype == "unit_delay":
        return UnitDelayChannel(init=init)
    if ctype == "fifo":
        return FifoChannel(capacity=int(cfg.get("capacity", 8)), init=init)
    if ctype == "pulse":
        return PulseChannel(init=init)
    raise ValueError(f"Unsupported CDC type: '{ctype}'")


create_cdc_channel = create_cdc
