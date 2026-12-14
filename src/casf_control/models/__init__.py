"""Shared data contracts that cross package boundaries.

Schema and port definitions live here alongside resolved-graph and execution
records. Package-private helpers and backend-specific layouts belong with
their owning package instead.
"""

from .ports import PortType, Scalar, SignalValue, StructType
from .schema import BoundaryCdc, CdcSpec, Link, NodeSpec

__all__ = ["BoundaryCdc", "CdcSpec", "Link", "NodeSpec", "PortType", "Scalar", "SignalValue", "StructType"]
