"""Data passed to the templates for C tables and static storage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..models.ports import PortType, SignalValue


@dataclass(frozen=True)
class SlotGroup:
    offset: int
    count: int


@dataclass(frozen=True)
class CNodeType:
    struct: str
    descriptor: str
    param_prefix: str = ""
    sample_type: PortType | None = "f32"
    input_types: tuple[PortType, ...] | None = None
    output_type: PortType | None = None
    expression: bool = False


@dataclass(frozen=True)
class CNode:
    name: str
    type: CNodeType
    wire_type: str
    expression_program: Any = None


@dataclass(frozen=True)
class InitialValue:
    target: str
    initial: float
    nonnegative: bool = False
    name: str | None = None


@dataclass(frozen=True)
class OperatorRow:
    path: str
    node: CNode
    inputs: tuple[int, ...]
    output: int
    input_offset: int = 0


@dataclass(frozen=True)
class NodeOidAddress:
    path: str
    components: tuple[int, ...]


@dataclass(frozen=True)
class DomainRow:
    name: str
    rows: SlotGroup
    tick_rows: SlotGroup
    default_dt: float | None
    min_dt: float
    max_dt: float


@dataclass(frozen=True)
class ChannelRow:
    link_id: str
    mode: str
    src_slot: int
    dst_slot: int
    from_domain: int
    to_domain: int
    fifo_offset: int
    fifo_capacity: int
    init: SignalValue
    dtype: PortType


@dataclass(frozen=True)
class TickRow:
    kind: str
    index: int


@dataclass(frozen=True)
class CLayout:
    rows: list[OperatorRow]
    instruction_inputs: tuple[int, ...]
    domain_rows: list[int]
    tick_rows: list[TickRow]
    domains: list[DomainRow]
    config: dict[str, InitialValue]
    node_initial_state: list[InitialValue]
    inputs: dict[str, int]
    outputs: dict[str, int]
    channels: list[ChannelRow]
    fifo_size: int
    signal_names: tuple[str, ...]
    slot_types: tuple[PortType, ...]
    node_oids: list[NodeOidRow]
    scalar_only: bool
