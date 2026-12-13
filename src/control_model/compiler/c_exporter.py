"""Render an execution plan as static C tables and storage.

Map instructions and channels to C descriptors, then render the source and
header with Jinja. The generated entry points delegate each tick to the
portable C runtime copied alongside the model.
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from jinja2 import Environment, PackageLoader, StrictUndefined

from ..export import operator_config
from ..numeric import finite_f32
from ..operators import PID, Adder, Clamp, Gain, Integrator, Subtractor, UnitDelay
from ..planning import ExecutionPlan

_ARTIFACT_VERSION = 9
_UINT32_MAX = 2**32 - 1
_CDC_MODES = {
    "zoh": "CS_CDC_ZOH",
    "latch": "CS_CDC_ZOH",
    "unit_delay": "CS_CDC_UNIT_DELAY",
    "fifo": "CS_CDC_FIFO",
    "pulse": "CS_CDC_PULSE",
}


@dataclass(frozen=True)
class SlotGroup:
    offset: int
    count: int


@dataclass(frozen=True)
class CNodeType:
    struct: str
    descriptor: str
    param_prefix: str = ""


_NODE_TYPES = {
    PID: CNodeType("CsPid", "cs_pid_type", "params."),
    Gain: CNodeType("CsGain", "cs_gain_type"),
    Adder: CNodeType("CsNode", "cs_adder_type"),
    Clamp: CNodeType("CsClamp", "cs_clamp_type"),
    Integrator: CNodeType("CsIntegrator", "cs_integrator_type"),
    Subtractor: CNodeType("CsNode", "cs_subtractor_type"),
    UnitDelay: CNodeType("CsUnitDelay", "cs_unit_delay_type"),
}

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


def _append_group(table: list[int], entries: list[int]) -> SlotGroup:
    group = SlotGroup(offset=len(table), count=len(entries))
    table.extend(entries)
    return group


def _layout(plan: ExecutionPlan) -> CLayout:
    for name, dtype in plan.signal_types.items():
        if dtype != "f32":
            raise ValueError(f"C export requires f32 ports, got {dtype!r} at {name!r}")

    signal_slots = plan.signal_slots
    rows: list[OperatorRow] = []
    config: list[InitialValue] = []
    node_initial_state: list[InitialValue] = []
    for call in plan.instructions:
        node = call.node
        node_type = _NODE_TYPES.get(type(node))
        if node_type is None or not 1 <= len(call.inputs) <= 2 or len(call.outputs) != 1:
            raise ValueError(f"No C implementation for {call.path} ({node.type_name})")
        native = CNode(f"node_{len(rows)}", node_type)
        params, state = operator_config(node)
        for name, value in params.items():
            target = f"{native.name}.{node_type.param_prefix}{name}"
            config.append(InitialValue(target, finite_f32(value, f"{call.path}.{name}"),
                                       name in node.nonnegative_parameters))
        for name, initial_value in state.items():
            value = finite_f32(initial_value, f"{call.path}.{name} initial state")
            node_initial_state.append(InitialValue(f"{native.name}.state.{name}", value))
        rows.append(OperatorRow(call.path, node.id, native, call.inputs, call.outputs[0]))

    domain_rows: list[int] = []
    domains: list[DomainRow] = []
    domain_ids = {name: index for index, name in enumerate(plan.domains or (None,))}
    for domain in domain_ids:
        timing = plan.timing[domain]
        indices = [index for index, call in enumerate(plan.instructions) if call.domain == domain]
        domains.append(DomainRow(domain or "default", _append_group(domain_rows, indices),
                                 timing.default_dt, timing.min_dt, timing.max_dt))

    channels: list[ChannelRow] = []
    fifo_size = 0
    for route in plan.routes:
        spec = route.config
        capacity = (spec.capacity or 8) if spec.type == "fifo" else 0
        if fifo_size + capacity > _UINT32_MAX:
            raise ValueError("CDC FIFO storage exceeds the C slot range")
        channels.append(ChannelRow(
            path=route.id,
            mode=_CDC_MODES[spec.type],
            src_slot=signal_slots[route.source],
            dst_slot=signal_slots[route.destination],
            producer_domain=domain_ids[route.producer],
            consumer_domain=domain_ids[route.consumer],
            fifo_offset=fifo_size,
            fifo_capacity=capacity,
            init=finite_f32(0.0 if spec.init is None else spec.init, route.id),
        ))
        fifo_size += capacity
    return CLayout(
        rows=rows, domain_rows=domain_rows, domains=domains,
        config=config, node_initial_state=node_initial_state,
        inputs={port: signal_slots[f"in.{port}"] for port in plan.root.input_ports},
        outputs={port: signal_slots[signal] for port, signal in plan.outputs.items()},
        channels=channels, fifo_size=fifo_size, signal_names=plan.names,
    )


def _constants(layout: CLayout) -> dict[str, int]:
    constants: dict[str, int] = {"CDC_COUNT": len(layout.channels)}
    groups = (
        ("DOMAIN", [(domain.name, index) for index, domain in enumerate(layout.domains)]),
        ("IN", layout.inputs.items()),
        ("OUT", layout.outputs.items()),
    )
    for prefix, entries in groups:
        for name, value in entries:
            label = re.sub(r"[^A-Za-z0-9_]", "_", name).upper()
            key = f"{prefix}_{label}"
            if key in constants:
                raise ValueError(f"Duplicate generated C constant {key!r}")
            constants[key] = value
    return constants


def _c_float(value: float) -> str:
    rounded = struct.unpack("f", struct.pack("f", value))[0]
    return rounded.hex() + "f"


def _comment(text: str) -> str:
    return " ".join(text.split()).replace("*/", "* /")


def _c_string(value: str) -> str:
    return '"' + "".join(chr(byte) if 32 <= byte <= 126 and byte not in b'"\\?'
                         else f"\\{byte:03o}" for byte in value.encode("utf-8")) + '"'


def export_c(plan: ExecutionPlan, directory: str | Path, symbol: str = "cs_model") -> tuple[Path, Path]:
    """Write model C tables and the portable runtime needed to compile them."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", symbol) or symbol.lower() in {"cs", "cs_pipeline"}:
        raise ValueError("Expected a C identifier distinct from the shared runtime")
    layout = _layout(plan)
    context = {
        "symbol": symbol, "prefix": symbol.upper(), "layout": layout,
        "constants": _constants(layout), "artifact_version": _ARTIFACT_VERSION,
    }
    env = Environment(loader=PackageLoader("control_model.compiler", "templates"),
                      undefined=StrictUndefined, autoescape=False,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.filters.update(c_float=_c_float, c_comment=_comment, c_string=_c_string)
    header = env.get_template("pipeline.h.j2").render(context)
    source = env.get_template("pipeline.c.j2").render(context)

    output = Path(directory)
    runtime = output / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    for resource in files("control_model.compiler").joinpath("runtime").iterdir():
        if resource.name.endswith((".c", ".h")):
            (runtime / resource.name).write_bytes(resource.read_bytes())
    header_path = output / f"{symbol}_pipeline.h"
    source_path = output / f"{symbol}_pipeline.c"
    header_path.write_text(header, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")
    return header_path, source_path
