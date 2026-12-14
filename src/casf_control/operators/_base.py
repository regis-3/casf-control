"""Shared implementation helpers for stateless and control operators."""

from __future__ import annotations

from math import isfinite

from ..runtime.nodes import Node
from ..numeric import as_f32, f32, finite_f32


class _UnaryMath(Node):
    input_ports = ("in",)
    output_ports = ("out",)
    function = staticmethod(lambda value: value)

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        try:
            result = self.function(f32(value))
        except (OverflowError, ValueError) as exc:
            raise ValueError(f"{self.type_name} is undefined for this input") from exc
        return as_f32(result, f"{self.type_name} output")


class _BinaryMath(Node):
    input_ports = ("in1", "in2")
    output_ports = ("out",)
    function = staticmethod(lambda left, right: left + right)

    def step(self, left: float, right: float, *, dt: float) -> float:  # type: ignore[override]
        try:
            result = self.function(f32(left), f32(right))
        except (OverflowError, ValueError, ZeroDivisionError) as exc:
            raise ValueError(f"{self.type_name} is undefined for these inputs") from exc
        return as_f32(result, f"{self.type_name} output")


class _Comparison(Node):
    input_ports = ("in1", "in2")
    input_types = {"in1": "f32", "in2": "f32"}
    output_ports = ("out",)
    output_types = {"out": "bool"}
    function = staticmethod(lambda left, right: left == right)

    def step(self, left: float, right: float, *, dt: float) -> bool:  # type: ignore[override]
        return bool(self.function(f32(left), f32(right)))


class _BooleanBinary(Node):
    input_ports = ("in1", "in2")
    input_types = {"in1": "bool", "in2": "bool"}
    output_ports = ("out",)
    output_types = {"out": "bool"}
    function = staticmethod(lambda left, right: left and right)

    def step(self, left: bool, right: bool, *, dt: float) -> bool:  # type: ignore[override]
        return bool(self.function(left, right))


def _symmetric_limit(value: float, limit: float) -> float:
    if not isfinite(value) or not isfinite(limit) or limit < 0:
        raise ValueError("Clamping requires a finite value and a finite nonnegative limit")
    return max(-limit, min(limit, value))


def _limit(value: float, label: str) -> float:
    number = finite_f32(value, label)
    if number < 0:
        raise ValueError(f"{label} must be nonnegative")
    return number
