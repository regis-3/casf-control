"""Arithmetic scalar operators."""

from __future__ import annotations

from math import ceil, floor, fmod, pow

from ..runtime.nodes import Node
from ..numeric import f32, finite_f32
from ._base import _BinaryMath, _UnaryMath


class Adder(Node):
    type_name = "Adder"
    input_ports = ("in1", "in2")
    output_ports = ("out",)

    def step(self, left: float, right: float, *, dt: float) -> float:  # type: ignore[override]
        return f32(f32(left) + f32(right))


class Subtractor(Node):
    type_name = "Subtractor"
    input_ports = ("in1", "in2")
    output_ports = ("out",)

    def step(self, left: float, right: float, *, dt: float) -> float:  # type: ignore[override]
        return f32(f32(left) - f32(right))


class Multiply(_BinaryMath):
    type_name = "Multiply"
    function = staticmethod(lambda left, right: left * right)


class Divide(_BinaryMath):
    type_name = "Divide"
    function = staticmethod(lambda left, right: left / right)


class Modulo(_BinaryMath):
    type_name = "Modulo"
    function = staticmethod(fmod)


class Power(_BinaryMath):
    type_name = "Power"
    function = staticmethod(pow)


class Minimum(_BinaryMath):
    type_name = "Minimum"
    function = staticmethod(min)


class Maximum(_BinaryMath):
    type_name = "Maximum"
    function = staticmethod(max)


class Negate(_UnaryMath):
    type_name = "Negate"
    function = staticmethod(lambda value: -value)


class Absolute(_UnaryMath):
    type_name = "Absolute"
    function = staticmethod(abs)


class Floor(_UnaryMath):
    type_name = "Floor"
    function = staticmethod(floor)


class Ceil(_UnaryMath):
    type_name = "Ceil"
    function = staticmethod(ceil)


class Constant(Node):
    type_name = "Constant"
    input_ports = ()
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("value",)

    def __init__(self, id: str, value: float = 0.0) -> None:
        super().__init__(id)
        self.value = finite_f32(value, "Constant value")

    def step(self, *, dt: float) -> float:  # type: ignore[override]
        return f32(self.value)


class Sign(_UnaryMath):
    type_name = "Sign"
    function = staticmethod(lambda value: (value > 0) - (value < 0))
