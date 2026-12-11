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
        n_in, n_out, n_cfg, n_state = len(in_names), len(out_names), len(cfg_names), len(state_names)
        pool = [0.0] * (n_in + n_out + n_cfg + n_state)
        in_slots = list(range(0, n_in))
        out_slots = list(range(n_in, n_in + n_out))
        cfg_slots = list(range(n_in + n_out, n_in + n_out + n_cfg))
        state_slots = list(range(n_in + n_out + n_cfg, n_in + n_out + n_cfg + n_state))
        cfg_defaults = [cfg_ports[name] for name in cfg_names]
        state_defaults = [state_ports[name] for name in state_names]

        def direct_step(
            dt: float,
            ins: Dict[str, float],
            outs: Dict[str, float],
            cfg: Dict[str, float],
            state: Dict[str, float],
        ) -> None:
            for name, slot in zip(in_names, in_slots):
                pool[slot] = float(ins.get(name, 0.0))
            for name, slot in zip(out_names, out_slots):
                pool[slot] = float(outs.get(name, 0.0))
            for name, default, slot in zip(cfg_names, cfg_defaults, cfg_slots):
                pool[slot] = float(cfg.get(name, default))
            for name, default, slot in zip(state_names, state_defaults, state_slots):
                pool[slot] = float(state.get(name, default))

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


def _clamp_sym(value: float, limit: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return max(-limit, min(limit, value))


@register_op("PID_Advanced", ["in"], ["out"],
             cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9, "kd": 0.0, "d_tau": 0.0},
             state={"integ": 0.0, "prev_err": 0.0, "d_filt": 0.0})
def _pid_adv(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim, kd, d_tau = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]], pool[cfgs[3]], pool[cfgs[4]]
        err = pool[ins[0]]
        integ = _clamp_sym(pool[states[0]] + err * ki * dt, i_lim)
        d_filt = 0.0
        if dt > 0.0:
            raw_d = (err - pool[states[1]]) / dt
            alpha = dt / (d_tau + dt)
            d_filt = pool[states[2]] + alpha * (raw_d - pool[states[2]])
        pool[states[0]] = integ
        pool[states[1]] = err
        pool[states[2]] = d_filt
        pool[outs[0]] = kp * err + integ + kd * d_filt
    return step


@register_op("PID_Basic", ["in"], ["out"], cfg={"kp": 1.0, "ki": 0.0, "i_limit": 1e9}, state={"integ": 0.0})
def _pid_basic(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[0]], pool[cfgs[1]], pool[cfgs[2]]
        err = pool[ins[0]]
        pool[states[0]] = _clamp_sym(pool[states[0]] + err * ki * dt, i_lim)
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
        pool[outs[0]] = _clamp_sym(pool[ins[0]], pool[cfgs[0]])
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


@register_op("Adder", ["in1", "in2"], ["out"])
def _adder(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] + pool[ins[1]]
    return step


@register_op("Multiplier", ["in1", "in2"], ["out"])
def _multiplier(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] * pool[ins[1]]
    return step


@register_op("Divider", ["num", "den"], ["out"], cfg={"min_abs_den": 1e-6})
def _divider(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        eps = pool[cfgs[0]]
        den = pool[ins[1]]
        if not math.isfinite(den):
            pool[outs[0]] = 0.0
            return
        if abs(den) < eps:
            den = -eps if den < 0.0 else eps
        pool[outs[0]] = pool[ins[0]] / den
    return step


@register_op("LPF", ["in"], ["out"], cfg={"tau": 0.0}, state={"y": 0.0})
def _lpf(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        tau = pool[cfgs[0]]
        alpha = 1.0 if tau <= 0.0 else (dt / (tau + dt) if dt > 0.0 else 0.0)
        pool[states[0]] = pool[states[0]] + alpha * (pool[ins[0]] - pool[states[0]])
        pool[outs[0]] = pool[states[0]]
    return step


@register_op("Derivative", ["in"], ["out"], cfg={"tau": 0.0}, state={"prev": 0.0, "d_filt": 0.0})
def _derivative(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        x = pool[ins[0]]
        tau = pool[cfgs[0]]
        d_filt = 0.0
        if dt > 0.0:
            raw_d = (x - pool[states[0]]) / dt
            alpha = dt / (tau + dt)
            d_filt = pool[states[1]] + alpha * (raw_d - pool[states[1]])
        pool[states[0]] = x
        pool[states[1]] = d_filt
        pool[outs[0]] = d_filt
    return step


@register_op("RateLimiter", ["in"], ["out"], cfg={"max_rate": 1.0}, state={"prev": 0.0})
def _rate_limiter(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        max_delta = pool[cfgs[0]] * max(0.0, dt)
        delta = _clamp_sym(pool[ins[0]] - pool[states[0]], max_delta)
        pool[states[0]] = pool[states[0]] + delta
        pool[outs[0]] = pool[states[0]]
    return step


@register_op("Deadband", ["in"], ["out"], cfg={"width": 0.0})
def _deadband(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        x = pool[ins[0]]
        w = pool[cfgs[0]]
        if abs(x) <= w:
            pool[outs[0]] = 0.0
        else:
            pool[outs[0]] = x - w if x > 0.0 else x + w
    return step


@register_op("SaturateAsym", ["in"], ["out"], cfg={"min_val": -1.0, "max_val": 1.0})
def _saturate_asym(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        lo, hi = pool[cfgs[0]], pool[cfgs[1]]
        x = pool[ins[0]]
        if not math.isfinite(x):
            pool[outs[0]] = max(lo, min(hi, 0.0))
            return
        pool[outs[0]] = max(lo, min(hi, x))
    return step
