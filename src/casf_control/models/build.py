"""Data carried while instantiating a tree from node specifications."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from ..runtime.nodes import Node
from .ports import StructType
from .schema import NodeSpec

TypeLookup = Callable[[str], type[Node] | None]


@dataclass(frozen=True)
class _BuildContext:
    resolve_type: TypeLookup
    library: Mapping[str, NodeSpec]
    stack: tuple[str, ...] = ()
    domain: str | None = None
    unit: str | None = None
    types: Mapping[str, StructType] = field(default_factory=dict)
