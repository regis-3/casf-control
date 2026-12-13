"""Resolved topology shared by diagnostics and execution planning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..nodes import Node, Pipeline
from .ports import PortType, StructType
from .schema import BoundaryCdc, CdcSpec


@dataclass(frozen=True)
class _Call:
    path: str
    node: Node
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    domain: str | None
    unit: str | None = None


@dataclass(frozen=True)
class _Route:
    id: str
    channel_id: str
    source: str
    destination: str
    config: CdcSpec
    producer: str | None
    consumer: str | None
    source_endpoint: str
    destination_endpoint: str


@dataclass(frozen=True)
class ResolvedLink:
    """One declared link, with signal names for ports used by the model."""

    id: str
    source_endpoint: str
    destination_endpoint: str
    cdc: CdcSpec | None
    channel_id: str | None
    source_signal: str | None
    destination_signal: str | None


@dataclass(frozen=True)
class PipelineSignalGraph:
    """Named signal connections and CDC routes for a built Pipeline."""

    root: Pipeline
    nodes: dict[str, Node]
    links: tuple[ResolvedLink, ...]
    struct_types: dict[str, StructType]
    boundary_cdc: tuple[BoundaryCdc, ...]
    domain_configs: dict[str | None, dict[str, Any]]
    signal_types: dict[str, PortType]
    calls: tuple[_Call, ...]
    consumers: dict[str, list[_Call]]
    routes: list[_Route]
    outputs: dict[str, str]
    resolution_error: str | None = None


ResolvedGraph = PipelineSignalGraph
