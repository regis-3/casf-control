"""Extract graph diagnostics and configuration from executable nodes."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .graph import build_pipeline_signal_graph
from .graph import collect_struct_types as collect_struct_types
from .models.graph import PipelineSignalGraph
from .nodes import Node, Pipeline


def expanded_graph(model: Pipeline | PipelineSignalGraph) -> dict[str, Any]:
    """Describe hierarchy, resolved signals, and channels for visualization."""
    graph = build_pipeline_signal_graph(model) if isinstance(model, Pipeline) else model
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []

    for path, node in graph.nodes.items():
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

    routes = {route.channel_id: route for route in graph.routes}
    for link in graph.links:
        config = link.cdc.to_dict() if link.cdc is not None else None
        entry: dict[str, Any] = {
            "id": link.id, "from": link.source_endpoint, "to": link.destination_endpoint,
            "cdc": config, "source_signal": link.source_signal, "destination_signal": link.destination_signal,
        }
        links.append(entry)
        if link.channel_id is not None:
            entry["channel_id"] = link.channel_id
            channel = {"id": link.channel_id, "link": link.id, "config": deepcopy(config)}
            route = routes.get(link.channel_id)
            if route is not None:
                channel.update({
                    "source_signal": route.source, "destination_signal": route.destination,
                    "producer_domain": route.producer, "consumer_domain": route.consumer,
                })
            channels.append(channel)

    result: dict[str, Any] = {"nodes": nodes, "links": links, "channels": channels}
    if graph.struct_types:
        result["types"] = {name: dict(dtype.fields) for name, dtype in graph.struct_types.items()}
    if graph.boundary_cdc:
        result["boundary_cdc"] = [entry.to_dict() for entry in graph.boundary_cdc]
    if graph.resolution_error is not None:
        result["resolution_error"] = graph.resolution_error
    return result


def operator_config(node: Node) -> tuple[dict[str, Any], dict[str, Any]]:
    params = {field: getattr(node, field) for field in node.parameter_names}
    initial = {field: getattr(node, attribute) for field, attribute in node.initial_fields.items()}
    return params, initial
