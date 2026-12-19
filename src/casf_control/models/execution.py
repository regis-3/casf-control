"""Backend-neutral records between graph planning and execution backends.

The planner produces these records; Python consumes them directly and the C
compiler maps the same actions and slots to static tables or a binary schema.
"""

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
    """One node action bound to flat signal slots.

    ``kind`` distinguishes an ordinary call from the separate read/store rows
    used by ``UnitDelay``. The node reference carries behavior; slot numbers
    carry the data path.
    """

    path: str
    node: Node
    inputs: tuple[int, ...]
    outputs: tuple[int, ...]
    domain: str | None = None
    kind: Literal["node", "delay_read", "delay_store"] = "node"


@dataclass(frozen=True)
class CdcInstruction:
    """One CDC phase action: advance, read, or write a channel route."""

    kind: Literal["cdc_advance", "cdc_read", "cdc_write"]
    route: _Route
    slot: int


@dataclass(frozen=True)
class _DomainStep:
    """Indices into the instruction table, in execution order."""

    rows: tuple[int, ...]


@dataclass(frozen=True)
class TickDependencies:
    """Named inputs grouped by availability at the start of a domain tick.

    ``same_tick_outputs`` impose topological ordering. Model inputs, CDC reads,
    and previous delay outputs are supplied by the caller or earlier phases.
    """

    model_inputs: tuple[str, ...]
    cdc_reads: tuple[str, ...]
    previous_outputs: tuple[str, ...]
    same_tick_outputs: tuple[str, ...]


@dataclass(frozen=True)
class DomainTiming:
    """Validated ``dt`` policy; this clamps a step but never schedules it."""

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
    """Resolved topology plus the named dependency order for one model."""

    resolved_pipeline: ResolvedPipeline
    calls: tuple[_Call, ...]
    dependencies: dict[str, TickDependencies]
    delay_nodes: dict[str, UnitDelay]
    domains: tuple[str | None, ...]
    timing: dict[str | None, DomainTiming]


@dataclass(frozen=True)
class ExecutionTable:
    """Backend-neutral executable plan shared by Python and C exporters.

    ``signal_slots`` maps semantic signal names to value-array positions.
    ``domain_steps`` maps a domain to row indices in ``instructions``; rows
    and slots are different index spaces.
    """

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
