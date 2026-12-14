"""Discover JSON and YAML schemas and load a model from disk."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ..graph.builder import build_pipeline
from ..models.build import TypeLookup
from ..models.schema import NodeSpec
from ..runtime.nodes import Pipeline
from .schema_format import parse_json, parse_yaml
from .serialization import MODEL_FORMAT, _decode_document

_YAML_SUFFIXES = {".yaml", ".yml"}
_SCHEMA_SUFFIXES = {".json", *_YAML_SUFFIXES}


def _read(path: Path) -> dict[str, Any]:
    parse = parse_yaml if path.suffix.lower() in _YAML_SUFFIXES else parse_json
    return parse(path.read_text(encoding="utf-8"), str(path))


def load_pipeline(path: str | Path, *, resolve_type: TypeLookup,
                  search_paths: Sequence[str | Path] = ()) -> Pipeline:
    """Parse schemas, resolve composite definitions, then build fresh nodes.

    Search paths provide reusable composite documents. Leaf names are resolved
    through the application's ``resolve_type`` callback; this keeps package
    loading independent of an application's operator registry.
    """
    path = Path(path).resolve()
    document = _read(path)
    if document.get("format") == MODEL_FORMAT:
        return _decode_document(document, resolve_type)
    root = NodeSpec.from_dict(document)
    directories = [path.parent, *(Path(item).resolve() for item in search_paths)]
    directories += [parent / "library" for parent in path.parents if (parent / "library").is_dir()]
    schemas = {root.id: root}
    for directory in dict.fromkeys(directories):
        if not directory.is_dir():
            continue
        candidates = (file for file in directory.rglob("*")
                      if file.suffix.lower() in _SCHEMA_SUFFIXES and file.is_file())
        for candidate in sorted(candidates):
            if candidate == path:
                continue
            candidate_document = _read(candidate)
            if candidate_document.get("format") == MODEL_FORMAT:
                continue
            spec = NodeSpec.from_dict(candidate_document)
            if spec.id in schemas and schemas[spec.id] != spec:
                raise ValueError(f"Duplicate schema ID {spec.id!r}")
            schemas[spec.id] = spec
    return build_pipeline(root, resolve_type=resolve_type, library=schemas)
