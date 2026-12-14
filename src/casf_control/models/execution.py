"""Data records for compiled instructions, signal dependencies, and domain timing."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from ..runtime.nodes import Node, Pipeline
from ..numeric import F32_MAX, as_f32, f32, finite_f32
from ..operators import UnitDelay
from .resolved_pipeline import ResolvedPipeline, _Call, _Route
from .ports import PortType, StructType
from .schema import BoundaryCdc


@dataclass(frozen=True)
class Instruction:
    """A node action with numeric signal slots."""

    path: str
    node: Node
    inputs: tuple[int, ...]
    outputs: tuple[int, ...]
    domain: str | None = None
    kind: Literal["node", "delay_read", "delay_store"] = "node"


@dataclass(frozen=True)
class CdcInstruction:
    """A channel action bound to its route and signal slot."""

    kind: Literal["cdc_advance", "cdc_read", "cdc_write"]
    route: _Route
    slot: int


@dataclass(frozen=True)
class _DomainStep:
    """Indices into the instruction table, in execution order."""

    rows: tuple[int, ...]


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

    resolved_pipeline: ResolvedPipeline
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
    instructions: tuple[Instruction | CdcInstruction, ...]
    domain_steps: dict[str | None, _DomainStep]

    def node_calls(self, domain: str | None) -> tuple[Instruction, ...]:
        """Return one bound call per node for formats that encode nodes separately."""
        rows = (self.instructions[index] for index in self.domain_steps[domain].rows)
        return tuple(row for row in rows if isinstance(row, Instruction) and row.kind != "delay_read")

    @property
    def resolved_pipeline(self) -> ResolvedPipeline:
        return self.dag.resolved_pipeline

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
        return self.resolved_pipeline.root

    @property
    def struct_types(self) -> dict[str, StructType]:
        return self.resolved_pipeline.struct_types

    @property
    def boundary_cdc(self) -> tuple[BoundaryCdc, ...]:
        return self.resolved_pipeline.boundary_cdc

    @property
    def domain_configs(self) -> dict[str | None, dict[str, Any]]:
        return self.resolved_pipeline.domain_configs

    @property
    def signal_types(self) -> dict[str, PortType]:
        return self.resolved_pipeline.signal_types

    @property
    def consumers(self) -> dict[str, list[_Call]]:
        return self.resolved_pipeline.consumers

    @property
    def routes(self) -> list[_Route]:
        return self.resolved_pipeline.routes

    @property
    def outputs(self) -> dict[str, str]:
        return self.resolved_pipeline.outputs
