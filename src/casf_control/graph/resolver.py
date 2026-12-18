"""Resolve a Pipeline's ports, links, and inherited domains."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from ..models.ports import PORT_TYPES, PortType, StructType
from ..models.resolved_pipeline import ResolvedLink, ResolvedPipeline, _Call, _Route
from ..models.schema import Link
from ..runtime.nodes import Node, Pipeline


def resolve_pipeline(root: Pipeline) -> ResolvedPipeline:
    """Resolve names and validate the topology without assigning runtime slots.

    Composite ports are followed recursively until each input reaches a model
    input, node output, or CDC signal. The result records typed signals,
    inherited domains, calls, and routes. Recoverable topology errors are
    stored in ``resolution_error`` so callers can inspect the partial graph.
    """
    return _PipelineResolver(root).resolve()


def schema_link_id(path: str, index: int) -> str:
    """Identify a link within a pipeline in the expanded schema."""
    return f"{path}:link:{index}"


def cdc_channel_id(link_id: str) -> str:
    """Identify the CDC channel attached to a schema link."""
    return f"{link_id}:cdc"


def _assign_link_ids(nodes: dict[str, Node]) -> dict[tuple[str, int], str]:
    links = {(path, index): link for path, node in nodes.items() if isinstance(node, Pipeline)
             for index, link in enumerate(node.links)}
    ids = {key: link.link_id for key, link in links.items() if link.link_id is not None}
    reserved = set(ids.values())
    if len(reserved) != len(ids):
        raise ValueError("Duplicate link ID in pipeline")
    for key in links:
        if key in ids:
            continue
        base = schema_link_id(*key)
        link_id = base
        suffix = 2
        while link_id in reserved:
            link_id = f"{base}:{suffix}"
            suffix += 1
        ids[key] = link_id
        reserved.add(link_id)
    return ids


def collect_struct_types(nodes: Iterable[Node]) -> dict[str, StructType]:
    types: dict[str, StructType] = {}
    for node in nodes:
        for dtype in (*node.input_types.values(), *node.output_types.values()):
            if isinstance(dtype, StructType) and types.setdefault(dtype.name, dtype) != dtype:
                raise ValueError(f"Conflicting definitions of signal type {dtype.name!r}")
    return types


def _collect_domain_configs(nodes: Mapping[str, Node]) -> dict[str | None, dict[str, Any]]:
    declarations = {}
    for path, node in nodes.items():
        if not isinstance(node, Pipeline):
            continue
        for name, config in node.domains.items():
            location = f"{path}.domains[{name!r}]"
            if not isinstance(config, Mapping):
                raise ValueError(f"{location} must be a mapping")
            if "mode" in config and config["mode"] not in ("periodic", "event"):
                raise ValueError(f"Unknown mode {config['mode']!r} at {location}. Expected 'periodic' or 'event'")
            first_location, first_config = declarations.setdefault(name, (location, dict(config)))
            if first_config != config:
                raise ValueError(f"Conflicting definitions for domain {name!r}. "
                                 f"{first_location} = {first_config!r}, {location} = {dict(config)!r}")
    return {name: config for name, (_, config) in declarations.items()}


def _check_domain(path: str, domain: str | None, configs: Mapping[str | None, object]) -> None:
    if configs and domain is not None and domain not in configs:
        declared = ", ".join(repr(name) for name in configs)
        raise ValueError(f"Unknown domain {domain!r} for {path}. Declared domains: {declared}")


class _PipelineResolver:
    """Resolve one tree using memoized endpoint traversal and CDC work queues.

    ``_destination`` walks links from sink to source. Its memo avoids resolving
    shared composite ports repeatedly, while ``_resolving`` detects a direct
    recursive link. CDC destinations are recorded as pending boundaries and
    converted into routes after producer and consumer domains are known.
    """

    def __init__(self, root: Pipeline) -> None:
        self.root = root
        self._pending: dict[str, tuple[Pipeline, str, Link, str]] = {}
        self._resolving: set[tuple[str, str]] = set()
        self._resolved: dict[tuple[str, str], str] = {}
        self._links_by_destination: dict[int, dict[str, tuple[int, Link] | None]] = {}
        self._link_ids: dict[tuple[str, int], str] = {}
        self.signal_types: dict[str, PortType] = {}

    def resolve(self) -> ResolvedPipeline:
        """Build the named graph first, then derive calls and CDC routes."""
        root = self.root
        prefix = f"{root.parent.path}." if root.parent is not None else ""
        nodes = {node.path.removeprefix(prefix): node for node in root.walk()}
        self._link_ids = _assign_link_ids(nodes)
        struct_types = collect_struct_types(nodes.values())
        domain_configs: dict[str | None, dict[str, Any]] = {}
        calls: tuple[_Call, ...] = ()
        calls_by_domain: dict[str | None, list[_Call]] = {}
        producer_domains: dict[str, str | None] = {}
        outputs: dict[str, str] = {}
        consumers: dict[str, list[_Call]] = {}
        routes: list[_Route] = []
        resolution_error = None
        try:
            domain_configs = _collect_domain_configs(nodes)
            self.signal_types.update({
                f"in.{port}": self._port_type(root, f"in.{port}", source=True)
                for port in root.input_ports
            })
            calls = tuple(self._collect(nodes, domain_configs))
            for call in calls:
                calls_by_domain.setdefault(call.domain, []).append(call)
                for signal in dict.fromkeys(call.inputs):
                    consumers.setdefault(signal, []).append(call)
                for signal in call.outputs:
                    producer_domains[signal] = call.domain
            outputs = {port: self._destination(root, root.id, f"out.{port}")
                       for port in root.output_ports}
            routes = self._resolve_routes(producer_domains, consumers)
            unknown_units = set(root.signal_units) - set(self.signal_types)
            if unknown_units:
                raise ValueError(f"Units reference unknown signals: {sorted(unknown_units)}")
        except ValueError as exc:
            resolution_error = str(exc)

        return ResolvedPipeline(
            root=root,
            nodes=nodes,
            links=tuple(self._resolved_links(nodes, routes)),
            struct_types=struct_types,
            boundary_cdc=root.boundary_cdc,
            domain_configs=domain_configs,
            signal_units=dict(root.signal_units),
            signal_types=self.signal_types,
            calls=calls,
            calls_by_domain={name: tuple(group) for name, group in calls_by_domain.items()},
            producer_domains=producer_domains,
            consumers=consumers,
            routes=routes,
            outputs=outputs,
            resolution_error=resolution_error,
        )

    def _resolved_links(self, nodes: dict[str, Node], routes: list[_Route]) -> Iterator[ResolvedLink]:
        routes_by_link = {route.link_id: route for route in routes}
        for path, node in nodes.items():
            if not isinstance(node, Pipeline):
                continue
            for index, link in enumerate(node.links):
                link_id = self._link_ids[path, index]
                destination = self._resolved.get((path, link.destination))
                source = destination
                channel_id = None
                if link.cdc is not None:
                    channel_id = cdc_channel_id(link_id)
                    route = routes_by_link.get(link_id)
                    source = route.source if route is not None else None
                yield ResolvedLink(
                    id=link_id,
                    source_endpoint=f"{path}.{link.source}",
                    destination_endpoint=f"{path}.{link.destination}",
                    cdc=link.cdc,
                    channel_id=channel_id,
                    source_signal=source,
                    destination_signal=destination,
                    boundary=link.boundary,
                )

    def _resolve_routes(self, producers: dict[str, str | None],
                        consumers_by_signal: dict[str, list[_Call]]) -> list[_Route]:
        links: list[tuple[str, str, str, Link, str]] = []
        domains = producers.copy()
        while self._pending:
            route_id, (model, prefix, link, link_id) = self._pending.popitem()
            source = self._source(model, prefix, link.source)
            consumers = {call.domain for call in consumers_by_signal.get(route_id, [])}
            if len(consumers) != 1:
                raise ValueError(f"CDC link {route_id} must feed one execution domain")
            domains[route_id] = consumers.pop()
            links.append((route_id, source, prefix, link, link_id))

        routes: list[_Route] = []
        for route_id, source, prefix, link, link_id in links:
            config = link.cdc
            assert config is not None
            consumer = domains[route_id]
            if source not in domains:
                if not source.startswith("in.") or link.boundary != "model":
                    raise ValueError(f"CDC source {source} needs a producer node or channel")
                if config.type == "unit_delay":
                    raise ValueError(f"CDC {route_id}: unit_delay requires a producer tick")
                if isinstance(config.domain, str) and config.domain != consumer:
                    raise ValueError(f"CDC {route_id}: buffered input must use consumer domain {consumer!r}")
            routes.append(_Route(
                id=route_id, link_id=link_id, channel_id=cdc_channel_id(link_id),
                source=source, destination=route_id, config=config,
                producer=domains.get(source), consumer=consumer,
                source_endpoint=f"{prefix}.{link.source}", destination_endpoint=f"{prefix}.{link.destination}",
            ))
        return sorted(routes, key=lambda route: route.id)

    def _placement(self, node: Node) -> tuple[str | None, str | None]:
        domain, unit = node.domain, node.unit
        parent = node.parent
        while parent is not None and (domain is None or unit is None):
            if domain is None:
                domain = parent.domain
            if unit is None:
                unit = parent.unit
            parent = parent.parent
        if domain is None and len(self.root.domains) == 1:
            domain = next(iter(self.root.domains))
        return domain, unit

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
        """Return the signal that supplies an endpoint, following composites.

        A non-boundary CDC link substitutes a named channel signal for its
        source. The actual route is deferred because its producer and consumer
        domains are not both known until all node calls have been collected.
        """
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
            external_policy = (model is self.root and link.boundary == "model"
                               and link.source.startswith("in.")
                               and link.cdc is not None and link.cdc.domain is None)
            if link.cdc is not None and not external_policy:
                link_id = self._link_ids[prefix, index]
                signal = f"cdc:{link_id}"
                self.signal_types[signal] = destination_type
                self._pending[signal] = (model, prefix, link, link_id)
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
        """Trace a source through nested pipeline inputs to its defining signal."""
        name, separator, port = endpoint.partition(".")
        if not separator or not port:
            raise ValueError(f"Invalid endpoint {prefix}.{endpoint}")
        if name == "in":
            if port not in model.input_ports:
                raise ValueError(f"Unknown input {prefix}.{endpoint}")
            if model is self.root:
                return f"in.{port}"
            parent = model.parent
            assert parent is not None
            parent_path = prefix.rpartition(".")[0]
            return self._destination(parent, parent_path, f"{model.id}.{port}")
        child = model.children.get(name)
        if child is None or port not in child.output_ports:
            raise ValueError(f"Unknown output {prefix}.{endpoint}")
        path = f"{prefix}.{name}"
        if isinstance(child, Pipeline):
            return self._destination(child, path, f"out.{port}")
        return f"{path}.{port}"

    def _collect(self, nodes: dict[str, Node], domain_configs: Mapping[str | None, object]) -> Iterator[_Call]:
        for path, node in nodes.items():
            if isinstance(node, Pipeline):
                _check_domain(path, node.domain, domain_configs)
                continue
            domain, unit = self._placement(node)
            _check_domain(path, domain, domain_configs)
            parent = node.parent
            assert parent is not None
            prefix = path.rpartition(".")[0]
            inputs = tuple(self._destination(parent, prefix, f"{node.id}.{port}")
                           for port in node.input_ports)
            outputs = tuple(f"{path}.{port}" for port in node.output_ports)
            for port, signal in zip(node.output_ports, outputs):
                self.signal_types[signal] = self._port_type(parent, f"{node.id}.{port}", source=True)
            yield _Call(path, node, inputs, outputs, domain, unit)
