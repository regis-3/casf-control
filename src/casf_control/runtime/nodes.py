"""Runtime node contracts and ownership of the executable tree."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from ..models.ports import PortType, SignalValue
from ..models.schema import BoundaryCdc, CdcSpec, Link, LinkBoundary

if TYPE_CHECKING:
    from .execution import ExecutionSession


class Node:
    """Base class for model objects with ports and optional runtime state."""

    type_name: str | None = None
    input_ports: tuple[str, ...] = ()
    output_ports: tuple[str, ...] = ()
    input_types: Mapping[str, PortType] = {}
    output_types: Mapping[str, PortType] = {}
    state_float_type = "f64"
    parameter_names: tuple[str, ...] = ()
    # Writable f32 parameters that the owning session can update and checkpoint.
    runtime_parameter_names: tuple[str, ...] = ()
    nonnegative_parameters: tuple[str, ...] = ()
    initial_aliases: Mapping[str, str] = {}
    initial_fields: Mapping[str, str] = {}

    def __init__(self, id: str) -> None:
        if not id or "." in id:
            raise ValueError("Node ID must be nonempty and cannot contain '.'")
        self.id = id
        self.oid: int | None = None
        self.parent: Pipeline | None = None
        self.children: dict[str, Node] = {}
        self.domain: str | None = None
        self.unit: str | None = None
        self.labels: tuple[str, ...] = ()
        self.signal_units: dict[str, str] = {}
        self.events: tuple[str, ...] = ()
        self.input_types = {port: self.input_types.get(port, "f32") for port in self.input_ports}
        self.output_types = {port: self.output_types.get(port, "f32") for port in self.output_ports}

    @property
    def path(self) -> str:
        return self.id if self.parent is None else f"{self.parent.path}.{self.id}"

    @property
    def oid_path(self) -> tuple[int, ...] | None:
        """Return the hierarchical numeric address when every segment is assigned."""
        nodes: list[Node] = []
        current: Node | None = self
        while current is not None:
            nodes.append(current)
            current = current.parent
        values = tuple(node.oid for node in reversed(nodes))
        return None if any(value is None for value in values) else tuple(value for value in values if value is not None)

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children.values():
            yield from child.walk()

    def start(self, *, history_limit: int | None = None, trace_nodes: bool = True) -> ExecutionSession:
        """Start an independent run from this node or subtree.

        The copied tree inherits domain/unit context from its ancestors, but
        runtime state, channels, and checkpoints belong to the new session.
        The authored tree is not bound to that session.
        """
        from .execution import ExecutionSession

        contexts: list[Pipeline] = []
        parent = self.parent
        while parent is not None:
            contexts.append(parent)
            parent = parent.parent
        model = deepcopy(self, {id(self.parent): None})
        if model.domain is None:
            model.domain = next((context.domain for context in contexts if context.domain is not None), None)
        if model.unit is None:
            model.unit = next((context.unit for context in contexts if context.unit is not None), None)
        domains = {name: config for context in reversed(contexts) for name, config in context.domains.items()}
        if isinstance(model, Pipeline):
            pipeline = model
            domains.update(pipeline.domains)
        else:
            pipeline = Pipeline(model.id, model.input_types, model.output_types)
            pipeline.add(model, inputs={port: f"in.{port}" for port in model.input_ports})
            for port in model.output_ports:
                pipeline.expose(port, f"{model.id}.{port}")
        pipeline.domains = deepcopy(domains)
        for node in pipeline.walk():
            if isinstance(node, Pipeline):
                node._frozen = node._session_bound = False
        return ExecutionSession(pipeline, history_limit=history_limit, trace_nodes=trace_nodes)

    def step(self, *inputs: SignalValue, dt: float) -> SignalValue | tuple[SignalValue, ...] | None:
        """Consume inputs in port order and return values in output port order."""
        raise NotImplementedError

    def snapshot(self) -> Any:
        """Return the mutable state needed to roll back this node."""
        return None

    def restore(self, snapshot: Any) -> None:
        """Restore the state returned by snapshot."""
        if snapshot is not None:
            raise ValueError(f"{self.id} has no state")


class CsNode(Node):
    """A node whose executable implementation is supplied by its target."""

    def __init__(self, id: str, type_name: str, inputs: Mapping[str, PortType],
                 outputs: Mapping[str, PortType], params: Mapping[str, Any],
                 state_init: Mapping[str, Any]) -> None:
        super().__init__(id)
        self.type_name = type_name
        self.input_ports = tuple(inputs)
        self.output_ports = tuple(outputs)
        self.input_types = dict(inputs)
        self.output_types = dict(outputs)
        self.parameter_names = tuple(params)
        self.runtime_parameter_names = tuple(params)
        self.initial_fields = {name: name for name in state_init}
        for name, value in params.items():
            setattr(self, name, value)
        for name, value in state_init.items():
            setattr(self, name, value)

    def step(self, *inputs: SignalValue, dt: float) -> SignalValue | tuple[SignalValue, ...] | None:
        raise RuntimeError(f"{self.type_name} has no implementation in this environment")

    def snapshot(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in self.initial_fields}

    def restore(self, snapshot: Mapping[str, Any]) -> None:
        if set(snapshot) != set(self.initial_fields):
            raise ValueError(f"Snapshot does not match {self.id}")
        for name, value in snapshot.items():
            setattr(self, name, value)


class Pipeline(Node):
    """A composite node: owns children and named connections, but no executor."""

    def __init__(self, id: str, inputs: tuple[str, ...] | Mapping[str, PortType],
                 outputs: tuple[str, ...] | Mapping[str, PortType]) -> None:
        super().__init__(id)
        self.input_ports = tuple(inputs)
        self.output_ports = tuple(outputs)
        if len(set(inputs)) != len(inputs) or len(set(outputs)) != len(outputs):
            raise ValueError("Duplicate pipeline port")
        self.input_types = dict(inputs) if isinstance(inputs, Mapping) else dict.fromkeys(inputs, "f32")
        self.output_types = dict(outputs) if isinstance(outputs, Mapping) else dict.fromkeys(outputs, "f32")
        self.links: list[Link] = []
        self.domains: dict[str | None, Any] = {}
        self.boundary_cdc: tuple[BoundaryCdc, ...] = ()
        self._frozen = False
        self._session_bound = False

    def _ensure_mutable(self) -> None:
        if self._frozen:
            raise RuntimeError("Pipeline is already bound to an execution session")

    def add(self, node: Node, *, inputs: Mapping[str, str] | None = None) -> Node:
        self._ensure_mutable()
        if node.parent is not None or node is self:
            raise ValueError("A node must have exactly one parent")
        parent: Pipeline | None = self
        while parent is not None:
            if parent is node:
                raise ValueError("Pipeline ownership cannot contain a cycle")
            parent = parent.parent
        if node.id in self.children:
            raise ValueError(f"Duplicate node ID: {node.id}")
        if node.oid is not None and any(child.oid == node.oid for child in self.children.values()):
            raise ValueError(f"Duplicate node OID in {self.path}: {node.oid}")
        if inputs is not None and set(inputs) != set(node.input_ports):
            raise ValueError(f"{node.id} requires inputs {node.input_ports}")
        self.children[node.id] = node
        node.parent = self
        if inputs is not None:
            for port, source in inputs.items():
                self.connect(source, f"{node.id}.{port}")
        return node

    def connect(self, source: str, destination: str,
                *, cdc: CdcSpec | Mapping[str, Any] | None = None,
                boundary: LinkBoundary | None = None, link_id: str | None = None) -> None:
        self._ensure_mutable()
        if any(link.destination == destination for link in self.links):
            raise ValueError(f"Multiple links to {destination!r}")
        spec = CdcSpec.from_mapping(cdc) if isinstance(cdc, Mapping) else cdc
        self.links.append(Link(source, destination, spec, boundary=boundary, link_id=link_id))

    def expose(self, port: str, source: str) -> None:
        self._ensure_mutable()
        if port not in self.output_ports:
            raise ValueError(f"Unknown pipeline output: {port}")
        self.connect(source, f"out.{port}")

    def freeze(self) -> None:
        self._frozen = True
        for child in self.children.values():
            if isinstance(child, Pipeline):
                child.freeze()

    def snapshot(self) -> dict[str, Any]:
        return {name: node.snapshot() for name, node in self.children.items()}

    def restore(self, snapshot: Mapping[str, Any]) -> None:
        if set(snapshot) != set(self.children):
            raise ValueError("Snapshot does not match pipeline children")
        for name, node in self.children.items():
            node.restore(snapshot[name])
