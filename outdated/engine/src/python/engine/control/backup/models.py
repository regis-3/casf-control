from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Dict, List, Literal, Optional, Union
from pydantic import BaseModel, Field

PrimitiveType = Literal["f32", "f64", "i32", "u32", "bool", "vec3", "quat"]


# ==============================================================================
# 1. ТИПИ ТА ПАСПОРТИ (Бібліотечні контракти)
# ==============================================================================

class PortSpec(BaseModel):
    in_: Dict[str, str] = Field(default_factory=dict, alias="in")
    out: Dict[str, str] = Field(default_factory=dict)

    model_config = {"populate_by_name": True}


class BusSchema(BaseModel):
    id: str
    kind: Literal["bus"] = "bus"
    fields: Dict[str, PrimitiveType]


class NodeType(BaseModel):
    """Паспорт атомарного модуля (реалізованого у Python через @register_node)."""
    id: str
    ports: PortSpec = Field(default_factory=PortSpec)
    default_params: Dict[str, Any] = Field(default_factory=dict)


# ==============================================================================
# 2. ІНСТАНСИ ТА ІЄРАРХІЯ В ГРАФІ (Composite + Boundary Group)
# ==============================================================================

class Node(BaseModel):
    """Конкретний екземпляр вузла (атомарного NodeType або вкладеної BlockSchema)."""
    id: str
    kind: Literal["node"] = "node"
    type: str
    ports: PortSpec = Field(default_factory=PortSpec)      # опціонально, якщо перевизначає або для заліза
    params: Dict[str, Any] = Field(default_factory=dict)
    overrides: Dict[str, Any] = Field(default_factory=dict)


class BoundaryGroup(BaseModel):
    """
    Рамка / Контур виконання (Boundary): групує піддерево вузлів.
    Усі links, що перетинають межу цієї групи, автоматично стають її портами вводу/виводу!
    """
    id: str
    kind: Literal["boundary"] = "boundary"
    children: List[GraphItem] = Field(default_factory=list)


GraphItem = Union[BoundaryGroup, Node]


class Link(BaseModel):
    from_: str = Field(alias="from")
    to: str

    model_config = {"populate_by_name": True}


class BlockSchema(BaseModel):
    """Файл композитної схеми (YAML/JSON). Може бути як підблоком, так і всією системою."""
    id: str
    kind: Literal["schema"] = "schema"
    imports: List[str] = Field(default_factory=list)
    ports: PortSpec = Field(default_factory=PortSpec)
    children: List[GraphItem] = Field(default_factory=list)
    links: List[Link] = Field(default_factory=list)


BoundaryGroup.model_rebuild()
BlockSchema.model_rebuild()