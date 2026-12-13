from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Union


@dataclass(frozen=True)
class Domain:
    """Конфігурація тактового чи подієвого домену."""
    name: str
    mode: str = "periodic"          # "periodic" | "event"
    dt: Optional[float] = None
    min_dt: float = 0.0
    max_dt: float = 0.1

    def clamp_dt(self, dt: float) -> float:
        return max(self.min_dt, min(self.max_dt, dt))

    @classmethod
    def from_dict(cls, name: str, raw: Dict[str, Any]) -> Domain:
        return cls(
            name=name,
            mode=str(raw.get("mode", "periodic")),
            dt=float(raw["dt"]) if "dt" in raw else None,
            min_dt=float(raw.get("min_dt", 0.0)),
            max_dt=float(raw.get("max_dt", 0.1)),
        )


@dataclass(frozen=True)
class Link:
    """Спрямований зв'язок між портами з опціональним CDC-інтерфейсом."""
    src: str
    dst: str
    cdc: Optional[Union[str, Dict[str, Any]]] = None

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Link:
        cdc = raw.get("interface", raw.get("cdc"))
        if cdc is None and "delay" in raw:
            delay_ticks = int(raw["delay"])
            if delay_ticks == 1:
                cdc = {"type": "unit_delay", "init": float(raw.get("init", 0.0))}
            elif delay_ticks > 1:
                cdc = {"type": "fifo", "capacity": delay_ticks, "init": float(raw.get("init", 0.0))}
        return cls(
            src=str(raw["from"]),
            dst=str(raw["to"]),
            cdc=cdc,
        )


@dataclass(frozen=True)
class Node:
    """Базовий вузол графа (Composite): може бути операцією, підблоком або inline-групою."""
    id: str
    type: Optional[str] = None
    domain: Optional[str] = None
    unit: Optional[str] = None
    params: Dict[str, Any] = field(default_factory=dict)
    inputs: Dict[str, str] = field(default_factory=dict)
    outputs: Dict[str, str] = field(default_factory=dict)
    nodes: List[Node] = field(default_factory=list)
    links: List[Link] = field(default_factory=list)
    execution_table: List[Any] = field(default_factory=list)

    def find(self, dotted_path: str) -> Node:
        curr: Node = self
        for part in dotted_path.split("."):
            match = next((n for n in curr.nodes if n.id == part), None)
            if match is None:
                raise KeyError(f"Node '{part}' not found in '{curr.id}' (full path: '{dotted_path}').")
            curr = match
        return curr

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> Node:
        ports = raw.get("ports", {})
        raw_nodes = raw.get("nodes", raw.get("children", []))
        return cls(
            id=str(raw["id"]),
            type=raw.get("type"),
            domain=raw.get("domain"),
            unit=raw.get("unit"),
            params=dict(raw.get("params", {})),
            inputs=dict(raw.get("in", ports.get("in", {}))),
            outputs=dict(raw.get("out", ports.get("out", {}))),
            nodes=[Node.from_dict(n) for n in raw_nodes],
            links=[Link.from_dict(l) for l in raw.get("links", [])],
            execution_table=list(raw.get("execution_table", [])),
        )


@dataclass(frozen=True)
class BlockSchema(Node):
    """Кореневий файл схеми: той самий Node + словник описів доменів."""
    domains: Dict[str, Domain] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> BlockSchema:
        base = Node.from_dict(raw)
        raw_domains = raw.get("domains", {})
        return cls(
            id=base.id,
            type=base.type,
            domain=base.domain or "default",
            unit=base.unit or "default",
            params=base.params,
            inputs=base.inputs,
            outputs=base.outputs,
            nodes=base.nodes,
            links=base.links,
            execution_table=base.execution_table,
            domains={k: Domain.from_dict(k, v) for k, v in raw_domains.items()},
        )
