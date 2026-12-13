from __future__ import annotations

from dataclasses import dataclass, field
import math
import struct
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from .cdc import CdcChannel, FifoChannel, PulseChannel, UnitDelayChannel, ZohChannel, create_cdc
from .flat_executor import execute_flat_domain
from ..model.schema import Domain
from ..model.parameters import finite_f32, validate_operator_config

PoolStepFn = Callable[[float, List[float], List[int], List[int], List[int], List[int]], None]


@dataclass(frozen=True)
class ExecutableRow:
    """One immutable operator and its slot addresses in a compiled plan."""

    op_idx: int
    op_type: str
    path: str
    domain: str
    unit: str
    step_fn: PoolStepFn
    in_slots: Tuple[int, ...]
    out_slots: Tuple[int, ...]
    cfg_slots: Tuple[int, ...]
    state_slots: Tuple[int, ...]

    def __post_init__(self) -> None:
        for name in ("in_slots", "out_slots", "cfg_slots", "state_slots"):
            object.__setattr__(self, name, tuple(getattr(self, name)))


@dataclass
class Index:
    """Mutable domain index used only while the compiler builds a plan."""

    name: str
    spec: Optional[Domain] = None
    row_indices: List[int] = field(default_factory=list)
    in_ports: Dict[str, int] = field(default_factory=dict)
    out_ports: Dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class CompiledIndex:
    name: str
    spec: Optional[Domain]
    row_indices: Tuple[int, ...]
    in_ports: Mapping[str, int]
    out_ports: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "row_indices", tuple(self.row_indices))
        object.__setattr__(self, "in_ports", MappingProxyType(dict(self.in_ports)))
        object.__setattr__(self, "out_ports", MappingProxyType(dict(self.out_ports)))

    @classmethod
    def freeze(cls, index: Index) -> CompiledIndex:
        return cls(index.name, index.spec, tuple(index.row_indices),
                   MappingProxyType(dict(index.in_ports)), MappingProxyType(dict(index.out_ports)))


@dataclass
class CdcLink:
    """Compiler intermediate; its mutable channel is consumed when the plan is built."""

    src_slot: int
    dst_slot: int
    producer_domain: str
    consumer_domain: str
    channel: CdcChannel


@dataclass(frozen=True)
class CompiledCdcLink:
    src_slot: int
    dst_slot: int
    producer_domain: str
    consumer_domain: str
    mode: str
    init: float
    capacity: int = 0

    @classmethod
    def freeze(cls, link: CdcLink) -> CompiledCdcLink:
        channel = link.channel
        if isinstance(channel, ZohChannel):
            mode, capacity = "zoh", 0
        elif isinstance(channel, UnitDelayChannel):
            mode, capacity = "unit_delay", 0
        elif isinstance(channel, FifoChannel):
            mode, capacity = "fifo", channel.capacity
        elif isinstance(channel, PulseChannel):
            mode, capacity = "pulse", 0
        else:
            raise ValueError(f"CDC channel has no compiled representation: {type(channel).__name__}")
        return cls(link.src_slot, link.dst_slot, link.producer_domain,
                   link.consumer_domain, mode, channel.init, capacity)

    def new_channel(self) -> CdcChannel:
        return create_cdc({"type": self.mode, "init": self.init, "capacity": self.capacity})


@dataclass(frozen=True)
class BoundaryCdcLink:
    """CDC transport that a sliced plan requires its external adapter to provide."""

    direction: str
    port: str
    source: str
    destination: str
    producer_domain: str
    consumer_domain: str
    mode: str
    init: float
    capacity: int = 0


@dataclass(frozen=True)
class CompiledPlan:
    """Immutable topology, operator table, initial values, and CDC descriptions."""

    schema_id: str
    unit: str
    pool_size: int
    slot_names: Mapping[str, int]
    cfg_slot_names: Mapping[str, int]
    state_slot_names: Mapping[str, int]
    init_values: Mapping[int, float]
    table: Tuple[ExecutableRow, ...]
    indices: Mapping[str, CompiledIndex]
    top_out_ports: Mapping[str, int]
    cdc_links: Tuple[CompiledCdcLink, ...]
    boundary_cdc: Tuple[BoundaryCdcLink, ...] = ()

    def __post_init__(self) -> None:
        for name in ("slot_names", "cfg_slot_names", "state_slot_names", "init_values", "top_out_ports"):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
        object.__setattr__(self, "table", tuple(self.table))
        object.__setattr__(self, "indices", MappingProxyType(dict(self.indices)))
        object.__setattr__(self, "cdc_links", tuple(self.cdc_links))
        object.__setattr__(self, "boundary_cdc", tuple(self.boundary_cdc))

    @classmethod
    def build(
        cls, schema_id: str, unit: str, pool_size: int,
        slot_names: Mapping[str, int], cfg_slot_names: Mapping[str, int],
        state_slot_names: Mapping[str, int], init_values: Mapping[int, float],
        table: List[ExecutableRow], indices: Mapping[str, Index],
        top_out_ports: Mapping[str, int], cdc_links: List[CdcLink],
        boundary_cdc: Tuple[BoundaryCdcLink, ...] = (),
    ) -> CompiledPlan:
        return cls(
            schema_id, unit, pool_size,
            slot_names, cfg_slot_names, state_slot_names, init_values,
            tuple(table), {name: CompiledIndex.freeze(index) for name, index in indices.items()},
            top_out_ports, tuple(CompiledCdcLink.freeze(link) for link in cdc_links), boundary_cdc,
        )

    def resolve_slot(self, signal_path: str) -> int:
        for mapping in (self.slot_names, self.state_slot_names, self.cfg_slot_names):
            if signal_path in mapping:
                return mapping[signal_path]
        out_alias = f"{signal_path}.out"
        if out_alias in self.slot_names:
            return self.slot_names[out_alias]
        raise KeyError(f"Unknown signal path '{signal_path}'.")

    def export_c(self, directory: str | Path, symbol: str = "cs_model") -> Tuple[Path, Path]:
        """Generate static C from the plan without creating an execution state."""
        from ..compiler.c_exporter import export_pipeline_c

        return export_pipeline_c(self, directory, symbol)

    def cdc_static_layout(self) -> Dict[str, Any]:
        """Export fixed C array sizes and descriptors, without runtime channels."""
        domains = {name: number for number, name in enumerate(self.indices)}
        modes = {"zoh": 0, "unit_delay": 1, "fifo": 2, "pulse": 3}
        descriptors: List[Dict[str, Any]] = []
        fifo_size = 0
        for link in self.cdc_links:
            if link.producer_domain not in domains or link.consumer_domain not in domains:
                raise ValueError("CDC link refers to a domain without an execution index")
            if not math.isfinite(link.init):
                raise ValueError("CDC init must be finite for C float")
            try:
                struct.pack("f", link.init)
            except OverflowError as exc:
                raise ValueError("CDC init does not fit C float") from exc
            descriptors.append({
                "mode": modes[link.mode], "src_slot": link.src_slot, "dst_slot": link.dst_slot,
                "producer_domain": domains[link.producer_domain],
                "consumer_domain": domains[link.consumer_domain],
                "fifo_offset": fifo_size, "fifo_capacity": link.capacity, "init": link.init,
            })
            fifo_size += link.capacity
        return {
            "version": 1, "pool_size": self.pool_size, "domain_count": len(domains),
            "domains": domains, "channel_count": len(descriptors),
            "fifo_size": fifo_size, "channels": descriptors,
        }


@dataclass
class ExecutionState:
    """All values that change as a compiled plan runs."""

    pool: List[float]
    channels: List[CdcChannel]
    enabled: bool = True

    @classmethod
    def for_plan(cls, plan: CompiledPlan) -> ExecutionState:
        pool = [plan.init_values.get(slot, 0.0) for slot in range(plan.pool_size)]
        return cls(pool, [link.new_channel() for link in plan.cdc_links])


class Pipeline:
    """Execute one immutable plan with one independent mutable state."""

    def __init__(self, plan: CompiledPlan) -> None:
        self.plan = plan
        self.state = ExecutionState.for_plan(plan)

    @property
    def schema_id(self) -> str:
        return self.plan.schema_id

    @property
    def unit(self) -> str:
        return self.plan.unit

    @property
    def table(self) -> Tuple[ExecutableRow, ...]:
        return self.plan.table

    @property
    def indices(self) -> Mapping[str, CompiledIndex]:
        return self.plan.indices

    @property
    def enabled(self) -> bool:
        return self.state.enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self.state.enabled = bool(value)

    @property
    def index_names(self) -> List[str]:
        return list(self.plan.indices)

    def resolve_slot(self, signal_path: str) -> int:
        return self.plan.resolve_slot(signal_path)

    def probe(self, signal_path: str) -> float:
        return self.state.pool[self.resolve_slot(signal_path)]

    def cdc_static_layout(self) -> Dict[str, Any]:
        return self.plan.cdc_static_layout()

    def export_c(self, directory: str | Path, symbol: str = "cs_model") -> Tuple[Path, Path]:
        return self.plan.export_c(directory, symbol)

    def reset(self) -> None:
        pool = self.state.pool
        cfg_slots = set(self.plan.cfg_slot_names.values())
        for slot in range(len(pool)):
            if slot not in cfg_slots:
                pool[slot] = self.plan.init_values.get(slot, 0.0)
        for channel in self.state.channels:
            channel.reset()

    def snapshot(self) -> Dict[str, Any]:
        return {"pool": list(self.state.pool),
                "channels": [channel.snapshot() for channel in self.state.channels]}

    def restore(self, snapshot: Dict[str, Any]) -> None:
        pool = snapshot["pool"]
        channels = snapshot["channels"]
        if len(pool) != len(self.state.pool) or len(channels) != len(self.state.channels):
            raise ValueError("Snapshot pool or channel count mismatch")
        self._validate_config_pool(pool, set(self.plan.cfg_slot_names.values()))
        restored_pool = [float(value) for value in pool]
        self.state.pool[:] = restored_pool
        for channel, channel_state in zip(self.state.channels, channels):
            channel.restore(channel_state)

    def get_config(self) -> Dict[str, float]:
        return {path: self.state.pool[slot] for path, slot in self.plan.cfg_slot_names.items()}

    def _validate_config_pool(self, pool: List[Any], changed_slots: set[int]) -> None:
        slot_names = {slot: path for path, slot in self.plan.cfg_slot_names.items()}
        for row in self.plan.table:
            if not changed_slots.intersection(row.cfg_slots):
                continue
            cfg = {slot_names[slot].rsplit(".", 1)[1]:
                   finite_f32(pool[slot], slot_names[slot]) for slot in row.cfg_slots}
            validate_operator_config(row.path, row.op_type, cfg)

    def apply_config(self, config: Dict[str, Any]) -> int:
        if not isinstance(config, dict):
            raise ValueError("Configuration must be a mapping of parameter paths to numbers")
        candidate = list(self.state.pool)
        changed_slots: set[int] = set()
        for path, val in config.items():
            if path not in self.plan.cfg_slot_names:
                raise ValueError(f"Unknown configuration parameter {path!r}")
            slot = self.plan.cfg_slot_names[path]
            candidate[slot] = finite_f32(val, path)
            changed_slots.add(slot)
        self._validate_config_pool(candidate, changed_slots)
        for slot in changed_slots:
            self.state.pool[slot] = candidate[slot]
        return len(changed_slots)

    def _zero_outputs(self) -> None:
        output_slots = set(self.plan.top_out_ports.values())
        for domain in self.plan.indices.values():
            output_slots.update(domain.out_ports.values())
        for slot in output_slots:
            self.state.pool[slot] = 0.0

    def step(
        self, dt: Optional[float] = None, index: Optional[str] = None,
        inputs: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        plan, state = self.plan, self.state
        pool = state.pool
        if index is None:
            if len(plan.indices) != 1:
                raise ValueError(f"Specify index explicitly from: {list(plan.indices)}")
            index = next(iter(plan.indices))
        idx = plan.indices[index]
        if dt is not None:
            try:
                finite_f32(dt, "dt")
            except ValueError:
                self._zero_outputs()
                raise
        safe_dt = idx.spec.clamp_dt(dt) if idx.spec is not None else (float(dt) if dt is not None else 0.0)

        validated_inputs: Dict[int, float] = {}
        if inputs:
            for port_name, val in inputs.items():
                if port_name in idx.in_ports:
                    try:
                        num = finite_f32(val, f"Input {port_name!r}")
                    except ValueError:
                        self._zero_outputs()
                        raise
                    validated_inputs[idx.in_ports[port_name]] = num

        if state.enabled:
            previous_pool = pool.copy()
            previous_channels = [channel.snapshot() for channel in state.channels]
            try:
                for slot, value in validated_inputs.items():
                    pool[slot] = value
                execute_flat_domain(pool, plan.table, idx.row_indices, plan.cdc_links,
                                    state.channels, index, safe_dt, {})
                for slot in idx.out_ports.values():
                    finite_f32(pool[slot], f"Output of domain {index} at slot {slot}")
            except Exception:
                pool[:] = previous_pool
                for channel, snapshot in zip(state.channels, previous_channels):
                    channel.restore(snapshot)
                self._zero_outputs()
                raise
        else:
            for slot, value in validated_inputs.items():
                pool[slot] = value
            self._zero_outputs()

        return {name: pool[slot] for name, slot in idx.out_ports.items()}
