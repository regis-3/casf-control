from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional

from .pipeline import PoolStepFn
from ..model.schema import DirectStepFn
from ..model.operator_types import OPERATOR_TYPES, OperatorType

OpBuilder = Callable[[Dict[str, Any]], PoolStepFn]


@dataclass(frozen=True)
class OpSpec:
    """One operator type: declared fields bound to its Python implementation."""

    definition: OperatorType
    build: OpBuilder
    build_direct: Callable[[Dict[str, Any]], DirectStepFn]

    @property
    def in_ports(self) -> List[str]:
        return [port.name for port in self.definition.inputs]

    @property
    def out_ports(self) -> List[str]:
        return [port.name for port in self.definition.outputs]

    @property
    def cfg_ports(self) -> Dict[str, float]:
        return {field.name: field.default for field in self.definition.parameters}

    @property
    def state_ports(self) -> Dict[str, float]:
        return {field.name: field.default for field in self.definition.state}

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
    build_direct: Optional[Callable[[Dict[str, Any]], DirectStepFn]] = None,
):
    definition = OPERATOR_TYPES[name]
    in_ports = [port.name for port in definition.inputs]
    out_ports = [port.name for port in definition.outputs]
    cfg_map = {field.name: field.default for field in definition.parameters}
    state_map = {field.name: field.default for field in definition.state}

    def decorator(fn: OpBuilder) -> OpBuilder:
        OPS[name] = OpSpec(
            definition=definition,
            build=fn,
            build_direct=build_direct or _adapt_pool_to_direct(fn, list(in_ports), list(out_ports), cfg_map, state_map),
        )
        return fn

    return decorator


@register_op('ConstSource')
def _const(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[cfgs[0]]
    return step


@register_op('Integrator')
def _integrator(params: Dict[str, Any]) -> PoolStepFn:
    definition = OPERATOR_TYPES["Integrator"]
    input_index = definition.index_of("inputs", "in")
    output_index = definition.index_of("outputs", "out")
    gain_index = definition.index_of("parameters", "gain")
    state_index = definition.index_of("state", "val")

    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[states[state_index]] += pool[ins[input_index]] * pool[cfgs[gain_index]] * dt
        pool[outs[output_index]] = pool[states[state_index]]
    return step


@register_op('KinematicsCos')
def _kinematics_cos(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        c = max(pool[cfgs[0]], abs(math.cos(pool[ins[1]])))
        pool[outs[0]] = pool[ins[0]] / c
    return step


def _clamp_sym(value: float, limit: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return max(-limit, min(limit, value))


@register_op('PID_Advanced')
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


@register_op('PID_Basic')
def _pid_basic(params: Dict[str, Any]) -> PoolStepFn:
    definition = OPERATOR_TYPES["PID_Basic"]
    input_index = definition.index_of("inputs", "in")
    output_index = definition.index_of("outputs", "out")
    kp_index = definition.index_of("parameters", "kp")
    ki_index = definition.index_of("parameters", "ki")
    limit_index = definition.index_of("parameters", "i_limit")
    state_index = definition.index_of("state", "integ")

    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        kp, ki, i_lim = pool[cfgs[kp_index]], pool[cfgs[ki_index]], pool[cfgs[limit_index]]
        err = pool[ins[input_index]]
        pool[states[state_index]] = _clamp_sym(pool[states[state_index]] + err * ki * dt, i_lim)
        pool[outs[output_index]] = kp * err + pool[states[state_index]]
    return step


@register_op('Subtractor')
def _sub(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] - pool[ins[1]]
    return step


@register_op('Clamp')
def _clamp(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = _clamp_sym(pool[ins[0]], pool[cfgs[0]])
    return step


@register_op('MotorInertia1D')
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


@register_op('Gain')
def _gain(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] * pool[cfgs[0]]
    return step


@register_op('Mux2')
def _mux2(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        sel = int(round(pool[ins[0]]))
        pool[outs[0]] = pool[ins[2]] if sel == 1 else pool[ins[1]]
    return step


@register_op('ZOH')
def _zoh(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]]
    return step


@register_op('UnitDelay')
def _unit_delay(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[states[0]]
        pool[states[0]] = pool[ins[0]]
    return step


@register_op('Adder')
def _adder(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] + pool[ins[1]]
    return step


@register_op('Multiplier')
def _multiplier(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        pool[outs[0]] = pool[ins[0]] * pool[ins[1]]
    return step


@register_op('Divider')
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


@register_op('LPF')
def _lpf(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        tau = pool[cfgs[0]]
        alpha = 1.0 if tau <= 0.0 else (dt / (tau + dt) if dt > 0.0 else 0.0)
        pool[states[0]] = pool[states[0]] + alpha * (pool[ins[0]] - pool[states[0]])
        pool[outs[0]] = pool[states[0]]
    return step


@register_op('Derivative')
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


@register_op('RateLimiter')
def _rate_limiter(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        max_delta = pool[cfgs[0]] * max(0.0, dt)
        delta = _clamp_sym(pool[ins[0]] - pool[states[0]], max_delta)
        pool[states[0]] = pool[states[0]] + delta
        pool[outs[0]] = pool[states[0]]
    return step


@register_op('Deadband')
def _deadband(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        x = pool[ins[0]]
        w = pool[cfgs[0]]
        if abs(x) <= w:
            pool[outs[0]] = 0.0
        else:
            pool[outs[0]] = x - w if x > 0.0 else x + w
    return step


@register_op('SaturateAsym')
def _saturate_asym(params: Dict[str, Any]) -> PoolStepFn:
    def step(dt: float, pool: List[float], ins: List[int], outs: List[int], cfgs: List[int], states: List[int]) -> None:
        lo, hi = pool[cfgs[0]], pool[cfgs[1]]
        x = pool[ins[0]]
        if not math.isfinite(x):
            pool[outs[0]] = max(lo, min(hi, 0.0))
            return
        pool[outs[0]] = max(lo, min(hi, x))
    return step
