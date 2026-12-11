from __future__ import annotations

import math
import struct
from typing import Any, Mapping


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
    if op_type == "MotorInertia1D" and (cfg["J"] <= 0 or cfg["b"] < 0):
        raise ValueError(f"{path}: MotorInertia1D requires J > 0 and b >= 0")
    if op_type == "KinematicsCos" and not 0 < cfg["min_cos"] <= 1:
        raise ValueError(f"{path}: KinematicsCos requires 0 < min_cos <= 1")
    if op_type in ("PID_Basic", "PID_Advanced") and cfg["i_limit"] < 0:
        raise ValueError(f"{path}: {op_type} requires i_limit >= 0")
    if op_type == "PID_Advanced" and cfg["d_tau"] < 0:
        raise ValueError(f"{path}: PID_Advanced requires d_tau >= 0")
    if op_type == "Clamp" and cfg["limit"] < 0:
        raise ValueError(f"{path}: Clamp requires limit >= 0")
    if op_type == "Divider" and cfg["min_abs_den"] <= 0:
        raise ValueError(f"{path}: Divider requires min_abs_den > 0")
    if op_type in ("LPF", "Derivative") and cfg["tau"] < 0:
        raise ValueError(f"{path}: {op_type} requires tau >= 0")
    if op_type == "RateLimiter" and cfg["max_rate"] < 0:
        raise ValueError(f"{path}: RateLimiter requires max_rate >= 0")
    if op_type == "Deadband" and cfg["width"] < 0:
        raise ValueError(f"{path}: Deadband requires width >= 0")
    if op_type == "SaturateAsym" and cfg["min_val"] > cfg["max_val"]:
        raise ValueError(f"{path}: SaturateAsym requires min_val <= max_val")
