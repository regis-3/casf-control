from __future__ import annotations

from collections import deque
from typing import Any, Dict, Union, Optional


class ChannelBase:
    def write(self, val: float) -> None: ...
    def read(self) -> float: ...
    def commit(self) -> None: pass
    def reset(self) -> None: ...


class ZohChannel(ChannelBase):
    """Zero-Order Hold: утримує останнє записане значення."""
    def __init__(self, init: float = 0.0) -> None:
        self.init = init
        self.val = init

    def write(self, val: float) -> None:
        self.val = val

    def read(self) -> float:
        return self.val

    def reset(self) -> None:
        self.val = self.init


class UnitDelayChannel(ChannelBase):
    """Double-Buffer (1-tick delay): розриває алгебраїчні петлі між доменами."""
    def __init__(self, init: float = 0.0) -> None:
        self.init = init
        self.curr_val = init
        self.next_val = init

    def write(self, val: float) -> None:
        self.next_val = val

    def read(self) -> float:
        return self.curr_val

    def commit(self) -> None:
        self.curr_val = self.next_val

    def reset(self) -> None:
        self.curr_val = self.init
        self.next_val = self.init


class FifoChannel(ChannelBase):
    """Кільцева черга подій (Ring Buffer) для асинхронних потоків."""
    def __init__(self, capacity: int = 8, init: float = 0.0) -> None:
        self.init = init
        self.last = init
        self.buf: deque[float] = deque(maxlen=capacity)

    def write(self, val: float) -> None:
        self.buf.append(val)

    def read(self) -> float:
        if self.buf:
            self.last = self.buf.popleft()
        return self.last

    def reset(self) -> None:
        self.buf.clear()
        self.last = self.init


class PulseChannel(ChannelBase):
    """Одноразовий тригер: скидається у init одразу після читання."""
    def __init__(self, init: float = 0.0) -> None:
        self.init = init
        self.val = init

    def write(self, val: float) -> None:
        self.val = val

    def read(self) -> float:
        v = self.val
        self.val = self.init
        return v

    def reset(self) -> None:
        self.val = self.init


def create_cdc_channel(spec: Optional[Union[str, Dict[str, Any]]]) -> ChannelBase:
    if spec is None:
        return ZohChannel(0.0)
    cfg = {"type": spec} if isinstance(spec, str) else spec
    ctype = str(cfg.get("type", "zoh"))
    init = float(cfg.get("init", 0.0))

    if ctype in ("zoh", "latch"):
        return ZohChannel(init=init)
    if ctype == "unit_delay":
        return UnitDelayChannel(init=init)
    if ctype == "fifo":
        return FifoChannel(capacity=int(cfg.get("capacity", 8)), init=init)
    if ctype == "pulse":
        return PulseChannel(init=init)
    raise ValueError(f"Unsupported CDC interface type: '{ctype}'")