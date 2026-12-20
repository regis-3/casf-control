"""Extract diagnostics and configuration from a resolved pipeline."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ..models.resolved_pipeline import ResolvedPipeline
from ..runtime.nodes import Node, Pipeline
from .resolver import resolve_pipeline


def expanded_graph(model: Pipeline | ResolvedPipeline) -> dict[str, Any]:
    """Describe hierarchy, resolved signals, channels, and active domains."""
    resolved = resolve_pipeline(model) if isinstance(model, Pipeline) else model
    nodes: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []
    domains: dict[str | None, dict[str, Any]] = {
        name: {"name": name, "nodes": [call.path for call in calls],
               "incoming_channels": [], "outgoing_channels": []}
        for name, calls in resolved.calls_by_domain.items()
    }

    for path, node in resolved.nodes.items():
        composite = isinstance(node, Pipeline)
        params, initial = (None, None) if composite or node.type_name is None else operator_config(node)
        entry: dict[str, Any] = {
            "path": path, "parent": path.rpartition(".")[0] or None,
            "id": node.id, "type": node.type_name,
            "oid": node.oid,
            "oid_path": list(node.oid_path) if node.oid_path is not None else None,
            "kind": "pipeline" if composite else "operator",
            "inputs": node.input_ports, "outputs": node.output_ports,
            "input_types": {port: str(dtype) for port, dtype in node.input_types.items()},
            "output_types": {port: str(dtype) for port, dtype in node.output_types.items()},
            "domain": node.domain, "unit": node.unit,
            "state": None if composite else deepcopy(node.snapshot()),
            "state_init": initial, "params": params,
            "mutable_parameters": list(node.runtime_parameter_names),
        }
        if node.labels:
            entry["labels"] = list(node.labels)
        nodes.append(entry)

    routes = {route.channel_id: route for route in resolved.routes}
    for link in resolved.links:
        config = link.cdc.to_dict() if link.cdc is not None else None
        link_entry: dict[str, Any] = {
            "id": link.id, "from": link.source_endpoint, "to": link.destination_endpoint,
            "cdc": config, "source_signal": link.source_signal, "destination_signal": link.destination_signal,
        }
        if link.boundary is not None:
            link_entry["boundary"] = link.boundary
        links.append(link_entry)
        if link.channel_id is not None:
            link_entry["channel_id"] = link.channel_id
            channel = {"id": link.channel_id, "link": link.id, "config": deepcopy(config)}
            route = routes.get(link.channel_id)
            if route is not None:
                channel.update({
                    "source_signal": route.source, "destination_signal": route.destination,
                    "producer_domain": route.producer, "consumer_domain": route.consumer,
                })
                domains[route.consumer]["incoming_channels"].append(route.channel_id)
                if route.input_port is None:
                    domains[route.producer]["outgoing_channels"].append(route.channel_id)
            channels.append(channel)

    result: dict[str, Any] = {"nodes": nodes, "links": links, "channels": channels,
                              "domains": list(domains.values())}
    if resolved.signal_units:
        result["units"] = dict(resolved.signal_units)
    if resolved.struct_types:
        result["types"] = {name: dict(dtype.fields) for name, dtype in resolved.struct_types.items()}
    if resolved.boundary_cdc:
        result["boundary_cdc"] = [entry.to_dict() for entry in resolved.boundary_cdc]
    if resolved.resolution_error is not None:
        result["resolution_error"] = resolved.resolution_error
    return result


def export_model_descriptor(model: Pipeline | ResolvedPipeline) -> dict[str, Any]:
    """Export the actual functional model in a neutral viewer-oriented shape."""

    graph = expanded_graph(model)
    pipeline = graph["nodes"][0] if graph["nodes"] else {"path": "pipeline"}
    signals: dict[str, dict[str, Any]] = {}
    parameters: list[dict[str, Any]] = []
    for node in graph["nodes"]:
        path = node["path"]
        for port, value_type in node["input_types"].items():
            signals.setdefault(f"{path}.{port}", {
                "oid": f"{path}.{port}", "value_type": value_type, "direction": "input",
            })
        for port, value_type in node["output_types"].items():
            signals.setdefault(f"{path}.{port}", {
                "oid": f"{path}.{port}", "value_type": value_type, "direction": "output",
            })
        for name, value in (node["params"] or {}).items():
            parameters.append({
                "oid": f"{path}.{name}",
                "value": value,
                "mutable": name in node["mutable_parameters"],
            })
    return {
        "pipeline_id": pipeline["path"],
        "revision": "authored",
        "nodes": [
            {
                "oid": node["path"],
                "kind": node["kind"],
                "inputs": [f"{node['path']}.{port}" for port in node["inputs"]],
                "outputs": [f"{node['path']}.{port}" for port in node["outputs"]],
            }
            for node in graph["nodes"]
        ],
        "signals": list(signals.values()),
        "parameters": parameters,
        "links": graph["links"],
        "domains": graph["domains"],
    }


def operator_config(node: Node) -> tuple[dict[str, Any], dict[str, Any]]:
    params = {field: getattr(node, field) for field in node.parameter_names}
    initial = {field: getattr(node, attribute) for field, attribute in node.initial_fields.items()}
    return params, initial
