"""Public API for building, running, and exporting control models.

Load or build a Pipeline, bind it to an ExecutionSession, and advance one
domain at a time with TableExecutor. The model can also be exported for C.
"""

from .builder import build_pipeline
from .compiler.node_schema import encode_temperature_sample, export_node_schema
from .execution import ExecutionSession, TableExecutor
from .export import expanded_graph
from .loader import load_pipeline
from .models import BoundaryCdc, CdcSpec, Link, NodeSpec, StructType
from .nodes import Node, Pipeline
from .operators import PID, Adder, Clamp, Gain, Integrator, Subtractor, UnitDelay
from .partition import slice_unit
from .planning import ExecutionPlan, Instruction
from .serialization import deserialize_model, save_model, serialize_model

__all__ = [
    "PID",
    "Adder",
    "BoundaryCdc",
    "CdcSpec",
    "Clamp",
    "ExecutionPlan",
    "ExecutionSession",
    "Gain",
    "Instruction",
    "Integrator",
    "Link",
    "Node",
    "NodeSpec",
    "Pipeline",
    "StructType",
    "Subtractor",
    "TableExecutor",
    "UnitDelay",
    "build_pipeline",
    "deserialize_model",
    "encode_temperature_sample",
    "expanded_graph",
    "export_node_schema",
    "load_pipeline",
    "save_model",
    "serialize_model",
    "slice_unit",
]
