"""Define data records for nodes, links, and CDC configuration.

NodeSpec describes the model before the loader creates node objects.
BoundaryCdc records the transport contract for links that cross a deployment
unit boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from .ports import (
    PORT_TYPES,
    PortType,
    Signal,
    StructType,
    validate_initial_sample,
    validate_value,
)


@dataclass(frozen=True)
class CdcSpec:
    type: str = "zoh"
    init: Signal | None = None
    capacity: int | None = None

    def __post_init__(self) -> None:
        if self.type not in ("zoh", "latch", "unit_delay", "fifo", "pulse"):
            raise ValueError(f"CDC has unknown type {self.type!r}")
        if self.capacity is not None and (type(self.capacity) is not int or self.capacity < 1):
            raise ValueError("CDC capacity must be a positive integer")
        if self.init is not None:
            validate_initial_sample(self.init, "CDC init")
            if isinstance(self.init, Mapping):
                object.__setattr__(self, "init", dict(self.init))

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> CdcSpec:
        if set(value) - {"type", "init", "capacity"}:
            raise ValueError("Unknown CDC fields")
        return cls(value.get("type", "zoh"), value.get("init"),
                   value.get("capacity"))

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"type": self.type}
        if self.init is not None:
            result["init"] = deepcopy(self.init)
        if self.capacity is not None:
            result["capacity"] = self.capacity
        return result


@dataclass(frozen=True)
class Link:
    source: str
    destination: str
    cdc: CdcSpec | None = None

    def __post_init__(self) -> None:
        if not self.source or not self.destination:
            raise ValueError("Link endpoints cannot be empty")
        if self.cdc is not None and not isinstance(self.cdc, CdcSpec):
            if not isinstance(self.cdc, Mapping):
                raise ValueError("Link CDC must be a CdcSpec or mapping")
            object.__setattr__(self, "cdc", CdcSpec.from_mapping(self.cdc))

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"from": self.source, "to": self.destination}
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
    """Schema record with frozen field bindings and mutable dictionaries.

    Decoding copies configuration data. Direct construction retains the
    supplied dictionaries. Overrides use replacement records with new dictionaries.
    """

    id: str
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
    types: dict[str, StructType] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> NodeSpec:
        from ..schema_format import decode_schema

        return decode_schema(raw, cls)
