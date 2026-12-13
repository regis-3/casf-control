import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List
from models import LimitTriggeredEvent

@dataclass
class OpContext:
    dt: float
    tick: int
    node_path: str
    params: Dict[str, Any]
    state: Dict[str, float]
    emit_event: Callable[[Any], None]

OpKernel = Callable[[List[float], OpContext], float]

class OpRegistry:
    def __init__(self) -> None:
        self._kernels: Dict[str, OpKernel] = {}

    def register(self, op_type: str) -> Callable[[OpKernel], OpKernel]:
        def decorator(fn: OpKernel) -> OpKernel:
            self._kernels[op_type] = fn
            return fn
        return decorator

    def get(self, op_type: str) -> OpKernel:
        if op_type not in self._kernels:
            raise KeyError(f"Kernel not registered for op '{op_type}'")
        return self._kernels[op_type]

DEFAULT_OPS = OpRegistry()

@DEFAULT_OPS.register("Integrator")
def op_integrator(inputs: List[float], ctx: OpContext) -> float:
    acc = ctx.state.get("acc", 0.0) + inputs[0] * ctx.params.get("gain", 1.0) * ctx.dt
    ctx.state["acc"] = acc
    return acc

@DEFAULT_OPS.register("KinematicsCos")
def op_kinematics_cos(inputs: List[float], ctx: OpContext) -> float:
    rate_cmd, theta_pitch = inputs[0], inputs[1]
    min_cos = ctx.params.get("min_cos", 0.08)
    cos_val = max(abs(math.cos(theta_pitch)), min_cos)
    return rate_cmd / cos_val

@DEFAULT_OPS.register("PID_Advanced")
def op_pid_advanced(inputs: List[float], ctx: OpContext) -> float:
    err = inputs[0]
    kp = ctx.params.get("kp", 1.0)
    ki = ctx.params.get("ki", 0.0)
    integral = ctx.state.get("i", 0.0) + err * ki * ctx.dt
    ctx.state["i"] = integral
    return err * kp + integral

@DEFAULT_OPS.register("Subtractor")
def op_subtractor(inputs: List[float], ctx: OpContext) -> float:
    return inputs[0] - inputs[1]

@DEFAULT_OPS.register("PID_Basic")
def op_pid_basic(inputs: List[float], ctx: OpContext) -> float:
    err = inputs[0]
    kp = ctx.params.get("kp", 1.0)
    ki = ctx.params.get("ki", 0.0)
    integral = ctx.state.get("i", 0.0) + err * ki * ctx.dt
    ctx.state["i"] = integral
    return err * kp + integral

@DEFAULT_OPS.register("Clamp")
def op_clamp(inputs: List[float], ctx: OpContext) -> float:
    raw = inputs[0]
    limit = float(ctx.params["limit"])
    clamped = max(-limit, min(limit, raw))
    if clamped != raw:
        ctx.emit_event(LimitTriggeredEvent(
            tick=ctx.tick,
            node_path=ctx.node_path,
            raw_value=raw,
            clamped_value=clamped,
        ))
    return clamped