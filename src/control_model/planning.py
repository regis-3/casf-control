"""Turn a Pipeline into the table used by Python and C.

Resolve hierarchical ports to signals, assign slots, and split CDC links
into producer and consumer routes. Order the leaf calls by dependency within
each domain. UnitDelay supplies its previous output before the table runs.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from .export import collect_struct_types
from .models.ports import PORT_TYPES, PortType, StructType
from .models.schema import CdcSpec, Link
from .nodes import Node, Pipeline
from .numeric import F32_MAX, as_f32, f32, finite_f32
from .operators import UnitDelay


@dataclass(frozen=True)
class Instruction:
    """A bound leaf call with numeric signal slots."""

    path: str
    node: Node
    inputs: tuple[int, ...]
    outputs: tuple[int, ...]
    domain: str | None = None


@dataclass(frozen=True)
class _Call:
    path: str
    node: Node
    inputs: tuple[str, ...]
    outputs: tuple[str, ...]
    domain: str | None


@dataclass(frozen=True)
class _Route:
    id: str
    source: str
    destination: str
    config: CdcSpec
    producer: str | None
    consumer: str | None
    source_endpoint: str
    destination_endpoint: str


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


class ExecutionPlan:
    """Resolve paths and routes once, then order calls for each domain tick."""

    def __init__(self, root: Pipeline) -> None:
        self.root = root
        self.struct_types = collect_struct_types(root)
        self.boundary_cdc = root.boundary_cdc
        self._pending: dict[str, tuple[Pipeline, str, Link]] = {}
        self._resolving: set[tuple[str, str]] = set()
        self._resolved: dict[tuple[str, str], str] = {}
        self._links_by_destination: dict[int, dict[str, tuple[int, Link] | None]] = {}
        self.signal_types = {
            f"in.{port}": self._port_type(root, f"in.{port}", source=True)
            for port in root.input_ports
        }
        calls = tuple(self._collect(root, root.id))
        self.outputs = {port: self._destination(root, root.id, f"out.{port}")
                        for port in root.output_ports}
        self.consumers: dict[str, list[_Call]] = {}
        for call in calls:
            for signal in dict.fromkeys(call.inputs):
                self.consumers.setdefault(signal, []).append(call)
        producers = {signal: call.domain for call in calls for signal in call.outputs}
        self.routes = self._resolve_routes(producers)
        self.calls = self._order_calls(calls, producers)
        active_domains = dict.fromkeys(call.domain for call in self.calls)
        self.domains = tuple(name for name in dict.fromkeys((*root.domains, *active_domains))
                             if name in active_domains)
        self.timing = {
            name: DomainTiming.from_config(root.domains.get(name, {}), name)
            for name in dict.fromkeys((*root.domains, *(self.domains or (None,))))
        }
        self.names = tuple(dict.fromkeys((
            *(f"in.{port}" for port in root.input_ports),
            *(name for call in self.calls for name in (*call.inputs, *call.outputs)),
            *(route.source for route in self.routes),
            *self.outputs.values(),
        )))
        self.signal_slots = {name: slot for slot, name in enumerate(self.names)}
        self.instructions = tuple(
            Instruction(call.path, call.node,
                        tuple(self.signal_slots[name] for name in call.inputs),
                        tuple(self.signal_slots[name] for name in call.outputs), call.domain)
            for call in self.calls
        )
        self._resolved.clear()
        self._links_by_destination.clear()

    def _resolve_routes(self, producers: dict[str, str | None]) -> list[_Route]:
        links: list[tuple[str, str, str, Link]] = []
        domains = producers.copy()
        while self._pending:
            route_id, (model, prefix, link) = self._pending.popitem()
            source = self._source(model, prefix, link.source)
            consumers = {call.domain for call in self.consumers.get(route_id, ())}
            if len(consumers) != 1:
                raise ValueError(f"CDC link {route_id} must feed one execution domain")
            domains[route_id] = consumers.pop()
            links.append((route_id, source, prefix, link))

        routes: list[_Route] = []
        for route_id, source, prefix, link in links:
            if source not in domains:
                raise ValueError(f"CDC source {source} needs a producer node or channel")
            config = link.cdc
            assert config is not None
            routes.append(_Route(
                id=route_id, source=source, destination=route_id, config=config,
                producer=domains[source], consumer=domains[route_id],
                source_endpoint=f"{prefix}.{link.source}", destination_endpoint=f"{prefix}.{link.destination}",
            ))
        return sorted(routes, key=lambda route: route.id)

    def _domain(self, node: Node) -> str | None:
        current: Node | None = node
        while current is not None:
            if current.domain is not None:
                return current.domain
            current = current.parent
        if len(self.root.domains) == 1:
            return next(iter(self.root.domains))
        if self.root.domains:
            raise ValueError(f"Node {node.id} has no execution domain")
        return None

    def _link(self, model: Pipeline, destination: str) -> tuple[int, Link]:
        key = id(model)
        if key not in self._links_by_destination:
            links: dict[str, tuple[int, Link] | None] = {}
            for index, link in enumerate(model.links):
                links[link.destination] = None if link.destination in links else (index, link)
            self._links_by_destination[key] = links
        match = self._links_by_destination[key].get(destination)
        if match is None:
            raise ValueError(f"Expected one link to {model.id}.{destination}")
        return match

    def _destination(self, model: Pipeline, prefix: str, endpoint: str) -> str:
        marker = (prefix, endpoint)
        if marker in self._resolved:
            return self._resolved[marker]
        if marker in self._resolving:
            raise ValueError(f"Cyclic links at {prefix}.{endpoint}; add CDC to the feedback link")
        self._resolving.add(marker)
        try:
            index, link = self._link(model, endpoint)
            source_type = self._port_type(model, link.source, source=True)
            destination_type = self._port_type(model, endpoint, source=False)
            if source_type != destination_type:
                raise ValueError(f"Port type mismatch in {prefix}: {link.source} ({source_type}) "
                                 f"-> {endpoint} ({destination_type})")
            if link.cdc is not None:
                signal = f"cdc:{prefix}:link:{index}"
                self.signal_types[signal] = destination_type
                self._pending[signal] = (model, prefix, link)
            else:
                signal = self._source(model, prefix, link.source)
            self._resolved[marker] = signal
            return signal
        finally:
            self._resolving.remove(marker)

    def _port_type(self, model: Pipeline, endpoint: str, *, source: bool) -> PortType:
        name, _, port = endpoint.partition(".")
        if name == ("in" if source else "out"):
            types = model.input_types if source else model.output_types
        elif name in model.children:
            child = model.children[name]
            types = child.output_types if source else child.input_types
        else:
            raise ValueError(f"Unknown port endpoint {model.id}.{endpoint}")
        if port not in types:
            raise ValueError(f"Unknown port endpoint {model.id}.{endpoint}")
        dtype = types[port]
        if not isinstance(dtype, StructType) and dtype not in PORT_TYPES:
            raise ValueError(f"Unsupported port type {dtype!r} on {model.id}.{endpoint}")
        return dtype

    def _source(self, model: Pipeline, prefix: str, endpoint: str) -> str:
        name, separator, port = endpoint.partition(".")
        if not separator or not port:
            raise ValueError(f"Invalid endpoint {prefix}.{endpoint}")
        if name == "in":
            if port not in model.input_ports:
                raise ValueError(f"Unknown input {prefix}.{endpoint}")
            if model.parent is None:
                return f"in.{port}"
            parent = model.parent
            parent_path = prefix.rpartition(".")[0]
            return self._destination(parent, parent_path, f"{model.id}.{port}")
        child = model.children.get(name)
        if child is None or port not in child.output_ports:
            raise ValueError(f"Unknown output {prefix}.{endpoint}")
        path = f"{prefix}.{name}"
        if isinstance(child, Pipeline):
            return self._destination(child, path, f"out.{port}")
        return f"{path}.{port}"

    def _collect(self, model: Pipeline, prefix: str) -> Iterator[_Call]:
        for child in model.children.values():
            path = f"{prefix}.{child.id}"
            if isinstance(child, Pipeline):
                yield from self._collect(child, path)
            else:
                inputs = tuple(self._destination(model, prefix, f"{child.id}.{port}")
                               for port in child.input_ports)
                outputs = tuple(f"{path}.{port}" for port in child.output_ports)
                for port, signal in zip(child.output_ports, outputs):
                    self.signal_types[signal] = self._port_type(model, f"{child.id}.{port}", source=True)
                yield _Call(path, child, inputs, outputs, self._domain(child))

    def _order_calls(self, calls: tuple[_Call, ...], producers: dict[str, str | None]) -> tuple[_Call, ...]:
        dependencies = {call.path: set(call.inputs) & producers.keys() for call in calls}
        for call in calls:
            for name in dependencies[call.path]:
                if producers[name] != call.domain:
                    raise ValueError(f"Direct cross-domain link {name} to {call.path} needs CDC")

        delays = [call for call in calls if isinstance(call.node, UnitDelay)]
        remaining = [call for call in calls if not isinstance(call.node, UnitDelay)]
        ready = {output for call in delays for output in call.outputs}
        ordered: list[_Call] = []
        while remaining:
            waiting = []
            for call in remaining:
                if not dependencies[call.path] <= ready:
                    waiting.append(call)
                    continue
                ordered.append(call)
                ready.update(call.outputs)
            if len(waiting) == len(remaining):
                paths = ", ".join(call.path for call in remaining)
                raise ValueError(f"Cyclic direct links among {paths}; feedback needs UnitDelay or CDC")
            remaining = waiting
        return (*ordered, *delays)
