from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .pipeline import PoolStepFn
from ..model.schema import DirectStepFn

OpBuilder = Callable[[Dict[str, Any]], PoolStepFn]


@dataclass(frozen=True)
class OpSpec:
    """Operator specification supporting both pool-indexed and direct step builders. / Специфікація операції з підтримкою табличного і прямого кроків."""

    in_ports: List[str]
    out_ports: List[str]
    cfg_ports: Dict[str, float] = field(default_factory=dict)
    state_ports: Dict[str, float] = field(default_factory=dict)
    build: Optional[OpBuilder] = None
    build_direct: Optional[Callable[[Dict[str, Any]], DirectStepFn]] = None

    @property
    def cfg_defaults(self) -> Dict[str, float]:
        return self.cfg_ports

    @property
    def state_defaults(self) -> Dict[str, float]:
        return self.state_ports


OPS: Dict[str, OpSpec] = {}


def _adapt_pool_to_direct(
    pool_builder: OpBuilder,
    in_ports: List[str],
    out_ports: List[str],
    cfg_ports: Dict[str, float],
    state_ports: Dict[str, float],
) -> Callable[[Dict[str, Any]], DirectStepFn]:
    # Adapt a pool-indexed operator builder to the dictionary-based direct step interface.
    in_names = list(in_ports)
    out_names = list(out_ports)
    cfg_names = list(cfg_ports.keys())
    state_names = list(state_ports.keys())

    def direct_builder(params: Dict[str, Any]) -> DirectStepFn:
        pool_fn = pool_builder(params)

        def direct_step(
            dt: float,
            ins: Dict[str, float],
            outs: Dict[str, float],
            cfg: Dict[str, float],
            state: Dict[str, float],
        ) -> None:
            pool = [0.0] * (len(in_names) + len(out_names) + len(cfg_names) + len(state_names))
            offset = 0
            in_slots: List[int] = []
            for name in in_names:
                pool[offset] = float(ins.get(name, 0.0))
                in_slots.append(offset)
                offset += 1
            out_slots: List[int] = []
            for name in out_names:
                pool[offset] = float(outs.get(name, 0.0))
                out_slots.append(offset)
                offset += 1
            cfg_slots: List[int] = []
            for name in cfg_names:
                pool[offset] = float(cfg.get(name, cfg_ports[name]))
                cfg_slots.append(offset)
                offset += 1
            state_slots: List[int] = []
            for name in state_names:
                pool[offset] = float(state.get(name, state_ports[name]))
                state_slots.append(offset)
                offset += 1

            pool_fn(dt, pool, in_slots, out_slots, cfg_slots, state_slots)

            for name, slot in zip(out_names, out_slots):
                outs[name] = pool[slot]
            for name, slot in zip(state_names, state_slots):
                state[name] = pool[slot]

        return direct_step

    return direct_builder


def register_op(
    name: str,
    in_ports: List[str],
    out_ports: List[str],
    cfg: Optional[Dict[str, float]] = None,
    state: Optional[Dict[str, float]] = None,
    build_direct: Optional[Callable[[Dict[str, Any]], DirectStepFn]] = None,
):
    cfg_map = dict(cfg or {})
    state_map = dict(state or {})

    def decorator(fn: OpBuilder) -> OpBuilder:
        OPS[name] = OpSpec(
            in_ports=list(in_ports),
            out_ports=list(out_ports),
            cfg_ports=cfg_map,
            state_ports=state_map,
            build=fn,
            build_direct=build_direct or _adapt_pool_to_direct(fn, list(in_ports), list(out_ports), cfg_map, state_map),
        )
        return fn

    return decorator


@register_op("ConstSource", [], ["out"], cfg={"val": 0.0})
def _const(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[cfgs[0]]
    return step


@register_op("Integrator", ["in"], ["out"], cfg={"gain": 1.0}, state={"val": 0.0})
def _integrator(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[states[0]] += pool[ins[0]] * pool[cfgs[0]] * dt
        pool[outs[0]] = pool[states[0]]
    return step


@register_op("KinematicsCos", ["in", "theta"], ["out"], cfg={"min_cos": 0.08})
def _kinematics_cos(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        c = max(pool[cfgs[0]], abs(math.cos(pool[ins[1]])))
        pool[outs[0]] = pool[ins[0]] / c
    return step


@register_op("PID_Advanced", ["in"], ["out"], cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9}, state={"integ": 0.0})
def _pid_adv(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        err = pool[ins[0]]
        pool[states[0]] = max(-i_lim, min(i_lim, pool[states[0]] + err * ki * dt))
        pool[outs[0]] = kp * err + pool[states[0]]
    return step


@register_op("PID_Basic", ["in"], ["out"], cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9}, state={"integ": 0.0})
def _pid_basic(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        err = pool[ins[0]]
        pool[states[0]] = max(-i_lim, min(i_lim, pool[states[0]] + err * ki * dt))
        pool[outs[0]] = kp * err + pool[states[0]]
    return step


@register_op("Subtractor", ["in1", "in2"], ["out"])
def _sub(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] - pool[ins[1]]
    return step


@register_op("Clamp", ["in"], ["out"], cfg={"limit": 1.0})
def _clamp(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        lim = pool[cfgs[0]]
        v = pool[ins[0]]
        pool[outs[0]] = max(-lim, min(lim, v))
    return step


@register_op("MotorInertia1D", ["torque"], ["omega", "angle"], cfg={"J": 0.015, "b": 0.02, "torque_scale": 1.0}, state={"omega": 0.0, "angle": 0.0})
def _motor_1d(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        J, b, scale = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        tau = pool[ins[0]] * scale
        alpha = (tau - b * pool[states[0]]) / J
        pool[states[0]] += alpha * dt
        pool[states[1]] += pool[states[0]] * dt
        pool[outs[0]] = pool[states[0]]
        pool[outs[1]] = pool[states[1]]
    return step


@register_op("Gain", ["in"], ["out"], cfg={"k": 1.0})
def _gain(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] * pool[cfgs[0]]
    return step


@register_op("Mux2", ["sel", "in0", "in1"], ["out"])
def _mux2(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        sel = int(round(pool[ins[0]]))
        pool[outs[0]] = pool[ins[2]] if sel == 1 else pool[ins[1]]
    return step


@register_op("ZOH", ["in"], ["out"])
def _zoh(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]]
    return step


@register_op("UnitDelay", ["in"], ["out"], state={"prev": 0.0})
def _unit_delay(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[states[0]]
        pool[states[0]] = pool[ins[0]]
    return step
