from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List

from .models.pipeline import StepFn

OpBuilder = Callable[[Dict[str, Any]], StepFn]


@dataclass(frozen=True)
class OpSpec:
    in_ports: List[str]
    out_ports: List[str]
    cfg_ports: Dict[str, float] = field(default_factory=dict)
    state_ports: Dict[str, float] = field(default_factory=dict)
    build: OpBuilder = None  # type: ignore[assignment]


OPS: Dict[str, OpSpec] = {}


def op(
    name: str,
    in_ports: List[str],
    out_ports: List[str],
    cfg: Dict[str, float] | None = None,
    state: Dict[str, float] | None = None,
):
    def decorator(fn: OpBuilder) -> OpBuilder:
        OPS[name] = OpSpec(
            in_ports=in_ports,
            out_ports=out_ports,
            cfg_ports=cfg or {},
            state_ports=state or {},
            build=fn,
        )
        return fn
    return decorator


@op("ConstSource", [], ["out"], cfg={"val": 0.0})
def _const(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[cfgs[0]]
    return step


@op("Integrator", ["in"], ["out"], cfg={"gain": 1.0}, state={"val": 0.0})
def _integrator(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[states[0]] += pool[ins[0]] * pool[cfgs[0]] * dt
        pool[outs[0]] = pool[states[0]]
    return step


@op("KinematicsCos", ["in", "theta"], ["out"], cfg={"min_cos": 0.08})
def _kinematics_cos(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        c = max(pool[cfgs[0]], abs(math.cos(pool[ins[1]])))
        pool[outs[0]] = pool[ins[0]] / c
    return step


@op("PID_Advanced", ["in"], ["out"], cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9}, state={"integ": 0.0})
def _pid_adv(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        err = pool[ins[0]]
        pool[states[0]] = max(-i_lim, min(i_lim, pool[states[0]] + err * ki * dt))
        pool[outs[0]] = kp * err + pool[states[0]]
    return step


@op("PID_Basic", ["in"], ["out"], cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9}, state={"integ": 0.0})
def _pid_basic(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        err = pool[ins[0]]
        pool[states[0]] = max(-i_lim, min(i_lim, pool[states[0]] + err * ki * dt))
        pool[outs[0]] = kp * err + pool[states[0]]
    return step


@op("Subtractor", ["in1", "in2"], ["out"])
def _sub(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] - pool[ins[1]]
    return step


@op("Clamp", ["in"], ["out"], cfg={"limit": 1.0})
def _clamp(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        lim = pool[cfgs[0]]
        v = pool[ins[0]]
        pool[outs[0]] = max(-lim, min(lim, v))
    return step


@op("MotorInertia1D", ["torque"], ["omega", "angle"], cfg={"J": 0.015, "b": 0.02, "torque_scale": 1.0}, state={"omega": 0.0, "angle": 0.0})
def _motor_1d(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        J, b, scale = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        tau = pool[ins[0]] * scale
        alpha = (tau - b * pool[states[0]]) / J
        pool[states[0]] += alpha * dt
        pool[states[1]] += pool[states[0]] * dt
        pool[outs[0]] = pool[states[0]]
        pool[outs[1]] = pool[states[1]]
    return step


@op("Gain", ["in"], ["out"], cfg={"k": 1.0})
def _gain(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] * pool[cfgs[0]]
    return step


@op("Mux2", ["sel", "in0", "in1"], ["out"])
def _mux2(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        sel = int(round(pool[ins[0]]))
        pool[outs[0]] = pool[ins[2]] if sel == 1 else pool[ins[1]]
    return step


@op("ZOH", ["in"], ["out"])
def _zoh(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]]
    return step


@op("UnitDelay", ["in"], ["out"], state={"prev": 0.0})
def _unit_delay(params: Dict[str, Any]) -> StepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[states[0]]
        pool[states[0]] = pool[ins[0]]
    return step
