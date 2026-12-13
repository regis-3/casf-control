"""Data passed to the templates for C tables and static storage."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SlotGroup:
    offset: int
    count: int


@dataclass(frozen=True)
class CNodeType:
    struct: str
    descriptor: str
    param_prefix: str = ""


@dataclass(frozen=True)
class CNode:
    name: str
    type: CNodeType


@dataclass(frozen=True)
class InitialValue:
    target: str
    initial: float
    nonnegative: bool = False


@dataclass(frozen=True)
class OperatorRow:
    path: str
    id: str
    node: CNode
    inputs: tuple[int, ...]
    output: int


@dataclass(frozen=True)
class DomainRow:
    name: str
    rows: SlotGroup
    default_dt: float | None
    min_dt: float
    max_dt: float


@dataclass(frozen=True)
class ChannelRow:
    path: str
    mode: str
    src_slot: int
    dst_slot: int
    producer_domain: int
    consumer_domain: int
    fifo_offset: int
    fifo_capacity: int
    init: float


@dataclass(frozen=True)
class CLayout:
    rows: list[OperatorRow]
    domain_rows: list[int]
    domains: list[DomainRow]
    config: list[InitialValue]
    node_initial_state: list[InitialValue]
    inputs: dict[str, int]
    outputs: dict[str, int]
    channels: list[ChannelRow]
    fifo_size: int
    signal_names: tuple[str, ...]
