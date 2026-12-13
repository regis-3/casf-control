"""Encode model data for the versioned C schema loaders.

Version 1 carries a unary tree, version 2 a scalar graph, and version 3 a
TemperatureSample graph. Version 4 carries the scalar execution table with
domains and CDC routes. The receiver supplies the node objects and storage.
"""

from __future__ import annotations

from pathlib import Path
from struct import pack
from typing import Any

from ..export import operator_config
from ..models.execution import DomainTiming, ExecutionTable
from ..models.ports import Signal, StructType, initial_value, validate_value
from ..nodes import Node, Pipeline
from ..numeric import finite_f32
from ..operators import PID, Adder, Clamp, Gain, Integrator, Subtractor, UnitDelay
from ..planning import compile_pipeline

_CDC_MODES = {"zoh": 0, "latch": 0, "unit_delay": 1, "fifo": 2, "pulse": 3}
_TEMPERATURE_SAMPLE = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


def encode_temperature_sample(sample: Signal) -> bytes:
    """Encode one TemperatureSample SPI payload as little-endian f32 and one bool byte."""
    fields = validate_value(sample, _TEMPERATURE_SAMPLE, "TemperatureSample")
    assert isinstance(fields, dict)
    return pack("<fB", fields["temperature"], fields["valid"])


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


def _links(pipeline: Pipeline) -> bytes:
    children = tuple(pipeline.children.values())
    boundary = len(children)
    sources = {f"{child.id}.{child.output_ports[0]}": i for i, child in enumerate(children)}
    targets = {f"{child.id}.{child.input_ports[0]}": i for i, child in enumerate(children)}
    sources[f"in.{pipeline.input_ports[0]}"] = boundary
    targets[f"out.{pipeline.output_ports[0]}"] = boundary
    if len(pipeline.links) != len(sources) or any(link.cdc is not None for link in pipeline.links):
        raise ValueError(f"Expected a single chain without CDC in {pipeline.path!r}")
    destinations = {link.source: link.destination for link in pipeline.links}
    if destinations.keys() != sources.keys() or set(destinations.values()) != targets.keys():
        raise ValueError(f"Invalid chain links in {pipeline.path!r}")

    links = bytes(targets[destinations[source]] for source in sources)
    index = boundary
    for step in range(len(links)):
        index = links[index]
        if index == boundary:
            if step == boundary:
                return links
            break
    raise ValueError(f"Links must visit every child of {pipeline.path!r}")


def _encode(node: Node, depth: int) -> bytes:
    if depth > 32:
        raise ValueError("Node schema exceeds the supported nesting depth")
    if depth and node.id in {"in", "out"}:
        raise ValueError(f"Reserved node ID {node.id!r}")
    if (tuple(node.input_types.values()) != ("f32",) or
            tuple(node.output_types.values()) != ("f32",)):
        raise ValueError(f"Expected one f32 input and output in {node.path!r}")
    params: dict[str, Any]
    state: dict[str, Any]
    if isinstance(node, Pipeline):
        type_name = "Pipeline"
        params, state = {}, {}
        if len(node.children) > 255:
            raise ValueError(f"Too many children in {node.path!r}")
        children = tuple(_encode(child, depth + 1) for child in node.children.values())
        links = _links(node)
    else:
        if type(node) not in (PID, Gain):
            raise ValueError(f"No C node schema support for {node.type_name!r}")
        type_name = type(node).__name__
        params, state = operator_config(node)
        children, links = (), b""

    header = b"".join(_name(value) for value in
                      (node.id, type_name, node.input_ports[0], node.output_ports[0]))
    return (header + _values(params) + _values(state) + bytes([len(children)]) +
            links + b"".join(children))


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


def _scalar_boundary(plan: ExecutionTable, domains: dict[str | None, int],
                     inputs: dict[str, int], outputs: dict[str, int]) -> bytes:
    data = bytearray()
    for entry in plan.boundary_cdc:
        outbound = entry.direction == "output"
        port = (outputs if outbound else inputs)[entry.port]
        config = entry.config
        capacity = (config.capacity or 8) if config.type == "fifo" else 0
        if capacity > 2**32 - 1 or entry.dtype != "f32":
            raise ValueError(f"Unsupported boundary CDC for {entry.port}")
        data += pack("<BHHHBIf", outbound, port, domains[entry.producer_domain],
                     domains[entry.consumer_domain], _CDC_MODES[config.type], capacity,
                     finite_f32(0.0 if config.init is None else config.init, entry.port))
        data += _name(entry.source) + _name(entry.destination)
    return bytes(data)


def _graph(model: Pipeline) -> bytes:
    plan = compile_pipeline(model)
    if plan.routes:
        raise ValueError("Graph .csn supports CDC at the deployment boundary; local CDC needs table C export")
    if any(dtype != "f32" for dtype in plan.signal_types.values()):
        raise ValueError("Graph .csn requires f32 ports")
    if not plan.calls:
        raise ValueError("Graph .csn requires at least one operator")

    domains = dict.fromkeys((*model.domains, *plan.domains))
    for entry in plan.boundary_cdc:
        domains.setdefault(entry.producer_domain)
        domains.setdefault(entry.consumer_domain)
    domain_ids = {name: i for i, name in enumerate(domains)}
    input_ids = {name: i for i, name in enumerate(model.input_ports)}
    output_ids = {name: i for i, name in enumerate(model.output_ports)}
    if max(len(domains), len(input_ids) + len(plan.calls), len(output_ids)) > 65535:
        raise ValueError("Graph .csn index exceeds 65535")

    domain_data = b"".join(_domain(name, plan.domain_configs.get(name, {}), local=name in plan.domains)
                           for name in domains)
    boundary_data = _scalar_boundary(plan, domain_ids, input_ids, output_ids)

    slots = {f"in.{name}": i for name, i in input_ids.items()}
    calls = bytearray()
    for call in plan.calls:
        node = call.node
        if type(node) not in (PID, Gain, Clamp, Subtractor):
            raise ValueError(f"No C graph schema support for {node.type_name!r}")
        params, state = operator_config(node)
        calls += _name(call.path.removeprefix(model.id + ".")) + _name(type(node).__name__)
        calls += pack("<HB", domain_ids[call.domain], len(call.inputs))
        calls += b"".join(pack("<H", slots[name]) for name in call.inputs)
        calls += _values(params) + _values(state)
        slots[call.outputs[0]] = len(slots)

    inputs = b"".join(_name(name) for name in input_ids)
    outputs = b"".join(_name(name) + pack("<H", slots[plan.outputs[name]]) for name in output_ids)
    counts = pack("<4H", len(domains), len(input_ids), len(output_ids), len(plan.calls))
    return (b"CSN\x02" + _name(model.id) + _optional_name(model.unit) + counts +
            _block(domain_data) + _block(boundary_data) + _block(inputs) + _block(outputs) + calls)


def _scalar_table(plan: ExecutionTable) -> bytes:
    model = plan.root
    if any(dtype != "f32" for dtype in plan.signal_types.values()):
        raise ValueError("Scalar .csn v4 requires f32 ports")
    domains = dict.fromkeys((*(plan.domains or (None,)), *model.domains))
    for entry in plan.boundary_cdc:
        domains.setdefault(entry.producer_domain)
        domains.setdefault(entry.consumer_domain)
    domain_ids = {name: index for index, name in enumerate(domains)}
    inputs = {name: index for index, name in enumerate(model.input_ports)}
    outputs = {name: index for index, name in enumerate(model.output_ports)}
    counts = (len(domains), len(inputs), len(outputs), len(plan.instructions),
              len(plan.names), len(plan.routes))
    if max(counts) > 65535:
        raise ValueError("Scalar .csn v4 index exceeds 65535")

    domain_data = bytearray()
    instructions = bytearray()
    for name in domains:
        schedule = plan.domain_steps.get(name)
        rows = schedule.rows if schedule is not None else ()
        domain_data += _domain(name, plan.domain_configs.get(name, {}),
                               local=schedule is not None)
        domain_data += pack("<H", len(rows))
        for index in rows:
            row = plan.instructions[index]
            node = row.node
            if not node.type_name or len(row.inputs) not in (1, 2) or len(row.outputs) != 1:
                raise ValueError(f"No scalar C implementation for {row.path} ({node.type_name})")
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
        channels += pack("<B4HIf", _CDC_MODES[config.type], plan.signal_slots[route.source],
                         plan.signal_slots[route.destination], domain_ids[route.producer],
                         domain_ids[route.consumer], capacity,
                         finite_f32(0.0 if config.init is None else config.init, route.id))

    boundary = _scalar_boundary(plan, domain_ids, inputs, outputs)
    output_slots = b"".join(_name(name) + pack("<H", plan.signal_slots[plan.outputs[name]])
                            for name in outputs)
    names = b"".join(map(_name, plan.names))
    return (b"CSN\x04" + _name(model.id) + _optional_name(model.unit) + pack("<6H", *counts) +
            _block(domain_data) + _block(boundary) + _block(output_slots) + _block(names) +
            _block(channels) + instructions)


def _temperature_graph(model: Pipeline) -> bytes:
    plan = compile_pipeline(model)
    if any(dtype != _TEMPERATURE_SAMPLE for dtype in plan.signal_types.values()):
        raise ValueError("Structured .csn v3 requires TemperatureSample ports (temperature: f32, valid: bool)")
    domains = dict.fromkeys((*model.domains, *plan.domains))
    for entry in plan.boundary_cdc:
        domains.setdefault(entry.producer_domain)
        domains.setdefault(entry.consumer_domain)
    domain_ids = {name: i for i, name in enumerate(domains)}
    input_count = len(model.input_ports)
    channel_count = len(plan.routes) + len(plan.boundary_cdc)
    counts = (len(domains), input_count, len(model.output_ports), len(plan.calls),
              len(plan.routes), channel_count)
    if max(*counts, input_count + len(plan.routes) + len(plan.calls)) >= 65535:
        raise ValueError("TemperatureSample .csn v3 index exceeds the supported range")
    if not plan.calls:
        raise ValueError("TemperatureSample .csn requires at least one operator")

    slots = {f"in.{port}": i for i, port in enumerate(model.input_ports)}
    for route in plan.routes:
        slots[route.destination] = len(slots)

    calls = bytearray()
    for call in plan.calls:
        params, state = operator_config(call.node)
        if params or state or len(call.inputs) != 1 or len(call.outputs) != 1 or not call.node.type_name:
            raise ValueError(f"TemperatureSample .csn requires a unary typed callback at {call.path!r}")
        calls += _name(call.path) + _name(call.node.type_name)
        calls += pack("<HH", domain_ids[call.domain], slots[call.inputs[0]])
        slots[call.outputs[0]] = len(slots)

    channels = bytearray()
    for route in plan.routes:
        if route.config.type not in ("zoh", "latch"):
            raise ValueError(f"TemperatureSample .csn supports ZOH at {route.destination_endpoint}")
        init = initial_value(_TEMPERATURE_SAMPLE) if route.config.init is None else route.config.init
        channels += pack("<B4H", 0, slots[route.source], slots[route.destination],
                         domain_ids[route.producer], domain_ids[route.consumer])
        channels += encode_temperature_sample(init)
        channels += _name(route.source_endpoint) + _name(route.destination_endpoint)
    for entry in plan.boundary_cdc:
        if entry.dtype != _TEMPERATURE_SAMPLE or entry.config.type not in ("zoh", "latch"):
            raise ValueError(f"TemperatureSample .csn supports ZOH at boundary port {entry.port!r}")
        init = initial_value(_TEMPERATURE_SAMPLE) if entry.config.init is None else entry.config.init
        direction = 1 if entry.direction == "input" else 2
        source = slots[plan.outputs[entry.port]] if direction == 2 else 65535
        destination = slots[f"in.{entry.port}"] if direction == 1 else 65535
        channels += pack("<B4H", direction, source, destination,
                         domain_ids[entry.producer_domain], domain_ids[entry.consumer_domain])
        channels += encode_temperature_sample(init) + _name(entry.source) + _name(entry.destination)

    domain_data = b"".join(_domain(name, plan.domain_configs.get(name, {}), local=name in plan.domains)
                           for name in domains)
    inputs = b"".join(_name(port) for port in model.input_ports)
    outputs = b"".join(_name(port) + pack("<H", slots[plan.outputs[port]]) for port in model.output_ports)
    layout = _name(_TEMPERATURE_SAMPLE.name) + b"".join(
        _name(field) + _name(dtype) for field, dtype in _TEMPERATURE_SAMPLE.fields)
    return (b"CSN\x03" + _name(model.id) + _optional_name(model.unit) + layout + pack("<6H", *counts) +
            _block(domain_data) + _block(inputs) + _block(outputs) + _block(calls) + _block(channels))


def export_node_schema(model: Pipeline, path: str | Path, *, table: bool = False) -> Path:
    """Write schema bytes for C. Select scalar table v4 explicitly with table=True."""
    if any(isinstance(dtype, StructType) for node in model.walk()
           for dtype in (*node.input_types.values(), *node.output_types.values())):
        payload = _temperature_graph(model)
    elif table or any(link.cdc for node in model.walk() if isinstance(node, Pipeline) for link in node.links) or any(
            type(node) in (Adder, Integrator, UnitDelay) for node in model.walk()):
        payload = _scalar_table(compile_pipeline(model))
    elif (model.boundary_cdc or model.domains or model.unit is not None or
            any(node.domain is not None or len(node.input_ports) != 1 or len(node.output_ports) != 1
                or not isinstance(node, Pipeline) and type(node) not in (PID, Gain)
                for node in model.walk())):
        payload = _graph(model)
    else:
        payload = b"CSN\x01" + _encode(model, 0)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(payload)
    return output
