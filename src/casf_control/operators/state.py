"""State records owned by built-in operators."""

from dataclasses import dataclass


@dataclass(frozen=True)
class PIDState:
    integral: float
    previous_error: float
    derivative: float
