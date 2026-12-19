"""Build executable node trees from decoded schemas and composite templates."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from typing import Any

from ..models.build import TypeLookup
from ..models.ports import StructType
from ..models.schema import NodeSpec
from ..runtime.nodes import CsNode, Node, Pipeline


@dataclass(frozen=True)
class _BuildContext:
    """Immutable inherited inputs for one recursive composite expansion.

    ``replace`` creates a child context instead of mutating its parent, so a
    nested override or domain cannot leak into sibling composites.
    """
    resolve_type: TypeLookup
    library: Mapping[str, NodeSpec]
    stack: tuple[str, ...] = ()
    domain: str | None = None
    unit: str | None = None
    types: Mapping[str, StructType] = field(default_factory=dict)


def _override_children(children: tuple[NodeSpec, ...], overrides: Mapping[str, Any]) -> tuple[NodeSpec, ...]:
    by_id = {child.id: child for child in children}
    for path, value in overrides.items():
        name, separator, parameter_path = path.partition(".")
        if not separator or name not in by_id or not parameter_path:
            raise ValueError(f"Unknown composite parameter {path!r}")
        child = by_id[name]
        by_id[name] = replace(child, params={**child.params, parameter_path: value})
    return tuple(by_id[child.id] for child in children)


def _build_operator(spec: NodeSpec, type_name: str, resolve_type: TypeLookup) -> Node:
    operator = resolve_type(type_name)
    if operator is None:
        raise ValueError(f"Unknown node type {type_name!r} for {spec.id!r}")

    params = dict(spec.params)
    state = dict(spec.state_init)
    for alias, state_key in operator.initial_aliases.items():
        if alias in params:
            state.setdefault(state_key, params.pop(alias))
    unknown_params = params.keys() - set(operator.parameter_names)
    unknown_state = state.keys() - operator.initial_fields.keys()
    if unknown_params:
        raise ValueError(f"Unknown parameters for {type_name}: {sorted(unknown_params)}")
    if unknown_state:
        raise ValueError(f"Unknown state for {type_name}: {sorted(unknown_state)}")
    initial = {operator.initial_fields[field]: value for field, value in state.items()}
    node = operator(spec.id, **params, **initial)
    if node.type_name != type_name:
        node.type_name = type_name
    return node


def _check_connections(node: Pipeline) -> None:
    destinations = {link.destination for link in node.links}
    for child in node.children.values():
        for port in child.input_ports:
            if f"{child.id}.{port}" not in destinations:
                raise ValueError(f"Unconnected input {node.id}.{child.id}.{port}")
    for port in node.output_ports:
        if f"out.{port}" not in destinations:
            raise ValueError(f"Unconnected output {node.id}.{port}")


def _build_cs_node(spec: NodeSpec, definition: NodeSpec) -> CsNode:
    params = {**definition.params, **spec.params}
    state_init = {**definition.state_init, **spec.state_init}
    unknown_params = set(params) - set(definition.params)
    unknown_state = set(state_init) - set(definition.state_init)
    if unknown_params:
        raise ValueError(f"Unknown parameters for {definition.id}: {sorted(unknown_params)}")
    if unknown_state:
        raise ValueError(f"Unknown state for {definition.id}: {sorted(unknown_state)}")
    return CsNode(spec.id, definition.id, definition.inputs, definition.outputs,
                  params, state_init)


def _build(spec: NodeSpec, context: _BuildContext) -> Node:
    """Build a leaf through ``TypeLookup`` or recursively expand a composite."""
    type_name = spec.type
    base = context.library.get(type_name) if type_name is not None else None
    if type_name is not None and base is not None and base.nodes is None:
        node = _build_cs_node(spec, base)
        node.oid = spec.oid
        node.domain, node.unit = spec.domain or context.domain, spec.unit or context.unit
        node.labels = spec.labels
        return node
    if type_name is not None and spec.nodes is None and base is None:
        node = _build_operator(spec, type_name, context.resolve_type)
        node.oid = spec.oid
        node.domain, node.unit = spec.domain or context.domain, spec.unit or context.unit
        node.labels = spec.labels
        return node

    stack = context.stack
    if type_name is not None:
        if type_name in stack:
            raise ValueError(f"Cyclic composite type: {' -> '.join((*stack, type_name))}")
        stack = (*stack, type_name)
    # A named library composite is the template; inline children and links
    # extend it, while params are applied as child-path overrides below.
    base = base or spec
    children, links = base.nodes or (), base.links
    if base is not spec:
        children += spec.nodes or ()
        links += spec.links
    overrides = {**base.params, **spec.params}
    if overrides:
        children = _override_children(children, overrides)

    available_types = dict(context.types)
    for dtype in (*base.types.values(), *spec.types.values()):
        if available_types.setdefault(dtype.name, dtype) != dtype:
            raise ValueError(f"Conflicting definitions of signal type {dtype.name!r}")
    inputs = {port: available_types.get(name, name) for port, name in {**base.inputs, **spec.inputs}.items()}
    outputs = {port: available_types.get(name, name) for port, name in {**base.outputs, **spec.outputs}.items()}
    node = Pipeline(spec.id, inputs, outputs)
    node.oid = spec.oid
    node.type_name = type_name or spec.id
    node.domain = spec.domain or base.domain or context.domain
    node.unit = spec.unit or base.unit or context.unit
    node.labels = spec.labels
    node.events = spec.events
    node.domains.update(deepcopy(base.domains))
    # Pass inherited values by making a child context. Shared templates and
    # sibling branches remain unchanged when one branch overrides a value.
    child_context = replace(context, stack=stack, domain=node.domain, unit=node.unit, types=available_types)
    for child in children:
        node.add(_build(child, child_context))
    for link in links:
        node.connect(link.source, link.destination, cdc=link.cdc,
                     boundary=link.boundary, link_id=link.link_id)
    _check_connections(node)
    return node


def build_pipeline(spec: NodeSpec, *, resolve_type: TypeLookup,
                   library: Mapping[str, NodeSpec] | None = None) -> Pipeline:
    """Instantiate a root Pipeline from validated schema records.

    Composite definitions are expanded into fresh child instances. The
    application-provided lookup resolves leaf operator names; returning
    ``None`` makes an unknown name an explicit build error.
    """
    schemas = {**(library or {}), spec.id: spec}
    model = _build(spec, _BuildContext(resolve_type, schemas))
    if not isinstance(model, Pipeline):
        raise ValueError("Root schema must be a pipeline")
    model.signal_units = deepcopy(spec.units)
    oid_assigned = [node.oid is not None for node in model.walk()]
    if any(oid_assigned) and not all(oid_assigned):
        raise ValueError("OID must be assigned to every node when used in a model")
    return model
