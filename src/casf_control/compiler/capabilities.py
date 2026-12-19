"""Validate a CASF artifact manifest against a runtime capability report."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def validate_artifact_capabilities(
    manifest: Mapping[str, Any],
    capabilities: Mapping[str, Any],
    mode: str = "runtime_table",
) -> None:
    """Raise ``ValueError`` when a runtime cannot accept a CASF artifact.

    The report is a plain mapping so it can come from C, JSON, or a future
    transport without making this helper transport-aware.
    """
    artifact = manifest.get("artifact")
    if not isinstance(artifact, Mapping):
        raise ValueError("Manifest has no CASF artifact metadata")
    modes = artifact.get("modes")
    selected = modes.get(mode) if isinstance(modes, Mapping) else None
    if not isinstance(selected, Mapping) or selected.get("status") != "supported":
        raise ValueError(f"Artifact mode {mode!r} is not supported")

    failures: list[str] = []
    format_name = selected.get("format")
    version_key = "csn_version" if format_name == "csn" else "c_artifact_version"
    if capabilities.get(version_key) != selected.get("version"):
        failures.append(f"{version_key} {selected.get('version')} required")
    if format_name == "csn" and not capabilities.get("supports_runtime_table", False):
        failures.append("runtime table execution required")

    limits = artifact.get("limits")
    if isinstance(limits, Mapping):
        for required_name in ("max_node_inputs", "max_expression_instructions", "max_expression_stack"):
            required = limits.get(required_name)
            available = capabilities.get(required_name)
            if required is not None and available is not None and required > available:
                failures.append(f"{required_name} {required} exceeds {available}")
        if limits.get("expression_nodes", 0) and not capabilities.get("supports_expression", False):
            failures.append("expression support required")

    required_types = set(artifact.get("required_node_types", ()))
    available_types = capabilities.get("node_types")
    if available_types is not None:
        missing = sorted(required_types - set(available_types))
        if missing:
            failures.append(f"missing node types: {', '.join(missing)}")
    if failures:
        raise ValueError("Artifact is incompatible: " + "; ".join(failures))
