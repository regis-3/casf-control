"""Encode one typed execution table for the C runtime."""

from __future__ import annotations

from pathlib import Path
from struct import calcsize, pack
from typing import Any

from ..graph.export import operator_config
from ..models.execution import DomainTiming, ExecutionTable
from ..models.ports import PortType, SignalValue, StructType, initial_value, validate_value
from ..runtime.nodes import Pipeline
from ..numeric import finite_f32
from ..graph.planning import compile_pipeline

_CDC_MODES = {"zoh": 0, "unit_delay": 1, "fifo": 2, "pulse": 3}


_SCALAR_TYPES = {"f32": (1, "f"), "f64": (2, "d"), "i32": (3, "i"),
                 "u32": (4, "I"), "bool": (5, "B")}
_MAX_STRUCT_FIELDS = 10
_MAX_STRUCT_BYTES = 24


def _type_id(dtype: PortType) -> int:
    if isinstance(dtype, StructType):
        if len(dtype.fields) > _MAX_STRUCT_FIELDS:
            raise ValueError(f"C type {dtype.name} exceeds {_MAX_STRUCT_FIELDS} fields")
        if calcsize("<" + "".join(_SCALAR_TYPES[kind][1] for _, kind in dtype.fields)) > _MAX_STRUCT_BYTES:
            raise ValueError(f"C type {dtype.name} exceeds {_MAX_STRUCT_BYTES} bytes")
        return 0x80000000 | sum(_SCALAR_TYPES[kind][0] << (3 * i)
                                for i, (_, kind) in enumerate(dtype.fields))
    if dtype not in _SCALAR_TYPES:
        raise ValueError(f"Unsupported C port type {dtype!r}")
    return _SCALAR_TYPES[dtype][0]


def encode_sample(dtype: PortType, sample: SignalValue) -> bytes:
    """Encode a typed sample as little-endian bytes in declared field order."""
    _type_id(dtype)
    value = validate_value(sample, dtype, str(dtype))
    if isinstance(dtype, StructType):
        assert isinstance(value, dict)
        return b"".join(pack("<" + _SCALAR_TYPES[kind][1], value[field]) for field, kind in dtype.fields)
    return pack("<" + _SCALAR_TYPES[dtype][1], value)


def _sample(dtype: PortType, value: SignalValue | None) -> bytes:
    return pack("<I", _type_id(dtype)) + encode_sample(dtype, initial_value(dtype) if value is None else value)


def _name(value: str) -> bytes:
    if not value or "\x00" in value:
        raise ValueError("Node schema names must be nonempty and cannot contain NUL")
    return value.encode("utf-8") + b"\0"


def _optional_name(value: str | None) -> bytes:
    return _name(value) if value else b"\0"


def _values(fields: dict[str, Any]) -> bytes:
    payload = b"".join(_name(name) + pack("<f", finite_f32(value, name))
                       for name, value in fields.items())
    if len(payload) > 65535:
        raise ValueError("Node schema field data exceeds 65535 bytes")
    return pack("<H", len(payload)) + payload


def _block(payload: bytes | bytearray) -> bytes:
    if len(payload) > 65535:
        raise ValueError("Node schema block exceeds 65535 bytes")
    return pack("<H", len(payload)) + payload


def _domain(name: str | None, spec: dict[str, Any], *, local: bool) -> bytes:
    DomainTiming.from_config(spec, name)
    fields = ("dt", "min_dt", "max_dt")
    flags = sum(1 << i for i, field in enumerate(fields) if field in spec)
    values = [finite_f32(spec.get(field, 0.0), field) for field in fields]
    flags |= 8 if local else 0
    return _optional_name(name) + _optional_name(spec.get("mode")) + pack("<B3f", flags, *values)


def _boundary(plan: ExecutionTable, domains: dict[str | None, int],
                     inputs: dict[str, int], outputs: dict[str, int]) -> bytes:
    data = bytearray()
    for entry in plan.boundary_cdc:
        outbound = entry.direction == "output"
        port = (outputs if outbound else inputs)[entry.port]
        config = entry.config
        capacity = (config.capacity or 8) if config.type == "fifo" else 0
        if capacity > 2**32 - 1:
            raise ValueError(f"Unsupported boundary CDC for {entry.port}")
        data += pack("<BHHHBI", outbound, port, domains[entry.producer_domain],
                     domains[entry.consumer_domain], _CDC_MODES[config.type], capacity)
        data += _sample(entry.dtype, config.init)
        data += _name(entry.source) + _name(entry.destination)
    return bytes(data)


def _execution_table(plan: ExecutionTable) -> bytes:
    model = plan.root
    domains = dict.fromkeys((*(plan.domains or (None,)), *model.domains))
    for entry in plan.boundary_cdc:
        domains.setdefault(entry.producer_domain)
        domains.setdefault(entry.consumer_domain)
    domain_ids = {name: index for index, name in enumerate(domains)}
    inputs = {name: index for index, name in enumerate(model.input_ports)}
    outputs = {name: index for index, name in enumerate(model.output_ports)}
    counts = (len(domains), len(inputs), len(outputs), len(plan.calls),
              len(plan.names), len(plan.routes))
    if max(counts) > 65535:
        raise ValueError("Execution table index exceeds 65535")

    domain_data = bytearray()
    instructions = bytearray()
    for name in domains:
        schedule = plan.domain_steps.get(name)
        rows = plan.node_calls(name) if schedule is not None else ()
        domain_data += _domain(name, plan.domain_configs.get(name, {}),
                               local=schedule is not None)
        domain_data += pack("<H", len(rows))
        for row in rows:
            node = row.node
            if not node.type_name or len(row.inputs) not in (1, 2, 3) or len(row.outputs) != 1:
                raise ValueError(f"No C implementation for {row.path} ({node.type_name})")
            params, state = operator_config(node)
            instructions += _name(row.path) + _name(node.type_name)
            instructions += pack("<B", len(row.inputs))
            instructions += b"".join(pack("<H", slot) for slot in (*row.inputs, *row.outputs))
            instructions += _values(params) + _values(state)

    channels = bytearray()
    for route in plan.routes:
        config = route.config
        capacity = (config.capacity or 8) if config.type == "fifo" else 0
        if capacity > 2**32 - 1:
            raise ValueError(f"FIFO capacity exceeds the C range for {route.id}")
        channels += _name(route.link_id)
        channels += pack("<B4HI", _CDC_MODES[config.type], plan.signal_slots[route.source],
                         plan.signal_slots[route.destination],
                         65535 if route.input_port is not None else domain_ids[route.producer],
                         domain_ids[route.consumer], capacity)
        channels += _sample(plan.signal_types[route.destination], config.init)

    boundary = _boundary(plan, domain_ids, inputs, outputs)
    output_slots = b"".join(_name(name) + pack("<H", plan.signal_slots[plan.outputs[name]])
                            for name in outputs)
    names = b"".join(_name(name) + pack("<I", _type_id(plan.signal_types[name])) for name in plan.names)
    return (b"CSN\x06" + _name(model.id) + _optional_name(model.unit) + pack("<6H", *counts) +
            _block(domain_data) + _block(boundary) + _block(output_slots) + _block(names) +
            _block(channels) + instructions)


def export_node_schema(model: Pipeline, path: str | Path) -> Path:
    """Write the typed execution table for the C runtime."""
    payload = _execution_table(compile_pipeline(model))
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    return output
