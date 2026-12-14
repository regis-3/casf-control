"""Built-in operators and their runtime state."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from math import isfinite

from .models.operators import PIDState
from .models.ports import TEMPERATURE_SAMPLE, SignalValue
from .nodes import Node
from .numeric import as_f32, f32, finite_f32


# Port declarations define the arity and types that the executor validates.
# Concrete step methods express those contracts with fixed signatures.
class TemperatureRelay(Node):
    type_name = "Relay"
    input_ports = output_ports = ("sample",)
    input_types = output_types = {"sample": TEMPERATURE_SAMPLE}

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
