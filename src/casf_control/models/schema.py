"""Define data records for nodes, links, and CDC configuration.

NodeSpec describes the model before the loader creates node objects.
BoundaryCdc records the transport contract for links that cross a deployment
unit boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Literal

from .ports import (
    PORT_TYPES,
    PortType,
    SignalValue,
    StructType,
    is_name,
    validate_initial_sample,
    validate_value,
)


class _CdcDomainDefault(Enum):
    OMITTED = auto()


LinkBoundary = Literal["unit", "model"]


def _label_values(value: object, name: str) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or any(not isinstance(label, str) for label in value):
        raise ValueError(f"{name} must be an array of strings")
    return tuple(value)


@dataclass(frozen=True)
class CdcSpec:
    """Sampling policy attached to a link crossing an execution boundary.

    ``domain`` distinguishes an omitted default from explicit ``None``; the
    latter can delegate buffered model-input timing to an external adapter.
    Only FIFO uses ``capacity``.
    """
    type: str = "zoh"
    init: SignalValue | None = None
    capacity: int | None = None
    # None represents an explicit JSON null for an external implementation.
    domain: str | None | _CdcDomainDefault = _CdcDomainDefault.OMITTED
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.type not in ("zoh", "unit_delay", "fifo", "pulse"):
            raise ValueError(f"CDC has unknown type {self.type!r}")
        if self.capacity is not None and (type(self.capacity) is not int or self.capacity < 1):
            raise ValueError("CDC capacity must be a positive integer")
        if self.capacity is not None and self.type != "fifo":
            raise ValueError("CDC capacity is only valid for fifo")
        if (self.domain is not _CdcDomainDefault.OMITTED and self.domain is not None
                and not is_name(self.domain)):
            raise ValueError("CDC domain must be a non-empty name without dots or surrounding spaces, or null")
        if self.init is not None:
            validate_initial_sample(self.init, "CDC init")
            if isinstance(self.init, Mapping):
                object.__setattr__(self, "init", dict(self.init))
        object.__setattr__(self, "labels", _label_values(self.labels, "CDC labels"))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> CdcSpec:
        if set(value) - {"type", "init", "capacity", "domain", "labels"}:
            raise ValueError("Unknown CDC fields")
        return cls(
            type=value.get("type", "zoh"),
            init=value.get("init"),
            capacity=value.get("capacity"),
            domain=value.get("domain", _CdcDomainDefault.OMITTED),
            labels=value.get("labels", ()),
        )

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"type": self.type}
        if self.init is not None:
            result["init"] = deepcopy(self.init)
        if self.capacity is not None:
            result["capacity"] = self.capacity
        if self.domain is not _CdcDomainDefault.OMITTED:
            result["domain"] = self.domain
        if self.labels:
            result["labels"] = list(self.labels)
        return result


@dataclass(frozen=True)
class Link:
    source: str
    destination: str
    cdc: CdcSpec | None = None
    boundary: LinkBoundary | None = None
    link_id: str | None = None

    def __post_init__(self) -> None:
        if not self.source or not self.destination:
            raise ValueError("Link endpoints cannot be empty")
        if self.boundary is not None and self.boundary not in ("unit", "model"):
            raise ValueError("Link boundary must be 'unit' or 'model'")
        if self.link_id is not None and (not isinstance(self.link_id, str) or not self.link_id.strip()):
            raise ValueError("Link ID must be a nonempty string")
        if self.cdc is not None and not isinstance(self.cdc, CdcSpec):
            if not isinstance(self.cdc, Mapping):
                raise ValueError("Link CDC must be a CdcSpec or mapping")
            object.__setattr__(self, "cdc", CdcSpec.from_mapping(self.cdc))

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"from": self.source, "to": self.destination}
        if self.link_id is not None:
            result["id"] = self.link_id
        if self.boundary is not None:
            result["boundary"] = self.boundary
        if self.cdc is not None:
            result["cdc"] = self.cdc.to_dict()
        return result


@dataclass(frozen=True)
class BoundaryCdc:
    direction: str
    port: str
    source: str
    destination: str
    producer_domain: str | None
    consumer_domain: str | None
    dtype: PortType
    config: CdcSpec

    def __post_init__(self) -> None:
        invalid_header = "Invalid boundary CDC direction or sample type"
        if self.direction not in ("input", "output"):
            raise ValueError(invalid_header)
        if not isinstance(self.dtype, StructType) and self.dtype not in PORT_TYPES:
            raise ValueError(invalid_header)
        endpoints = (self.port, self.source, self.destination)
        if any(not isinstance(name, str) or not name for name in endpoints):
            raise ValueError("Boundary CDC requires named ports and endpoints")
        domains = (self.producer_domain, self.consumer_domain)
        if any(name is not None and (not isinstance(name, str) or not name)
               for name in domains):
            raise ValueError("Invalid boundary CDC domain")
        initial = self.config.init
        if initial is not None:
            validate_value(initial, self.dtype, f"boundary port {self.port}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "direction": self.direction, "port": self.port,
            "source": self.source, "destination": self.destination,
            "producer_domain": self.producer_domain, "consumer_domain": self.consumer_domain,
            "dtype": str(self.dtype), "config": self.config.to_dict(),
        }


@dataclass(frozen=True)
class NodeSpec:
    """Uninstantiated schema record consumed by loader and graph builder.

    It contains names and configuration only. ``build_pipeline`` uses the
    application type lookup to turn leaf specs into live ``Node`` objects.
    """
    """Schema record with frozen field bindings and mutable dictionaries.

    Decoding copies configuration data. Direct construction retains the
    supplied dictionaries. Overrides use replacement records with new dictionaries.
    """

    id: str
    oid: int | None = None
    type: str | None = None
    domain: str | None = None
    unit: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    state_init: dict[str, Any] = field(default_factory=dict)
    inputs: dict[str, str] = field(default_factory=dict)
    outputs: dict[str, str] = field(default_factory=dict)
    nodes: tuple[NodeSpec, ...] | None = None
    links: tuple[Link, ...] = ()
    domains: dict[str, Any] = field(default_factory=dict)
    units: dict[str, str] = field(default_factory=dict)
    events: tuple[str, ...] = ()
    types: dict[str, StructType] = field(default_factory=dict)
    labels: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.oid is not None and (type(self.oid) is not int or not 0 <= self.oid <= 0xFFFF):
            raise ValueError(f"{self.id} oid must be an unsigned 16-bit integer")
        object.__setattr__(self, "labels", _label_values(self.labels, f"{self.id} labels"))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeSpec:
        from ..serialization.schema_format import decode_schema

        return decode_schema(raw, cls)
