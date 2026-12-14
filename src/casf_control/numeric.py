"""Keep Python and C numeric boundaries consistent.

Configuration validation preserves the original Python value. Runtime f32
conversion rounds samples and arithmetic results to IEEE 754 binary32.
"""

from __future__ import annotations

from math import copysign, inf, isfinite
from struct import Struct


_F32 = Struct("f")
F32_MAX = float.fromhex("0x1.fffffep127")


def _finite_float(value: object, label: str, dtype: str) -> float:
    message = f"{label} must be a finite {dtype}"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    try:
        number = float(value)
    except (OverflowError, ValueError) as exc:
        raise ValueError(message) from exc
    if not isfinite(number):
        raise ValueError(message)
    return number


def finite_f64(value: object, label: str) -> float:
    return _finite_float(value, label, "f64")


def f32(value: float) -> float:
    """Round one arithmetic result the way a C float is stored."""
    try:
        return _F32.unpack(_F32.pack(value))[0]
    except OverflowError:
        return copysign(inf, value)


def as_f32(value: object, label: str) -> float:
    rounded = f32(_finite_float(value, label, "f32"))
    if not isfinite(rounded):
        raise ValueError(f"{label} must be a finite f32")
    return rounded


def finite_f32(value: object, label: str) -> float:
    """Validate a configured f32 while keeping the original JSON value."""
    number = _finite_float(value, label, "f32")
    rounded = f32(number)
    if not isfinite(rounded) or (number != 0.0 and rounded == 0.0):
        raise ValueError(f"{label} must be a finite f32")
    return number
