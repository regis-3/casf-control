"""Stateful operators used in control and signal pipelines."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from math import isfinite

from ..models.ports import SignalValue
from ..runtime.nodes import Node
from ..numeric import as_f32, f32, finite_f32
from ._base import _limit, _symmetric_limit
from .state import PIDState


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


class Derivative(Node):
    """Finite difference with an explicit first-sample state boundary."""

    type_name = "Derivative"
    input_ports = ("in",)
    output_ports = ("out",)
    state_float_type = "f32"
    initial_fields = {"prev": "initial", "first": "initial_first"}

    def __init__(self, id: str, initial: float = 0.0, initial_first: float = 1.0) -> None:
        super().__init__(id)
        self.initial = finite_f32(initial, "Derivative initial")
        self.initial_first = finite_f32(initial_first, "Derivative initial_first")
        self.previous = f32(self.initial)
        self.first = f32(self.initial_first)

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        value = as_f32(value, "Derivative input")
        dt = f32(_limit(dt, "Derivative dt"))
        if dt <= 0.0:
            return 0.0
        if self.first != 0.0:
            result = 0.0
            self.first = 0.0
        else:
            result = f32((value - self.previous) / dt)
        self.previous = value
        return as_f32(result, "Derivative output")

    def snapshot(self) -> dict[str, float]:
        return {"prev": self.previous, "first": self.first}

    def restore(self, snapshot: dict[str, float]) -> None:
        self.previous = as_f32(snapshot["prev"], "Derivative previous")
        self.first = as_f32(snapshot["first"], "Derivative first")


class TimeScale(Node):
    """Multiply a signal by the elapsed time of the current tick."""

    type_name = "TimeScale"
    input_ports = ("in",)
    output_ports = ("out",)

    def step(self, value: float, *, dt: float) -> float:  # type: ignore[override]
        return as_f32(f32(value) * f32(_limit(dt, "TimeScale dt")), "TimeScale output")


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


class PI(Node):
    """Parallel PI controller with a bounded integral state."""

    type_name = "PI"
    input_ports = ("in",)
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("kp", "ki", "i_limit")
    nonnegative_parameters = ("i_limit",)
    state_float_type = "f32"
    initial_fields = {"integral": "initial_integral"}

    def __init__(self, id: str, *, kp: float = 1.0, ki: float = 0.0,
                 i_limit: float = 1e9, initial_integral: float = 0.0) -> None:
        super().__init__(id)
        self.kp = finite_f32(kp, "PI kp")
        self.ki = finite_f32(ki, "PI ki")
        self.i_limit = _limit(i_limit, "PI i_limit")
        self.initial_integral = finite_f32(initial_integral, "PI initial integral")
        self.integral = f32(self.initial_integral)

    def step(self, error: float, *, dt: float) -> float:  # type: ignore[override]
        error = as_f32(error, "PI error")
        dt = f32(_limit(dt, "PI dt"))
        kp = as_f32(self.kp, "PI kp")
        ki = as_f32(self.ki, "PI ki")
        i_limit = f32(_limit(self.i_limit, "PI i_limit"))
        if dt > 0.0:
            increment = f32(f32(error * ki) * dt)
            self.integral = _symmetric_limit(f32(self.integral + increment), i_limit)
        return as_f32(f32(kp * error) + self.integral, "PI output")

    def snapshot(self) -> float:
        return self.integral

    def restore(self, snapshot: float) -> None:
        self.integral = as_f32(snapshot, "PI integral")


class PD(Node):
    """PD controller with an externally supplied derivative feedback input."""

    type_name = "PD"
    input_ports = ("error", "derivative")
    output_ports = ("out",)
    parameter_names = runtime_parameter_names = ("kp", "kd")

    def __init__(self, id: str, *, kp: float = 1.0, kd: float = 0.0) -> None:
        super().__init__(id)
        self.kp = finite_f32(kp, "PD kp")
        self.kd = finite_f32(kd, "PD kd")

    def step(self, error: float, derivative: float, *, dt: float) -> float:  # type: ignore[override]
        del dt
        return as_f32(f32(self.kp * as_f32(error, "PD error")) +
                      f32(self.kd * as_f32(derivative, "PD derivative")), "PD output")


class TruncateI32(Node):
    """Truncate a finite f32 value toward zero at an integer boundary."""

    type_name = "TruncateI32"
    input_ports = ("in",)
    output_ports = ("out",)
    input_types = {"in": "f32"}
    output_types = {"out": "i32"}

    def step(self, value: float, *, dt: float) -> int:  # type: ignore[override]
        del dt
        value = float(value)
        if not isfinite(value) or value < -2147483648.0 or value > 2147483647.0:
            raise ValueError("TruncateI32 input is outside the i32 range")
        return int(value)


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
