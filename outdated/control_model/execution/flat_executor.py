from __future__ import annotations

from typing import TYPE_CHECKING, Mapping, Protocol, Sequence

from ..model.parameters import finite_f32
from ..model.operator_types import OPERATOR_TYPES
from .cdc import CdcChannel

if TYPE_CHECKING:
    from .pipeline import CompiledCdcLink, PoolStepFn


class FlatRow(Protocol):
    op_type: str
    path: str
    step_fn: PoolStepFn
    in_slots: Sequence[int]
    out_slots: Sequence[int]
    cfg_slots: Sequence[int]
    state_slots: Sequence[int]


def _require_finite(pool: Sequence[float], slots: Sequence[int], context: str) -> None:
    for slot in slots:
        finite_f32(pool[slot], f"{context} at slot {slot}")


def execute_flat_domain(
    pool: list[float],
    rows: Sequence[FlatRow],
    row_ids: Sequence[int],
    cdc_links: Sequence[CompiledCdcLink],
    channels: Sequence[CdcChannel],
    domain: str,
    dt: float,
    direct_wires: Mapping[str, Sequence[tuple[int, int]]],
) -> None:
    for link, channel in zip(cdc_links, channels):
        if link.producer_domain == domain:
            channel.commit()
    for link, channel in zip(cdc_links, channels):
        if link.consumer_domain == domain:
            pool[link.dst_slot] = channel.read()
            _require_finite(pool, (link.dst_slot,), f"CDC input for {domain}")

    delayed = [rows[row_id] for row_id in row_ids
               if OPERATOR_TYPES[rows[row_id].op_type].execution == "delay"]
    for row in delayed:
        _require_finite(pool, row.state_slots, f"state of {row.path}")
        pool[row.out_slots[0]] = pool[row.state_slots[0]]

    pending_states: dict[int, float] = {}
    for row_id in row_ids:
        row = rows[row_id]
        if OPERATOR_TYPES[row.op_type].execution == "delay":
            continue
        for src, dst in direct_wires.get(row.path, ()):
            pool[dst] = pool[src]
        _require_finite(pool, row.in_slots, f"input of {row.path}")
        _require_finite(pool, row.state_slots, f"state of {row.path}")
        _require_finite(pool, row.cfg_slots, f"config of {row.path}")
        old_state = [pool[slot] for slot in row.state_slots]
        row.step_fn(dt, pool, row.in_slots, row.out_slots, row.cfg_slots, row.state_slots)
        _require_finite(pool, row.out_slots, f"output of {row.path}")
        _require_finite(pool, row.state_slots, f"next state of {row.path}")
        for slot, old_value in zip(row.state_slots, old_state):
            pending_states[slot] = pool[slot]
            pool[slot] = old_value

    for row in delayed:
        for src, dst in direct_wires.get(row.path, ()):
            pool[dst] = pool[src]
        _require_finite(pool, row.in_slots, f"input of {row.path}")
        pending_states[row.state_slots[0]] = pool[row.in_slots[0]]
    for slot, value in pending_states.items():
        pool[slot] = value

    for link, channel in zip(cdc_links, channels):
        if link.producer_domain == domain:
            _require_finite(pool, (link.src_slot,), f"CDC output for {domain}")
            channel.write(pool[link.src_slot])
