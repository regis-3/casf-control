"""Built-in operators and their runtime state."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from math import (acos, acosh, asin, asinh, atan, atan2, atanh, ceil, cos, cosh,
                  exp, floor, fmod, isfinite, log, log10, pow, sin, sinh, sqrt,
                  tan, tanh)

from .models.operators import PIDState
from .models.ports import SignalValue
from .nodes import Node
from .numeric import as_f32, f32, finite_f32


# Port declarations define the arity and types that the executor validates.
# Concrete step methods express those contracts with fixed signatures.
class Relay(Node):
    """Copy one sample unchanged. Subclasses can declare a different port type."""

    type_name = "Relay"
    input_ports = output_ports = ("sample",)

    def step(self, sample: SignalValue, *, dt: float) -> SignalValue:  # type: ignore[override]
        return sample


class Integrator(Node):
    type_name = "Integrator"
    input_ports = ("in",)
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("gain",)
    state_float_type = "f32"
    initial_fields = {"val": "initial"}

    def __init__(self, id: str, gain: float = 1.0, initial: float = 0.0) -> None:
        super().__init__(id)
        self.gain = finite_f32(gain, "Integrator gain")
        self.initial = finite_f32(initial, "Integrator initial value")
        self.value = f32(self.initial)

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        increment = f32(f32(f32(value) * f32(self.gain)) * f32(dt))
        self.value = f32(self.value + increment)
        return self.value

    def snapshot(self) -> float:
        return self.value

    def restore(self, snapshot: float) -> None:
        self.value = as_f32(snapshot, "Integrator value")


class Gain(Node):
    type_name = "Gain"
    input_ports = ("in",)
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("k",)

    def __init__(self, id: str, k: float = 1.0) -> None:
        super().__init__(id)
        self.k = finite_f32(k, "Gain k")

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        return f32(f32(value) * f32(self.k))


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


class _Comparison(Node):
    input_ports = ("in1", "in2")
    input_types = {"in1": "f32", "in2": "f32"}
    output_ports = ("out",)
    output_types = {"out": "bool"}
    function = staticmethod(lambda left, right: left == right)

    def step(self, left: float, right: float, *, dt: float) -> bool:  # type: ignore[override]
        return bool(self.function(f32(left), f32(right)))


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


class _BooleanBinary(Node):
    input_ports = ("in1", "in2")
    input_types = {"in1": "bool", "in2": "bool"}
    output_ports = ("out",)
    output_types = {"out": "bool"}
    function = staticmethod(lambda left, right: left and right)

    def step(self, left: bool, right: bool, *, dt: float) -> bool:  # type: ignore[override]
        return bool(self.function(left, right))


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


class Atan2(_BinaryMath):
    type_name = "Atan2"
    function = staticmethod(atan2)


class Negate(_UnaryMath):
    type_name = "Negate"
    function = staticmethod(lambda value: -value)


class Absolute(_UnaryMath):
    type_name = "Absolute"
    function = staticmethod(abs)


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


class Floor(_UnaryMath):
    type_name = "Floor"
    function = staticmethod(floor)


class Ceil(_UnaryMath):
    type_name = "Ceil"
    function = staticmethod(ceil)


class Sign(_UnaryMath):
    type_name = "Sign"
    function = staticmethod(lambda value: (value > 0) - (value < 0))


class Multiplexer(Node):
    """Select in1 when select is false and in2 when select is true."""

    type_name = "Multiplexer"
    input_ports = ("in1", "in2", "select")
    input_types = {"in1": "f32", "in2": "f32", "select": "bool"}
    output_ports = ("out",)

    def step(self, in1: float, in2: float, select: bool, *, dt: float) -> float:  # type: ignore[override]
        return f32(in2 if select else in1)


def _symmetric_limit(value: float, limit: float) -> float:
    if not isfinite(value) or not isfinite(limit) or limit < 0:
        raise ValueError("Clamping requires a finite value and a finite nonnegative limit")
    return max(-limit, min(limit, value))


def _limit(value: float, label: str) -> float:
    number = finite_f32(value, label)
    if number < 0:
        raise ValueError(f"{label} must be nonnegative")
    return number


class Clamp(Node):
    type_name = "Clamp"
    input_ports = ("in",)
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("limit",)
    nonnegative_parameters = ("limit",)

    def __init__(self, id: str, limit: float = 1.0) -> None:
        super().__init__(id)
        self.limit = _limit(limit, "Clamp limit")

    def step(self, input: float, *, dt: float) -> float:  # type: ignore[override]
        return _symmetric_limit(f32(input), f32(self.limit))


class PID(Node):
    """PID on error with a bounded integral and optional derivative filter."""

    type_name = "PID"
    input_ports = ("in",)
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("kp", "ki", "kd", "i_limit", "d_tau")
    nonnegative_parameters = ("i_limit", "d_tau")
    state_float_type = "f32"
    initial_fields = {"integral": "initial_integral", "previous_error": "initial_previous_error",
                      "derivative": "initial_derivative"}

    def __init__(self, id: str, *, kp: float = 1.0,
                 ki: float = 0.0,
                 kd: float = 0.0,
                 i_limit: float = 1e9,
                 d_tau: float = 0.0,
                 initial_integral: float = 0.0,
                 initial_previous_error: float = 0.0,
                 initial_derivative: float = 0.0) -> None:
        super().__init__(id)
        self.kp = finite_f32(kp, "PID kp")
        self.ki = finite_f32(ki, "PID ki")
        self.kd = finite_f32(kd, "PID kd")
        self.i_limit = _limit(i_limit, "PID i_limit")
        self.d_tau = _limit(d_tau, "PID d_tau")
        self.initial_integral = finite_f32(initial_integral, "PID initial integral")
        self.initial_previous_error = finite_f32(initial_previous_error, "PID initial previous error")
        self.initial_derivative = finite_f32(initial_derivative, "PID initial derivative")
        self.state = PIDState(f32(self.initial_integral), f32(self.initial_previous_error),
                              f32(self.initial_derivative))

    def _filtered_derivative(self, error: float, dt: float, d_tau: float) -> float:
        filter_time = as_f32(f32(d_tau + dt), "PID filter time")
        slope = f32(f32(error - self.state.previous_error) / dt)
        alpha = f32(dt / filter_time)
        change = f32(alpha * f32(slope - self.state.derivative))
        return as_f32(f32(self.state.derivative + change), "PID derivative")

    def step(self, error: float, *, dt: float) -> float:  # type: ignore[override]
        error = as_f32(error, "PID error")
        dt = f32(_limit(dt, "PID dt"))
        # Parameters can be reassigned between ticks. Validate at the point of use.
        kp = as_f32(self.kp, "PID kp")
        ki = as_f32(self.ki, "PID ki")
        kd = as_f32(self.kd, "PID kd")
        i_limit = f32(_limit(self.i_limit, "PID i_limit"))
        d_tau = f32(_limit(self.d_tau, "PID d_tau"))
        next_state = self.state
        if dt > 0.0:
            increment = f32(f32(error * ki) * dt)
            integral = _symmetric_limit(f32(self.state.integral + increment), i_limit)
            derivative = 0.0
            if kd != 0.0:
                derivative = self._filtered_derivative(error, dt, d_tau)
            next_state = PIDState(integral, error, derivative)

        proportional_and_integral = f32(f32(kp * error) + next_state.integral)
        output = as_f32(f32(proportional_and_integral + f32(kd * next_state.derivative)), "PID output")
        self.state = next_state
        return output

    def snapshot(self) -> dict[str, float]:
        return asdict(self.state)

    def restore(self, snapshot: Mapping[str, float]) -> None:
        self.state = PIDState(
            integral=as_f32(snapshot["integral"], "PID integral"),
            previous_error=as_f32(snapshot["previous_error"], "PID previous error"),
            derivative=as_f32(snapshot["derivative"], "PID derivative"),
        )


class UnitDelay(Node):
    """Output the previous sample, then store the input for the next tick."""

    type_name = "UnitDelay"
    input_ports = ("in",)
    output_ports = ("out",)
    initial_aliases = {"init": "prev"}
    state_float_type = "f32"
    initial_fields = {"prev": "initial"}

    def __init__(self, id: str, initial: float = 0.0) -> None:
        super().__init__(id)
        self.initial = finite_f32(initial, "UnitDelay initial sample")
        self.previous = f32(self.initial)

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        output = self.previous
        self.previous = as_f32(value, "UnitDelay input")
        return output

    def snapshot(self) -> float:
        return self.previous

    def restore(self, snapshot: float) -> None:
        self.previous = as_f32(snapshot, "UnitDelay previous sample")
