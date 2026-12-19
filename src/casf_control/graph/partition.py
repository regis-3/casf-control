"""Extract a model by domain or deployment unit."""

from collections import defaultdict
from collections.abc import Collection
from copy import deepcopy

from ..models.execution import TickDag
from ..models.ports import PortType
from ..models.resolved_pipeline import ResolvedLink, ResolvedPipeline, _Call, _Route
from ..models.schema import BoundaryCdc, CdcSpec, Link, LinkBoundary
from ..runtime.nodes import Node, Pipeline
from .planning import build_tick_dag


def _unique_name(preferred: str, names: Collection[str]) -> str:
    name = preferred
    suffix = 2
    while name in names:
        name = f"{preferred}_{suffix}"
        suffix += 1
    return name


class _DomainSlice:
    """Rebuild one domain as a local pipeline with explicit input boundaries.

    Internal nodes and links are copied. CDC inputs are represented at the
    slice boundary so the application can feed samples between domain steps.
    The traversal follows selected inputs back to their declared links and
    parent ports.
    """

    def __init__(self, resolved: ResolvedPipeline, domain: str | None) -> None:
        self.resolved = resolved
        self.domain = domain
        self.calls = resolved.calls_by_domain.get(domain, ())
        if not self.calls:
            raise ValueError(f"Execution domain {domain!r} has no operators")

        self.root = resolved.root.id
        self.original_links = {link.destination_endpoint: link for link in resolved.links}
        self.routes = {route.link_id: route for route in resolved.routes}
        self.paths: set[str] = set()
        self.inputs: dict[str, dict[str, PortType]] = defaultdict(dict)
        self.outputs: dict[str, dict[str, PortType]] = defaultdict(dict)
        self.links: dict[str, dict[str, Link]] = defaultdict(dict)
        self.crossings: dict[str, tuple[ResolvedLink, _Route]] = {}

    def build(self) -> Pipeline:
        for call in self.calls:
            self._keep_path(call.path)
            for port in call.node.input_ports:
                self._keep_link(f"{call.path}.{port}")

        local_signals = {signal for call in self.calls for signal in call.outputs}
        local_signals.update(route.destination for route in self.routes.values() if route.consumer == self.domain)
        local_signals.update(f"in.{port}" for port in self.inputs[self.root])
        for port, signal in self.resolved.outputs.items():
            if signal in local_signals:
                self._keep_link(f"{self.root}.out.{port}")

        for link, route in self.crossings.values():
            self._connect_crossing(link, route)

        model = self._copy_pipeline(self.root)
        configs = self.resolved.domain_configs
        model.domains = {self.domain: deepcopy(configs[self.domain])} if self.domain in configs else {}
        return model

    def _keep_path(self, path: str) -> None:
        while path and path not in self.paths:
            self.paths.add(path)
            path = path.rpartition(".")[0]

    def _keep_link(self, endpoint: str) -> None:
        path, node, port = endpoint.rsplit(".", 2)
        destination = f"{node}.{port}"
        if destination in self.links[path] or endpoint in self.crossings:
            return
        self._keep_path(path)
        if node == "out":
            self.outputs[path][port] = self.resolved.nodes[path].output_types[port]

        link = self.original_links[endpoint]
        route = self.routes.get(link.id)
        if route is not None and route.input_port is None and route.producer != self.domain:
            self.crossings[endpoint] = link, route
            return

        source = link.source_endpoint.removeprefix(f"{path}.")
        self.links[path][destination] = Link(source, destination, link.cdc,
                                             boundary=link.boundary, link_id=link.id)
        self._keep_source(link.source_endpoint)

    def _keep_source(self, endpoint: str) -> None:
        path, node, port = endpoint.rsplit(".", 2)
        if node == "in":
            self.inputs[path][port] = self.resolved.nodes[path].input_types[port]
            if path != self.root:
                self._keep_link(f"{path}.{port}")
        else:
            child_path = f"{path}.{node}"
            if isinstance(self.resolved.nodes[child_path], Pipeline):
                self._keep_link(f"{child_path}.out.{port}")

    def _connect_crossing(self, link: ResolvedLink, route: _Route) -> None:
        """Install one channel at the root input and forward its sample through nested ports."""
        owner, node, port = link.destination_endpoint.rsplit(".", 2)
        dtype = self.resolved.signal_types[route.destination]
        reserved = self.inputs[self.root].keys() | {
            entry.port for entry in self.resolved.boundary_cdc if entry.direction == "input"
        }
        name = _unique_name(port, reserved)
        self.inputs[self.root][name] = dtype
        source = f"in.{name}"
        path = self.root
        cdc: CdcSpec | None = route.config
        boundary: LinkBoundary | None = "model"
        link_id: str | None = link.id
        if owner != self.root:
            for child in owner.removeprefix(f"{self.root}.").split("."):
                child_path = f"{path}.{child}"
                existing = (self.resolved.nodes[child_path].input_types.keys()
                            | self.inputs[child_path].keys())
                name = _unique_name(port, existing)
                self.inputs[child_path][name] = dtype
                destination = f"{child}.{name}"
                self.links[path][destination] = Link(source, destination, cdc, boundary=boundary, link_id=link_id)
                path, source = child_path, f"in.{name}"
                cdc = boundary = link_id = None

        destination = f"{node}.{port}"
        self.links[owner][destination] = Link(source, destination, cdc, boundary=boundary, link_id=link_id)

    def _copy_pipeline(self, path: str) -> Pipeline:
        original = self.resolved.nodes[path]
        assert isinstance(original, Pipeline)
        model = deepcopy(original, {id(original.parent): None, id(original.children): {}})
        inputs, outputs = self.inputs[path], self.outputs[path]
        model.input_types = {port: dtype for port, dtype in original.input_types.items() if port in inputs} | inputs
        model.output_types = {port: dtype for port, dtype in original.output_types.items() if port in outputs} | outputs
        model.input_ports = tuple(model.input_types)
        model.output_ports = tuple(model.output_types)
        model.links = list(self.links[path].values())
        model._frozen = model._session_bound = False
        model.boundary_cdc = tuple(entry for entry in original.boundary_cdc
                                   if entry.port in (model.input_types if entry.direction == "input"
                                                     else model.output_types))
        for name, child in original.children.items():
            child_path = f"{path}.{name}"
            if child_path in self.paths:
                copy = (self._copy_pipeline(child_path) if isinstance(child, Pipeline)
                        else deepcopy(child, {id(original): None}))
                model.add(copy)
        return model


def slice_domain(model: Pipeline | ResolvedPipeline, domain: str | None) -> Pipeline:
    """Select a domain while preserving channel semantics at its boundary.

    The returned model runs independently. Its incoming CDC is attached to
    model ports, where the application can queue samples between ``step`` calls.
    """
    return _DomainSlice(build_tick_dag(model).resolved_pipeline, domain).build()


class _UnitSlice:
    """Cut a resolved model at deployment-unit boundaries.

    Nodes assigned to the target unit are copied into the result. Signals
    crossing from other units become inputs; signals consumed elsewhere
    become outputs. CDC metadata is retained as a boundary contract for the
    application adapter that connects the independently deployed parts.
    """
    def __init__(self, dag: TickDag, target: str) -> None:
        self.resolved_pipeline = resolved = dag.resolved_pipeline
        self.calls = dag.calls
        self.target = target
        self.local = [call for call in self.calls if call.unit == target]
        if not self.local:
            raise ValueError(f"Target unit {target!r} has no operators")

        self.routes = {route.id: route for route in resolved.routes}
        self.owners = {signal: call.unit for call in self.calls for signal in call.outputs}
        for route in resolved.routes:
            units = {call.unit for call in resolved.consumers.get(route.id, ())}
            if len(units) != 1:
                raise ValueError(f"CDC {route.destination_endpoint} feeds multiple deployment units")
            if route.input_port is not None and target in units:
                raise ValueError(f"Cannot slice buffered model input {route.input_port!r}")
            self.owners[route.id] = units.pop()

        self.inputs = dict(resolved.root.input_types)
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
        model = Pipeline(self.resolved_pipeline.root.id, inputs, self.outputs)
        model.unit = self.target
        model.domains = deepcopy(self.resolved_pipeline.domain_configs)
        model.boundary_cdc = tuple(self.boundary.values())
        for node in self.nodes.values():
            model.add(node)
        for link in self.links:
            model.connect(link.source, link.destination, cdc=link.cdc)
        return model

    def _copy_node(self, call: _Call) -> Node:
        node = deepcopy(call.node, {id(call.node.parent): None})
        node.parent = None
        path = call.path.removeprefix(f"{self.resolved_pipeline.root.id}.")
        node.id = _unique_name(path.replace(".", "__"), {node.id for node in self.nodes.values()})
        node.domain, node.unit = call.domain, self.target
        for signal, port in zip(call.outputs, node.output_ports):
            self.signals[signal] = f"{node.id}.{port}"
        return node

    def _expose(self, signal: str, preferred: str) -> str:
        port = _unique_name(preferred, self.outputs)
        self.outputs[port] = self.resolved_pipeline.signal_types[signal]
        self.output_ports.setdefault(signal, port)
        self.links.append(Link(self.signals[signal], f"out.{port}"))
        return port

    def _record_boundary(self, route: _Route, direction: str, port: str) -> None:
        if route.id not in self.boundary:
            self.boundary[route.id] = BoundaryCdc(
                direction=direction, port=port, source=route.source_endpoint,
                destination=route.destination_endpoint, producer_domain=route.producer,
                consumer_domain=route.consumer, dtype=self.resolved_pipeline.signal_types[route.id], config=route.config,
            )

    def _input_source(self, signal: str, domain: str | None, preferred: str) -> str:
        key = signal, domain
        if key not in self.input_ports:
            port = _unique_name(preferred, self.inputs)
            self.inputs[port] = self.resolved_pipeline.signal_types[signal]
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
        for port, signal in self.resolved_pipeline.outputs.items():
            if signal in self.signals:
                self._expose(signal, port)
            elif signal in self.routes and self.owners[signal] == self.target:
                raise ValueError(f"Cannot expose a shared CDC sample as top-level output {port!r} in the slice")

        for route in self.resolved_pipeline.routes:
            if route.source in self.signals and self.owners[route.id] != self.target:
                boundary_port = self.output_ports.get(route.source)
                if boundary_port is None:
                    boundary_port = self._expose(route.source, route.source_endpoint.rsplit(".", 1)[-1])
                self._record_boundary(route, "output", boundary_port)
            elif route.source in self.routes and self.owners[route.source] == self.target:
                raise ValueError(f"Cannot collapse cascaded CDC at {route.destination_endpoint}")

        for call in self.calls:
            if call.unit != self.target:
                for signal in call.inputs:
                    if signal in self.signals and signal not in self.output_ports:
                        self._expose(signal, signal.rsplit(".", 1)[-1])


def slice_unit(model: Pipeline, target_unit: str) -> Pipeline:
    """Build an executable unit slice and expose its external contracts.

    This describes the cut; it does not create transport or schedule units.
    The application implements ``boundary_cdc`` between them.
    """
    if model.boundary_cdc:
        if model.unit == target_unit:
            return model
        raise ValueError("Select a different unit from the full model")
    if not target_unit:
        raise ValueError(f"Target unit {target_unit!r} has no operators")
    return _UnitSlice(build_tick_dag(model), target_unit).build()
