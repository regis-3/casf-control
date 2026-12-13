"""Data records for compiled instructions, signal dependencies, and domain timing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from ..nodes import Node, Pipeline
from ..numeric import F32_MAX, as_f32, f32, finite_f32
from ..operators import UnitDelay
from .graph import PipelineSignalGraph, _Call, _Route
from .ports import PortType, StructType
from .schema import BoundaryCdc


@dataclass(frozen=True)
class Instruction:
    """A bound leaf call with numeric signal slots."""

    path: str
    node: Node
    inputs: tuple[int, ...]
    outputs: tuple[int, ...]
    domain: str | None = None


@dataclass(frozen=True)
class _DomainStep:
    """Slot bindings for the phases of a domain tick."""

    incoming: tuple[tuple[_Route, int], ...]
    previous_outputs: tuple[tuple[UnitDelay, int, str], ...]
    rows: tuple[int, ...]
    outgoing: tuple[tuple[_Route, int], ...]


@dataclass(frozen=True)
class TickDependencies:
    """Named input sources for one instruction, grouped by when they are available."""

    model_inputs: tuple[str, ...]
    cdc_reads: tuple[str, ...]
    previous_outputs: tuple[str, ...]
    same_tick_outputs: tuple[str, ...]


@dataclass(frozen=True)
class DomainTiming:
    default_dt: float | None
    min_dt: float
    max_dt: float

    @classmethod
    def from_config(cls, config: Mapping[str, object], name: str | None) -> DomainTiming:
        label = name or "default"
        low = finite_f32(config.get("min_dt", 0.0), f"{label} min_dt")
        high = finite_f32(config.get("max_dt", F32_MAX), f"{label} max_dt")
        default = finite_f32(config["dt"], f"{label} dt") if "dt" in config else None
        if low < 0.0 or high < low or (default is not None and not low <= default <= high):
            raise ValueError(f"Invalid dt bounds for domain {label!r}")
        return cls(f32(default) if default is not None else None, f32(low), f32(high))

    def resolve(self, dt: float | None) -> float:
        value = (self.default_dt or 0.0) if dt is None else as_f32(dt, "dt")
        if value < 0.0:
            raise ValueError("dt must be nonnegative")
        return min(self.max_dt, max(self.min_dt, value))


@dataclass(frozen=True)
class TickDag:
    """Named current-tick dependencies and their deterministic evaluation order."""

    graph: PipelineSignalGraph
    calls: tuple[_Call, ...]
    dependencies: dict[str, TickDependencies]
    delay_nodes: dict[str, UnitDelay]
    domains: tuple[str | None, ...]
    timing: dict[str | None, DomainTiming]


@dataclass(frozen=True)
class ExecutionTable:
    """Compiled slot bindings, domain schedules, and signal metadata."""

    dag: TickDag
    names: tuple[str, ...]
    signal_slots: dict[str, int]
    instructions: tuple[Instruction, ...]
    domain_steps: dict[str | None, _DomainStep]

    @property
    def graph(self) -> PipelineSignalGraph:
        return self.dag.graph

    @property
    def calls(self) -> tuple[_Call, ...]:
        return self.dag.calls

    @property
    def domains(self) -> tuple[str | None, ...]:
        return self.dag.domains

    @property
    def timing(self) -> dict[str | None, DomainTiming]:
        return self.dag.timing

    @property
    def tick_dependencies(self) -> dict[str, TickDependencies]:
        return self.dag.dependencies

    @property
    def root(self) -> Pipeline:
        return self.graph.root

    @property
    def struct_types(self) -> dict[str, StructType]:
        return self.graph.struct_types

    @property
    def boundary_cdc(self) -> tuple[BoundaryCdc, ...]:
        return self.graph.boundary_cdc

    @property
    def domain_configs(self) -> dict[str | None, dict[str, Any]]:
        return self.graph.domain_configs

    @property
    def signal_types(self) -> dict[str, PortType]:
        return self.graph.signal_types

    @property
    def consumers(self) -> dict[str, list[_Call]]:
        return self.graph.consumers

    @property
    def routes(self) -> list[_Route]:
        return self.graph.routes

    @property
    def outputs(self) -> dict[str, str]:
        return self.graph.outputs
