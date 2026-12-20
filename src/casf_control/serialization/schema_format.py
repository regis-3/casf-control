"""Parse model documents and decode them into schema records.

The parser rejects duplicate keys and non-finite numbers. The decoder checks
field names, ports, links, and nested nodes before the loader builds a tree.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

from ..models.ports import StructType, is_name
from ..models.schema import CdcSpec, Link, NodeSpec

_NODE_FIELDS = {
    "id", "oid", "type", "types", "domain", "unit", "params", "state_init", "labels",
    "in", "out", "ports", "nodes", "children", "links", "domains", "units", "events",
}


def parse_json(text: str, label: str) -> dict[str, Any]:
    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate JSON key {key!r}")
            result[key] = value
        return result

    def reject_nonfinite(token: str) -> Any:
        raise ValueError(f"JSON number {token} must be a finite number")

    data = json.loads(text, object_pairs_hook=unique_keys, parse_constant=reject_nonfinite)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {label}")
    return data


class _SchemaYamlLoader(yaml.SafeLoader):
    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[str, Any]:
        fields = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ConstructorError(None, None, "YAML keys must be strings", key_node.start_mark)
            if key in fields:
                raise ConstructorError(None, None, f"Duplicate YAML key {key!r}", key_node.start_mark)
            fields[key] = self.construct_object(value_node, deep=deep)
        return fields


def parse_yaml(text: str, label: str) -> dict[str, Any]:
    try:
        data = yaml.load(text, Loader=_SchemaYamlLoader)
        # The schema and JSON export need finite, JSON-compatible values.
        json.dumps(data, allow_nan=False)
    except (yaml.YAMLError, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid YAML in {label}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected YAML mapping in {label}")
    return data


def _object(value: Any, label: str, allowed: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    if allowed is not None:
        unknown = value.keys() - allowed
        if unknown:
            raise ValueError(f"{label} has unknown fields: {sorted(unknown)}")
    return value


def _name(value: Any, label: str) -> str:
    if not is_name(value):
        raise ValueError(f"{label} must be a non-empty name without dots or surrounding spaces")
    return value


def _ports(value: Any, label: str) -> dict[str, str]:
    ports = _object(value, label)
    for name, dtype in ports.items():
        _name(name, f"{label} port")
        if not isinstance(dtype, str):
            raise ValueError(f"{label}.{name} type must be a string")
    return dict(ports)


def _fields(value: Any, label: str) -> dict[str, Any]:
    fields = _object(value, label)
    if any(not isinstance(key, str) or not key for key in fields):
        raise ValueError(f"{label} must be an object with non-empty string keys")
    return deepcopy(fields)


def _domains(value: Any, label: str) -> dict[str, Any]:
    domains = _object(value, label)
    for name, domain_cfg in domains.items():
        _name(name, f"{label} domain")
        item_label = f"{label}.{name}"
        spec = _object(domain_cfg, item_label,
                       {"mode", "dt", "min_dt", "max_dt", "activation"})
        if "mode" in spec and not isinstance(spec["mode"], str):
            raise ValueError(f"{item_label}.mode must be a string")
        for field in ("dt", "min_dt", "max_dt"):
            if field in spec and (isinstance(spec[field], bool) or
                                  not isinstance(spec[field], (int, float))):
                raise ValueError(f"{item_label}.{field} must be a number")
        if "activation" in spec:
            activation = _object(spec["activation"], f"{item_label}.activation",
                                 {"kind", "event", "frequency_hz", "period_us"})
            kind = activation.get("kind")
            if kind not in {"manual", "clock", "event"}:
                raise ValueError(f"{item_label}.activation.kind must be manual, clock, or event")
            if "event" in activation and (not isinstance(activation["event"], str)
                                            or not activation["event"]):
                raise ValueError(f"{item_label}.activation.event must be a non-empty string")
            for field in ("frequency_hz", "period_us"):
                if field in activation and (isinstance(activation[field], bool)
                                            or not isinstance(activation[field], (int, float))
                                            or activation[field] <= 0):
                    raise ValueError(f"{item_label}.activation.{field} must be positive")
            if kind == "event" and "event" not in activation:
                raise ValueError(f"{item_label}.activation.event is required for event activation")
            if kind == "clock" and not ({"frequency_hz", "period_us"} & activation.keys()):
                raise ValueError(f"{item_label}.activation requires frequency_hz or period_us")
    return deepcopy(domains)


def _units(value: Any, label: str) -> dict[str, str]:
    units = _object(value, label)
    for path, unit in units.items():
        if not isinstance(path, str) or not path:
            raise ValueError(f"{label} keys must be non-empty signal paths")
        if not isinstance(unit, str) or not unit.strip():
            raise ValueError(f"{label}.{path} must be a non-empty unit string")
    return dict(units)


def _events(value: Any, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    events = []
    for index, event in enumerate(value):
        if not isinstance(event, str) or not event or any(not is_name(part) for part in event.split(".")):
            raise ValueError(f"{label}[{index}] must be a dotted event name")
        events.append(event)
    if len(events) != len(set(events)):
        raise ValueError(f"{label} must not contain duplicates")
    return tuple(events)


def _expand_link_endpoint(value: object, label: str) -> tuple[str, ...]:
    if isinstance(value, list):
        if not value:
            raise ValueError(f"{label} must not be empty")
        endpoints = []
        for index, endpoint in enumerate(value):
            if not isinstance(endpoint, str) or not endpoint:
                raise ValueError(f"{label}[{index}] must be a non-empty endpoint")
            if ".[" in endpoint:
                raise ValueError(f"{label}[{index}] cannot use grouped shorthand inside a list")
            endpoints.append(endpoint)
        return tuple(endpoints)
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a non-empty endpoint")
    prefix, marker, group = value.partition(".[")
    if not marker:
        return (value,)
    if not prefix or not group.endswith("]"):
        raise ValueError(f"{label} must be an endpoint of the form node.[port, ...]")
    ports = tuple(port.strip() for port in group[:-1].split(","))
    if any(not is_name(port) or port == "*" or "[" in port or "]" in port for port in ports):
        raise ValueError(f"{label} contains an invalid port name in the group")
    return tuple(f"{prefix}.{port}" for port in ports)


def _links(raw: Any, label: str) -> tuple[Link, ...]:
    item = _object(raw, label, {"id", "from", "to", "cdc", "interface", "delay", "init", "boundary"})
    sources = _expand_link_endpoint(item.get("from"), f"{label}.from")
    destinations = _expand_link_endpoint(item.get("to"), f"{label}.to")
    if len(sources) != len(destinations):
        raise ValueError(f"{label} must have the same number of source and destination ports")
    cdc_forms = item.keys() & {"cdc", "interface", "delay"}
    if len(cdc_forms) > 1:
        raise ValueError(f"{label} must use only one CDC form")
    form = next(iter(cdc_forms), None)
    if "init" in item and form != "delay":
        raise ValueError(f"{label}.init requires delay")
    boundary = item.get("boundary")
    if "boundary" in item and boundary is None:
        raise ValueError(f"{label}.boundary must be 'unit' or 'model'")
    link_id = item.get("id")
    if "id" in item and (not isinstance(link_id, str) or not link_id.strip()):
        raise ValueError(f"{label}.id must be a nonempty string")

    try:
        cdc = _link_cdc(item, form) if form is not None else None
        return tuple(
            Link(source, destination, cdc, boundary=boundary,
                 link_id=f"{link_id}:{index}" if link_id is not None and len(sources) > 1 else link_id)
            for index, (source, destination) in enumerate(zip(sources, destinations))
        )
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc


def _link_cdc(item: dict[str, Any], form: str) -> CdcSpec | None:
    """Normalize link syntax before CdcSpec validates the channel values."""
    raw = item[form]
    if form == "delay":
        if type(raw) is not int or raw < 1:
            raise ValueError("delay must be a positive integer")
        initial = item.get("init")
        if "init" in item and initial is None:
            raise ValueError("delay init must be a sample")
        if raw == 1:
            return CdcSpec("unit_delay", init=initial)
        return CdcSpec("fifo", init=initial, capacity=raw)
    if raw is None:
        return None
    if isinstance(raw, str):
        return CdcSpec(raw)
    fields = _object(raw, "cdc")
    # Only omission uses the defaults for these fields.
    if "init" in fields and fields["init"] is None:
        raise ValueError("CDC init must be a sample")
    if "capacity" in fields and fields["capacity"] is None:
        raise ValueError("CDC capacity must be a positive integer")
    return CdcSpec.from_mapping(fields)


def _children(item: dict[str, Any], label: str, spec_type: type[NodeSpec]) -> tuple[NodeSpec, ...] | None:
    if "nodes" in item and "children" in item:
        raise ValueError(f"{label} cannot contain both nodes and children")
    if "nodes" not in item and "children" not in item:
        return None
    children = item.get("nodes", item.get("children"))
    if not isinstance(children, list):
        raise ValueError(f"{label}.nodes must be an array")
    decoded: dict[str, NodeSpec] = {}
    for index, child in enumerate(children):
        child_label = f"{label}.nodes[{index}]"
        spec = _node(_object(child, child_label, _NODE_FIELDS), child_label, spec_type)
        if spec.id in decoded:
            raise ValueError(f"{label} has duplicate node ID {spec.id!r}")
        decoded[spec.id] = spec
    return tuple(decoded.values())


def _node(item: dict[str, Any], label: str, spec_type: type[NodeSpec]) -> NodeSpec:
    node_id = _name(item.get("id"), f"{label}.id")
    oid = item.get("oid")
    if oid is not None and (type(oid) is not int or not 0 <= oid <= 0xFFFF):
        raise ValueError(f"{label}.oid must be an unsigned 16-bit integer")
    for field in ("type", "domain", "unit"):
        if field in item:
            _name(item[field], f"{label}.{field}")

    ports = item
    if "ports" in item:
        if "in" in item or "out" in item:
            raise ValueError(f"{label} cannot mix ports with in/out")
        ports = _object(item["ports"], f"{label}.ports", {"in", "out"})
    links = item.get("links", [])
    if not isinstance(links, list):
        raise ValueError(f"{label}.links must be an array")

    return spec_type(
        id=node_id,
        oid=oid,
        type=item.get("type"),
        domain=item.get("domain"),
        unit=item.get("unit"),
        labels=item.get("labels", ()),
        inputs=_ports(ports.get("in", {}), f"{label}.in"),
        outputs=_ports(ports.get("out", {}), f"{label}.out"),
        params=_fields(item.get("params", {}), f"{label}.params"),
        state_init=_fields(item.get("state_init", {}), f"{label}.state_init"),
        domains=_domains(item.get("domains", {}), f"{label}.domains"),
        units=_units(item.get("units", {}), f"{label}.units"),
        events=_events(item.get("events", []), f"{label}.events"),
        types={name: StructType(name, fields)
               for name, fields in _object(item.get("types", {}), f"{label}.types").items()},
        nodes=_children(item, label, spec_type),
        links=tuple(
            link
            for index, raw_link in enumerate(links)
            for link in _links(raw_link, f"{label}.links[{index}]")
        ),
    )


def decode_schema(raw: Any, spec_type: type[NodeSpec]) -> NodeSpec:
    root = _object(raw, "schema", _NODE_FIELDS | {"version"})
    if "version" in root and (type(root["version"]) is not int or root["version"] != 1):
        raise ValueError("schema.version must be 1")
    return _node(root, "schema", spec_type)
