from __future__ import annotations

import json
import math
from typing import Any


def load_json_document(text: str) -> Any:
    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r}")
            result[key] = value
        return result

    def reject_nonfinite(token: str) -> None:
        raise ValueError(f"JSON number {token} must be a finite number")

    return json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_nonfinite)


def _object(value: Any, label: str, allowed: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    unknown = value.keys() - allowed
    if unknown:
        raise ValueError(f"{label} has unknown fields: {sorted(unknown)}")
    return value


def _name(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value or value.strip() != value or "." in value:
        raise ValueError(f"{label} must be a non-empty name without dots or surrounding spaces")


def _ports(raw: Any, label: str) -> None:
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object of port names and types")
    for name, dtype in raw.items():
        _name(name, f"{label} port")
        if not isinstance(dtype, str):
            raise ValueError(f"{label}.{name} type must be a string")


NODE_FIELDS = {"id", "type", "domain", "unit", "params", "state_init", "in", "out",
               "ports", "nodes", "children", "links"}


def _node(raw: Any, label: str) -> None:
    item = _object(raw, label, NODE_FIELDS)
    _name(item.get("id"), f"{label}.id")
    for field in ("type", "domain", "unit"):
        if field in item:
            _name(item[field], f"{label}.{field}")
    if "nodes" in item and "children" in item:
        raise ValueError(f"{label} cannot contain both nodes and children")
    if "ports" in item:
        ports = _object(item["ports"], f"{label}.ports", {"in", "out"})
        if "in" in item or "out" in item:
            raise ValueError(f"{label} cannot mix ports with in/out")
    else:
        ports = item
    for field in ("in", "out"):
        _ports(ports.get(field, {}), f"{label}.{field}")
    for field in ("params", "state_init"):
        values = item.get(field, {})
        if not isinstance(values, dict) or any(not isinstance(key, str) or not key for key in values):
            raise ValueError(f"{label}.{field} must be an object with non-empty string keys")
    children = item.get("nodes", item.get("children", []))
    if not isinstance(children, list):
        raise ValueError(f"{label}.nodes must be an array")
    ids: set[str] = set()
    for index, child in enumerate(children):
        child_label = f"{label}.nodes[{index}]"
        _node(child, child_label)
        if child["id"] in ids:
            raise ValueError(f"{label} has duplicate node ID {child['id']!r}")
        ids.add(child["id"])
    links = item.get("links", [])
    if not isinstance(links, list):
        raise ValueError(f"{label}.links must be an array")
    for index, link in enumerate(links):
        link_label = f"{label}.links[{index}]"
        spec = _object(link, link_label, {"from", "to", "cdc", "interface", "delay", "init"})
        for field in ("from", "to"):
            if not isinstance(spec.get(field), str) or not spec[field]:
                raise ValueError(f"{link_label}.{field} must be a non-empty endpoint")
        if sum(field in spec for field in ("cdc", "interface", "delay")) > 1:
            raise ValueError(f"{link_label} must use only one CDC form")
        if "init" in spec and "delay" not in spec:
            raise ValueError(f"{link_label}.init requires delay")
        if "delay" in spec and (type(spec["delay"]) is not int or spec["delay"] < 1):
            raise ValueError(f"{link_label}.delay must be a positive integer")
        if "init" in spec and (isinstance(spec["init"], bool) or
                               not isinstance(spec["init"], (int, float)) or
                               not math.isfinite(spec["init"])):
            raise ValueError(f"{link_label}.init must be a finite number")
        cdc = spec.get("cdc", spec.get("interface"))
        if cdc is not None:
            cfg = {"type": cdc} if isinstance(cdc, str) else _object(
                cdc, f"{link_label}.cdc", {"type", "init", "capacity"})
            ctype = cfg.get("type", "zoh")
            if ctype not in ("zoh", "latch", "unit_delay", "fifo", "pulse"):
                raise ValueError(f"{link_label}.cdc has unknown type {ctype!r}")
            if "capacity" in cfg and (type(cfg["capacity"]) is not int or cfg["capacity"] < 1):
                raise ValueError(f"{link_label}.cdc.capacity must be a positive integer")
            if "init" in cfg and (isinstance(cfg["init"], bool) or
                                  not isinstance(cfg["init"], (int, float)) or
                                  not math.isfinite(cfg["init"])):
                raise ValueError(f"{link_label}.cdc.init must be a finite number")


def validate_schema_document(raw: Any) -> None:
    root = _object(raw, "schema", NODE_FIELDS | {"version", "domains"})
    if "version" in root and (type(root["version"]) is not int or root["version"] != 1):
        raise ValueError("schema.version must be 1")
    _node({key: value for key, value in root.items() if key not in ("version", "domains")}, "schema")
    domains = root.get("domains", {})
    if not isinstance(domains, dict):
        raise ValueError("schema.domains must be an object")
    for name, value in domains.items():
        _name(name, "schema domain")
        label = f"schema.domains.{name}"
        spec = _object(value, label, {"mode", "dt", "min_dt", "max_dt"})
        if "mode" in spec and not isinstance(spec["mode"], str):
            raise ValueError(f"{label}.mode must be a string")
        for field in ("dt", "min_dt", "max_dt"):
            if field in spec and (isinstance(spec[field], bool) or
                                  not isinstance(spec[field], (int, float))):
                raise ValueError(f"{label}.{field} must be a number")
