"""Discover JSON schemas and load a model from disk."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .builder import build_pipeline
from .models.build import TypeLookup
from .models.schema import NodeSpec
from .nodes import Pipeline
from .schema_format import parse_json
from .serialization import MODEL_FORMAT, _decode_document


def _read(path: Path) -> dict[str, Any]:
    return parse_json(path.read_text(encoding="utf-8"), str(path))


def load_pipeline(path: str | Path, *, resolve_type: TypeLookup,
                  search_paths: Sequence[str | Path] = (), target_unit: str | None = None) -> Pipeline:
    """Load a root schema and referenced composite schemas from JSON files."""
    path = Path(path).resolve()
    document = _read(path)
    if document.get("format") == MODEL_FORMAT:
        return _decode_document(document, resolve_type, target_unit)
    root = NodeSpec.from_dict(document)
    directories = [path.parent, *(Path(item).resolve() for item in search_paths)]
    directories += [parent / "library" for parent in path.parents if (parent / "library").is_dir()]
    schemas: dict[str, NodeSpec] = {}
    for directory in dict.fromkeys(directories):
        if not directory.is_dir():
            continue
        for candidate in directory.rglob("*.json"):
            spec = root if candidate == path else NodeSpec.from_dict(_read(candidate))
            if spec.id in schemas and schemas[spec.id] != spec:
                raise ValueError(f"Duplicate schema ID {spec.id!r}")
            schemas[spec.id] = spec
    return build_pipeline(root, resolve_type=resolve_type, library=schemas, target_unit=target_unit)
