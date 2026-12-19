"""Read and write the versioned JSON representation of a model.

The document stores the expanded tree, types, links, domains, parameters, and
initial state. Use ExecutionSession.snapshot() to capture a running model.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..graph.builder import build_pipeline
from ..models.build import TypeLookup
from ..graph.export import operator_config
from ..models.schema import BoundaryCdc, CdcSpec, NodeSpec
from ..runtime.nodes import Node, Pipeline
from ..graph.resolver import collect_struct_types
from .schema_format import parse_json

MODEL_FORMAT = "casf-model"
MODEL_VERSION = 1

_BOUNDARY_FIELDS = {
    "direction", "port", "source", "destination", "producer_domain", "consumer_domain", "dtype", "config",
}


def _encode(node: Node) -> dict[str, Any]:
    result: dict[str, Any] = {"id": node.id}
    if node.oid is not None:
        result["oid"] = node.oid
    if isinstance(node, Pipeline):
        if node.parent is not None:
            result["type"] = node.type_name or "Pipeline"
        result["in"] = {port: str(dtype) for port, dtype in node.input_types.items()}
        result["out"] = {port: str(dtype) for port, dtype in node.output_types.items()}
        result["nodes"] = [_encode(child) for child in node.children.values()]
        result["links"] = [link.to_dict() for link in node.links]
        if node.domains:
            result["domains"] = node.domains
    else:
        if not node.type_name:
            raise ValueError(f"Node {node.id!r} has no type name")
        result["type"] = node.type_name
        params, initial = operator_config(node)
        if params:
            result["params"] = params
        if initial:
            result["state_init"] = initial
    if node.domain is not None:
        result["domain"] = node.domain
    if node.unit is not None:
        result["unit"] = node.unit
    if node.labels:
        result["labels"] = list(node.labels)
    if node.events:
        result["events"] = list(node.events)
    return result


def serialize_model(model: Pipeline) -> str:
    """Return canonical UTF-8 JSON for the complete, expanded model definition."""
    if not isinstance(model, Pipeline) or model.parent is not None:
        raise ValueError("Only a root Pipeline can be serialized")
    contents = _encode(model)
    types = collect_struct_types(model.walk())
    if types:
        contents["types"] = {name: dict(dtype.fields) for name, dtype in types.items()}
    document = {"format": MODEL_FORMAT, "version": MODEL_VERSION, "model": contents}
    if model.boundary_cdc:
        document["boundary_cdc"] = [entry.to_dict() for entry in model.boundary_cdc]
    return json.dumps(document, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False)


def deserialize_model(text: str | bytes, *, resolve_type: TypeLookup) -> Pipeline:
    """Create independent node instances from a portable model document."""
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    return _decode_document(parse_json(text, "model document"), resolve_type)


def _decode_boundary(item: Any, model: Pipeline) -> BoundaryCdc:
    if not isinstance(item, dict) or item.keys() != _BOUNDARY_FIELDS or not isinstance(item["config"], dict):
        raise ValueError("Invalid boundary CDC descriptor")
    port = item["port"]
    types = model.input_types if item["direction"] == "input" else model.output_types
    dtype = types.get(port) if isinstance(port, str) else None
    if dtype is None or str(dtype) != item["dtype"]:
        raise ValueError(f"Invalid boundary CDC port {port!r}")
    return BoundaryCdc(
        direction=item["direction"], port=port, source=item["source"], destination=item["destination"],
        producer_domain=item["producer_domain"], consumer_domain=item["consumer_domain"], dtype=dtype,
        config=CdcSpec.from_mapping(item["config"]),
    )


def _decode_document(document: dict[str, Any], resolve_type: TypeLookup) -> Pipeline:
    if document.keys() - {"boundary_cdc"} != {"format", "version", "model"}:
        raise ValueError("Model document requires format, version, and model")
    if document["format"] != MODEL_FORMAT or type(document["version"]) is not int or document["version"] != MODEL_VERSION:
        raise ValueError("Unsupported model format or version")
    raw = document["model"]
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str):
        raise ValueError("Model must be a schema object with an ID")
    model = build_pipeline(NodeSpec.from_dict(raw), resolve_type=resolve_type)
    entries = document.get("boundary_cdc", [])
    if not isinstance(entries, list):
        raise ValueError("boundary_cdc must be an array")
    model.boundary_cdc = tuple(_decode_boundary(item, model) for item in entries)
    return model


def save_model(model: Pipeline, path: str | Path) -> None:
    Path(path).write_text(serialize_model(model) + "\n", encoding="utf-8")
