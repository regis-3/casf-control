"""Boolean, comparison, and selection operators."""

from __future__ import annotations

from ..runtime.nodes import Node
from ..numeric import f32
from ._base import _BooleanBinary, _Comparison


class LessThan(_Comparison):
    type_name = "LessThan"
    function = staticmethod(lambda left, right: left < right)


class LessThanOrEqual(_Comparison):
    type_name = "LessThanOrEqual"
    function = staticmethod(lambda left, right: left <= right)


class Equal(_Comparison):
    type_name = "Equal"
    function = staticmethod(lambda left, right: left == right)


class NotEqual(_Comparison):
    type_name = "NotEqual"
    function = staticmethod(lambda left, right: left != right)


class GreaterThan(_Comparison):
    type_name = "GreaterThan"
    function = staticmethod(lambda left, right: left > right)


class GreaterThanOrEqual(_Comparison):
    type_name = "GreaterThanOrEqual"
    function = staticmethod(lambda left, right: left >= right)


class BooleanAnd(_BooleanBinary):
    type_name = "BooleanAnd"


class BooleanOr(_BooleanBinary):
    type_name = "BooleanOr"
    function = staticmethod(lambda left, right: left or right)


class BooleanNot(Node):
    type_name = "BooleanNot"
    input_ports = ("in",)
    input_types = {"in": "bool"}
    output_ports = ("out",)
    output_types = {"out": "bool"}

    def step(self, value: bool, *, dt: float) -> bool:  # type: ignore[override]
        return not value


class Multiplexer(Node):
    """Select in1 when select is false and in2 when select is true."""

    type_name = "Multiplexer"
    input_ports = ("in1", "in2", "select")
    input_types = {"in1": "f32", "in2": "f32", "select": "bool"}
    output_ports = ("out",)

    def step(self, in1: float, in2: float, select: bool, *, dt: float) -> float:  # type: ignore[override]
        return f32(in2 if select else in1)
