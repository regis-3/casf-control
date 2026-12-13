"""Extract graph diagnostics and configuration from executable nodes."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .models.ports import StructType
from .nodes import Node, Pipeline


def collect_struct_types(model: Pipeline) -> dict[str, StructType]:
    types: dict[str, StructType] = {}
    for node in model.walk():
        for dtype in (*node.input_types.values(), *node.output_types.values()):
            if isinstance(dtype, StructType) and types.setdefault(dtype.name, dtype) != dtype:
                raise ValueError(f"Conflicting definitions of signal type {dtype.name!r}")
    return types


def expanded_graph(model: Pipeline) -> dict[str, Any]:
    """Expose every composite, leaf, port link, and CDC annotation by stable path."""
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []
    prefix = f"{model.parent.path}." if model.parent is not None else ""

    for node in model.walk():
        path = node.path.removeprefix(prefix)
        composite = isinstance(node, Pipeline)
        params, initial = (None, None) if composite or node.type_name is None else operator_config(node)
        nodes.append({"path": path, "parent": path.rpartition(".")[0] or None,
                      "id": node.id, "type": node.type_name,
                      "kind": "pipeline" if composite else "operator",
                      "inputs": node.input_ports, "outputs": node.output_ports,
                      "input_types": {port: str(dtype) for port, dtype in node.input_types.items()},
                      "output_types": {port: str(dtype) for port, dtype in node.output_types.items()},
                      "domain": node.domain, "unit": node.unit,
                      "state": None if composite else deepcopy(node.snapshot()),
                      "state_init": initial, "params": params})
        if isinstance(node, Pipeline):
            for index, link in enumerate(node.links):
                link_id = f"{path}:link:{index}"
                entry = {"id": link_id, "from": f"{path}.{link.source}",
                         "to": f"{path}.{link.destination}",
                         "cdc": link.cdc.to_dict() if link.cdc is not None else None}
                links.append(entry)
                if entry["cdc"] is not None:
                    channels.append({"id": f"{link_id}:cdc", "link": link_id,
                                     "config": deepcopy(entry["cdc"])})
    graph: dict[str, Any] = {"nodes": nodes, "links": links, "channels": channels}
    types = collect_struct_types(model)
    if types:
        graph["types"] = {name: dict(dtype.fields) for name, dtype in types.items()}
    if model.boundary_cdc:
        graph["boundary_cdc"] = [entry.to_dict() for entry in model.boundary_cdc]
    return graph


def operator_config(node: Node) -> tuple[dict[str, Any], dict[str, Any]]:
    params = {field: getattr(node, field) for field in node.parameter_names}
    initial = {field: getattr(node, attribute) for field, attribute in node.initial_fields.items()}
    return params, initial
