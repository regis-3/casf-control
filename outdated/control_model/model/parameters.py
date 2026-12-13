from __future__ import annotations

import math
import struct
from typing import Any, Mapping

from .operator_types import OPERATOR_TYPES


def finite_f32(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(result):
        raise ValueError(f"{label} must be a finite number")
    try:
        packed = struct.pack("f", result)
    except OverflowError as exc:
        raise ValueError(f"{label} does not fit C float") from exc
    rounded = struct.unpack("f", packed)[0]
    if not math.isfinite(rounded) or (result != 0.0 and rounded == 0.0):
        raise ValueError(f"{label} does not fit C float")
    return result


def validate_operator_config(path: str, op_type: str, cfg: Mapping[str, float]) -> None:
    try:
        OPERATOR_TYPES[op_type].validate_config(cfg)
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc
