"""Data carried while instantiating a tree from node specifications."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from ..runtime.nodes import Node

TypeLookup = Callable[[str], type[Node] | None]
