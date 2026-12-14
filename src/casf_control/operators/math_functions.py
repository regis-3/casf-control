"""Trigonometric, logarithmic, and hyperbolic scalar operators."""

from __future__ import annotations

from math import (acos, acosh, asin, asinh, atan, atan2, atanh, cos, cosh, exp, log,
                  log10, sin, sinh, sqrt, tan, tanh)

from ._base import _BinaryMath, _UnaryMath


class Atan2(_BinaryMath):
    type_name = "Atan2"
    function = staticmethod(atan2)


class SquareRoot(_UnaryMath):
    type_name = "SquareRoot"
    function = staticmethod(sqrt)


class Exponential(_UnaryMath):
    type_name = "Exponential"
    function = staticmethod(exp)


class NaturalLog(_UnaryMath):
    type_name = "NaturalLog"
    function = staticmethod(log)


class Log10(_UnaryMath):
    type_name = "Log10"
    function = staticmethod(log10)


class Sine(_UnaryMath):
    type_name = "Sine"
    function = staticmethod(sin)


class Cosine(_UnaryMath):
    type_name = "Cosine"
    function = staticmethod(cos)


class Tangent(_UnaryMath):
    type_name = "Tangent"
    function = staticmethod(tan)


class ArcSine(_UnaryMath):
    type_name = "ArcSine"
    function = staticmethod(asin)


class ArcCosine(_UnaryMath):
    type_name = "ArcCosine"
    function = staticmethod(acos)


class ArcTangent(_UnaryMath):
    type_name = "ArcTangent"
    function = staticmethod(atan)


class HyperbolicSine(_UnaryMath):
    type_name = "HyperbolicSine"
    function = staticmethod(sinh)


class HyperbolicCosine(_UnaryMath):
    type_name = "HyperbolicCosine"
    function = staticmethod(cosh)


class HyperbolicTangent(_UnaryMath):
    type_name = "HyperbolicTangent"
    function = staticmethod(tanh)


class InverseHyperbolicSine(_UnaryMath):
    type_name = "InverseHyperbolicSine"
    function = staticmethod(asinh)


class InverseHyperbolicCosine(_UnaryMath):
    type_name = "InverseHyperbolicCosine"
    function = staticmethod(acosh)


class InverseHyperbolicTangent(_UnaryMath):
    type_name = "InverseHyperbolicTangent"
    function = staticmethod(atanh)
