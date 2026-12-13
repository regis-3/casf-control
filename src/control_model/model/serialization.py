"""Compatibility imports for the previous model package layout."""

from ..serialization import (
    MODEL_FORMAT,
    MODEL_VERSION,
    deserialize_model,
    save_model,
    serialize_model,
)

__all__ = ["MODEL_FORMAT", "MODEL_VERSION", "deserialize_model", "save_model", "serialize_model"]
