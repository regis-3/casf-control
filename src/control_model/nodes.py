"""Runtime node contracts and ownership of the executable tree."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from .models.ports import PortType, Signal
from .models.schema import BoundaryCdc, CdcSpec, Link


class Node:
    """Base class for model objects with ports and optional runtime state."""

    type_name: str | None = None
    input_ports: tuple[str, ...] = ()
    output_ports: tuple[str, ...] = ()
    input_types: Mapping[str, PortType] = {}
    output_types: Mapping[str, PortType] = {}
    state_float_type = "f64"
    parameter_names: tuple[str, ...] = ()
    nonnegative_parameters: tuple[str, ...] = ()
    initial_aliases: Mapping[str, str] = {}
    initial_fields: Mapping[str, str] = {}

    def __init__(self, id: str) -> None:
        if not id or "." in id:
            raise ValueError("Node ID must be nonempty and cannot contain '.'")
        self.id = id
        self.parent: Pipeline | None = None
        self.children: dict[str, Node] = {}
        self.domain: str | None = None
        self.unit: str | None = None
        self.input_types = {port: self.input_types.get(port, "f32") for port in self.input_ports}
        self.output_types = {port: self.output_types.get(port, "f32") for port in self.output_ports}

    @property
    def path(self) -> str:
        return self.id if self.parent is None else f"{self.parent.path}.{self.id}"

    def walk(self) -> Iterator[Node]:
        yield self
        for child in self.children.values():
            yield from child.walk()

    def step(self, *inputs: Signal, dt: float) -> Signal | tuple[Signal, ...] | None:
        """Consume inputs in port order and return values in output port order."""
        raise NotImplementedError

    def snapshot(self) -> Any:
        """Return the mutable state needed to roll back this node."""
        return None

    def restore(self, snapshot: Any) -> None:
        """Restore the state returned by snapshot."""
        if snapshot is not None:
            raise ValueError(f"{self.id} has no state")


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
        if inputs is not None and set(inputs) != set(node.input_ports):
            raise ValueError(f"{node.id} requires inputs {node.input_ports}")
        self.children[node.id] = node
        node.parent = self
        if inputs is not None:
            for port, source in inputs.items():
                self.connect(source, f"{node.id}.{port}")
        return node

    def connect(self, source: str, destination: str,
                *, cdc: CdcSpec | Mapping[str, Any] | None = None) -> None:
        self._ensure_mutable()
        if any(link.destination == destination for link in self.links):
            raise ValueError(f"Multiple links to {destination!r}")
        spec = CdcSpec.from_mapping(cdc) if isinstance(cdc, Mapping) else cdc
        self.links.append(Link(source, destination, spec))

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
