"""Extract the part of a model assigned to one deployment unit.

Resolve the original graph, copy the selected leaves, and expose links to
other units as ports. BoundaryCdc records tell the application how to
transport each crossing while local channels stay in the extracted model.
"""

from collections.abc import Collection
from copy import deepcopy
from typing import Any

from .models.ports import PortType
from .models.schema import BoundaryCdc, CdcSpec, Link
from .nodes import Node, Pipeline
from .planning import ExecutionPlan, _Call, _Route


def _unit(node: Node) -> str | None:
    while node.unit is None and node.parent is not None:
        node = node.parent
    return node.unit


def _unique_name(preferred: str, names: Collection[str]) -> str:
    name = preferred
    suffix = 2
    while name in names:
        name = f"{preferred}_{suffix}"
        suffix += 1
    return name


class _UnitSlice:
    def __init__(self, plan: ExecutionPlan, target: str) -> None:
        self.plan = plan
        self.target = target
        self.units = {call.path: _unit(call.node) for call in plan.calls}
        self.local = [call for call in plan.calls if self.units[call.path] == target]
        if not self.local:
            raise ValueError(f"Target unit {target!r} has no operators")

        self.routes = {route.id: route for route in plan.routes}
        self.owners = {signal: self.units[call.path] for call in plan.calls for signal in call.outputs}
        for route in plan.routes:
            units = {self.units[call.path] for call in plan.consumers.get(route.id, ())}
            if len(units) != 1:
                raise ValueError(f"CDC {route.destination_endpoint} feeds multiple deployment units")
            self.owners[route.id] = units.pop()

        self.inputs = dict(plan.root.input_types)
        self.outputs: dict[str, PortType] = {}
        self.boundary: dict[str, BoundaryCdc] = {}
        self.input_ports: dict[tuple[str, str | None], str] = {}
        self.output_ports: dict[str, str] = {}
        self.signals: dict[str, str] = {}
        self.links: list[Link] = []
        self.nodes: dict[str, Node] = {}

    def build(self) -> Pipeline:
        for call in self.local:
            self.nodes[call.path] = self._copy_node(call)
        for call in self.local:
            self._connect_inputs(call)
        self._connect_outputs()

        used_inputs = {link.source[3:] for link in self.links if link.source.startswith("in.")}
        inputs = {name: dtype for name, dtype in self.inputs.items() if name in used_inputs}
        model = Pipeline(self.plan.root.id, inputs, self.outputs)
        model.unit = self.target
        domains: dict[str | None, Any] = {}
        for node in self.plan.root.walk():
            if isinstance(node, Pipeline):
                for name, domain in node.domains.items():
                    domains.setdefault(name, domain)
        model.domains = deepcopy(domains)
        model.boundary_cdc = tuple(self.boundary.values())
        for node in self.nodes.values():
            model.add(node)
        for link in self.links:
            model.connect(link.source, link.destination, cdc=link.cdc)
        return model

    def _copy_node(self, call: _Call) -> Node:
        node = deepcopy(call.node, {id(call.node.parent): None})
        node.parent = None
        path = call.path.removeprefix(f"{self.plan.root.id}.")
        node.id = _unique_name(path.replace(".", "__"), {node.id for node in self.nodes.values()})
        node.domain, node.unit = call.domain, self.target
        for signal, port in zip(call.outputs, node.output_ports):
            self.signals[signal] = f"{node.id}.{port}"
        return node

    def _expose(self, signal: str, preferred: str) -> str:
        port = _unique_name(preferred, self.outputs)
        self.outputs[port] = self.plan.signal_types[signal]
        self.output_ports.setdefault(signal, port)
        self.links.append(Link(self.signals[signal], f"out.{port}"))
        return port

    def _record_boundary(self, route: _Route, direction: str, port: str) -> None:
        if route.id not in self.boundary:
            self.boundary[route.id] = BoundaryCdc(
                direction=direction, port=port, source=route.source_endpoint,
                destination=route.destination_endpoint, producer_domain=route.producer,
                consumer_domain=route.consumer, dtype=self.plan.signal_types[route.id], config=route.config,
            )

    def _input_source(self, signal: str, domain: str | None, preferred: str) -> str:
        key = signal, domain
        if key not in self.input_ports:
            port = _unique_name(preferred, self.inputs)
            self.inputs[port] = self.plan.signal_types[signal]
            self.input_ports[key] = port
        return f"in.{self.input_ports[key]}"

    def _source(self, signal: str, domain: str | None, port: str) -> tuple[str, CdcSpec | None]:
        route = self.routes.get(signal)
        if route is None:
            if signal.startswith("in."):
                return signal, None
            if signal in self.signals:
                return self.signals[signal], None
            return self._input_source(signal, domain, port), None

        if route.source in self.signals:
            return self.signals[route.source], route.config
        if self.owners[route.source] == self.target:
            raise ValueError(f"Cannot collapse cascaded CDC at {route.destination_endpoint}")
        port = route.destination_endpoint.rsplit(".", 1)[-1]
        source = self._input_source(signal, domain, port)
        self._record_boundary(route, "input", source[3:])
        return source, None

    def _connect_inputs(self, call: _Call) -> None:
        node = self.nodes[call.path]
        for signal, port in zip(call.inputs, node.input_ports):
            source, cdc = self._source(signal, call.domain, port)
            self.links.append(Link(source, f"{node.id}.{port}", cdc))

    def _connect_outputs(self) -> None:
        for port, signal in self.plan.outputs.items():
            if signal in self.signals:
                self._expose(signal, port)
            elif signal in self.routes and self.owners[signal] == self.target:
                raise ValueError(f"Cannot expose a shared CDC sample as top-level output {port!r} in the slice")

        for route in self.plan.routes:
            if route.source in self.signals and self.owners[route.id] != self.target:
                boundary_port = self.output_ports.get(route.source)
                if boundary_port is None:
                    boundary_port = self._expose(route.source, route.source_endpoint.rsplit(".", 1)[-1])
                self._record_boundary(route, "output", boundary_port)
            elif route.source in self.routes and self.owners[route.source] == self.target:
                raise ValueError(f"Cannot collapse cascaded CDC at {route.destination_endpoint}")

        for call in self.plan.calls:
            if self.units[call.path] != self.target:
                for signal in call.inputs:
                    if signal in self.signals and signal not in self.output_ports:
                        self._expose(signal, signal.rsplit(".", 1)[-1])


def slice_unit(model: Pipeline, target_unit: str) -> Pipeline:
    """Build an independently executable tree and describe CDC at its boundary."""
    if model.boundary_cdc:
        if model.unit == target_unit:
            return model
        raise ValueError("Select a different unit from the full model")
    if not target_unit:
        raise ValueError(f"Target unit {target_unit!r} has no operators")
    return _UnitSlice(ExecutionPlan(model), target_unit).build()
