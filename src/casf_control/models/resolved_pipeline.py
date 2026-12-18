"""Records for the checked, named view of a pipeline.

This layer is between authored ``Pipeline`` links and numeric execution slots.
It retains node paths and signal names so diagnostics and the planner can
explain where each connection came from.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..runtime.nodes import Node, Pipeline
from .ports import PortType, StructType
from .schema import BoundaryCdc, CdcSpec, LinkBoundary


@dataclass(frozen=True)
class _Call:
    """One leaf-node invocation with names instead of numeric slot indices."""
    path: str
    node: Node
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    domain: str | None
    unit: str | None = None


@dataclass(frozen=True)
class _Route:
    """One CDC link after producer and consumer domains have been resolved."""
    id: str
    link_id: str
    channel_id: str
    source: str
    destination: str
    config: CdcSpec
    producer: str | None
    consumer: str | None
    source_endpoint: str
    destination_endpoint: str

    @property
    def input_port(self) -> str | None:
        if self.source.startswith("in."):
            return self.source[3:]
        return None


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
    boundary: LinkBoundary | None = None


@dataclass(frozen=True)
class ResolvedPipeline:
    """Checked topology consumed by diagnostics, planning, and partitioning.

    Signals and calls are still named here. ``graph.planning`` lowers them to
    slots; the runtime should not repeat endpoint resolution on every tick.
    """

    root: Pipeline
    nodes: dict[str, Node]
    links: tuple[ResolvedLink, ...]
    struct_types: dict[str, StructType]
    boundary_cdc: tuple[BoundaryCdc, ...]
    domain_configs: dict[str | None, dict[str, Any]]
    signal_units: dict[str, str]
    signal_types: dict[str, PortType]
    calls: tuple[_Call, ...]
    calls_by_domain: dict[str | None, tuple[_Call, ...]]
    producer_domains: dict[str, str | None]
    consumers: dict[str, list[_Call]]
    routes: list[_Route]
    outputs: dict[str, str]
    resolution_error: str | None = None
