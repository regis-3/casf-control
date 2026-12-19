"""Logical execution-storage description derived from an execution table."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from ..operators import UnitDelay
from .execution import CdcInstruction, ExecutionTable, Instruction


@dataclass(frozen=True)
class StorageSignal:
    name: str
    type: str
    logical_slot: int
    role: str
    first_use: int | None
    last_use: int | None
    physical_slot: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "logical_slot": self.logical_slot,
            "role": self.role,
            "first_use": self.first_use,
            "last_use": self.last_use,
            "physical_slot": self.physical_slot,
        }


@dataclass(frozen=True)
class ExecutionStorageSchema:
    """Storage metadata; it does not allocate or bind platform memory."""

    policy: str
    signals: dict[str, StorageSignal]
    pool_counts: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "pools": [{"type": type_name, "logical_cells": count}
                      for type_name, count in sorted(self.pool_counts.items())],
            "signals": {name: signal.to_dict() for name, signal in self.signals.items()},
        }


def build_execution_storage_schema(table: ExecutionTable, *, policy: str = "stable_slots") -> ExecutionStorageSchema:
    """Describe signal lifetime and current stable-slot allocation.

    Liveness is reported for later reuse allocation, but this first version
    always preserves the execution table's logical slot mapping.
    """
    if policy not in {"stable_slots", "lifetime_reuse"}:
        raise ValueError("storage policy must be stable_slots or lifetime_reuse")
    uses: dict[int, list[int]] = {slot: [] for slot in table.signal_slots.values()}
    state_slots: set[int] = set()
    cdc_slots: set[int] = set()
    for row_index, instruction in enumerate(table.instructions):
        if isinstance(instruction, Instruction):
            for slot in (*instruction.inputs, *instruction.outputs):
                uses[slot].append(row_index)
            if isinstance(instruction.node, UnitDelay):
                state_slots.update(instruction.outputs)
        elif isinstance(instruction, CdcInstruction):
            uses[instruction.slot].append(row_index)
            cdc_slots.add(instruction.slot)

    output_slots = set(table.signal_slots[name] for name in table.outputs.values())
    input_slots = {slot for name, slot in table.signal_slots.items() if name.startswith("in.")}
    signals: dict[str, StorageSignal] = {}
    pool_counts: dict[str, int] = {}
    for name, logical_slot in table.signal_slots.items():
        use_indices = uses[logical_slot]
        role = ("state" if logical_slot in state_slots else
                "cdc" if logical_slot in cdc_slots else
                "input" if logical_slot in input_slots else
                "output" if logical_slot in output_slots else "temporary")
        type_name = str(table.signal_types[name])
        pool_counts[type_name] = pool_counts.get(type_name, 0) + 1
        signals[name] = StorageSignal(
            name=name,
            type=type_name,
            logical_slot=logical_slot,
            role=role,
            first_use=min(use_indices) if use_indices else None,
            last_use=max(use_indices) if use_indices else None,
            physical_slot=logical_slot,
        )
    return ExecutionStorageSchema(policy, signals, pool_counts)


def build_lifetime_storage_schema(table: ExecutionTable) -> ExecutionStorageSchema:
    """Build a conservative offline typed-slot allocation.

    State and CDC slots are pinned. Other values may share a typed slot when
    the previous value's last use is before the next value's definition. Output
    signals remain live through the end of the tick. The result is metadata
    only; the normal executor still uses stable logical slots.
    """
    stable = build_execution_storage_schema(table)
    by_type: dict[str, list[StorageSignal]] = {}
    for signal in stable.signals.values():
        by_type.setdefault(signal.type, []).append(signal)

    local_slots: dict[str, int] = {}
    pool_counts: dict[str, int] = {}
    for type_name, signals in by_type.items():
        pinned = [signal for signal in signals if signal.role in {"state", "cdc"}]
        movable = [signal for signal in signals if signal not in pinned]
        next_slot = len(pinned)
        assignments = {signal.name: index for index, signal in enumerate(pinned)}
        active: list[tuple[int, int]] = []
        free: list[int] = []
        for signal in sorted(movable, key=lambda item: (item.first_use is None,
                                                          item.first_use or 0,
                                                          item.logical_slot)):
            first = signal.first_use if signal.first_use is not None else 0
            still_active = []
            for end, slot in active:
                if end < first:
                    free.append(slot)
                else:
                    still_active.append((end, slot))
            active = still_active
            slot = min(free) if free else next_slot
            if slot in free:
                free.remove(slot)
            else:
                next_slot += 1
            end = len(table.instructions) if signal.role == "output" else (signal.last_use or first)
            assignments[signal.name] = slot
            active.append((end, slot))
        for name, slot in assignments.items():
            local_slots[name] = slot
        pool_counts[type_name] = max(assignments.values(), default=-1) + 1

    offsets: dict[str, int] = {}
    offset = 0
    for type_name in sorted(pool_counts):
        offsets[type_name] = offset
        offset += pool_counts[type_name]
    signals = {
        name: replace(signal, physical_slot=offsets[signal.type] + local_slots[name])
        for name, signal in stable.signals.items()
    }
    return ExecutionStorageSchema("lifetime_reuse", signals, pool_counts)
