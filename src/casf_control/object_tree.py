"""Generic addressable object tree and provider mounting contract."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Protocol


def _validate_path(path: str) -> None:
    if not isinstance(path, str) or not path or path.startswith(".") or path.endswith("."):
        raise ValueError("object path must be a non-empty dotted path")
    if any(not part for part in path.split(".")):
        raise ValueError("object path cannot contain empty components")


@dataclass(frozen=True)
class ObjectReference:
    path: str

    def __post_init__(self) -> None:
        _validate_path(self.path)


@dataclass(frozen=True)
class ObjectDescriptor:
    reference: ObjectReference
    kind: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    children: tuple[ObjectReference, ...] = ()

    def __post_init__(self) -> None:
        if not self.kind:
            raise ValueError("object kind must be non-empty")

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities


class ObjectProvider(Protocol):
    def describe(self, reference: ObjectReference) -> ObjectDescriptor | None:
        """Return a descriptor or None when the provider does not own it."""

    def list_children(self, reference: ObjectReference) -> Sequence[ObjectDescriptor]:
        """List children owned by the provider below the reference."""


class StaticObjectProvider:
    """Reference provider backed by a bounded in-memory descriptor registry."""

    def __init__(self, descriptors: Iterable[ObjectDescriptor] = ()) -> None:
        self._descriptors: dict[str, ObjectDescriptor] = {}
        for descriptor in descriptors:
            self.register(descriptor)

    def register(self, descriptor: ObjectDescriptor) -> None:
        path = descriptor.reference.path
        if path in self._descriptors:
            raise ValueError(f"object descriptor already registered at '{path}'")
        self._descriptors[path] = descriptor

    def describe(self, reference: ObjectReference) -> ObjectDescriptor | None:
        return self._descriptors.get(reference.path)

    def list_children(self, reference: ObjectReference) -> tuple[ObjectDescriptor, ...]:
        prefix = reference.path + "."
        children = [
            descriptor for path, descriptor in self._descriptors.items()
            if path.startswith(prefix) and "." not in path[len(prefix):]
        ]
        return tuple(sorted(children, key=lambda descriptor: descriptor.reference.path))


class ObjectTree:
    """Route object references to providers mounted at path prefixes."""

    def __init__(self) -> None:
        self._mounts: dict[str, ObjectProvider] = {}

    def mount(self, prefix: str, provider: ObjectProvider) -> None:
        _validate_path(prefix)
        if prefix in self._mounts:
            raise ValueError(f"object provider already mounted at '{prefix}'")
        self._mounts[prefix] = provider

    def describe(self, reference: ObjectReference) -> ObjectDescriptor | None:
        provider = self._resolve(reference)
        return None if provider is None else provider.describe(reference)

    def list_children(self, reference: ObjectReference) -> tuple[ObjectDescriptor, ...]:
        provider = self._resolve(reference)
        return () if provider is None else tuple(provider.list_children(reference))

    def _resolve(self, reference: ObjectReference) -> ObjectProvider | None:
        matches = (
            (prefix, provider)
            for prefix, provider in self._mounts.items()
            if reference.path == prefix or reference.path.startswith(prefix + ".")
        )
        return max(matches, key=lambda item: len(item[0]), default=("", None))[1]
