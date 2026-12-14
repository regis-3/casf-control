"""Public API for building, running, and exporting control models.

Load or build a Pipeline, bind it to an ExecutionSession, and advance one
domain at a time with session.step(). The model can also be exported for C.
"""

from .builder import build_pipeline
from .compiler.node_schema import encode_temperature_sample, export_node_schema
from .execution import ExecutionSession
from .export import expanded_graph
from .loader import load_pipeline
from .models import BoundaryCdc, CdcSpec, Link, NodeSpec, StructType
from .models.execution import ExecutionTable, Instruction, TickDag
from .models.resolved_pipeline import ResolvedPipeline
from .nodes import Node, Pipeline
from .operators import PID, Adder, Clamp, Gain, Integrator, Multiplexer, Subtractor, TemperatureRelay, UnitDelay
from .partition import slice_domain, slice_unit
from .planning import build_tick_dag, compile_pipeline
from .resolver import resolve_pipeline
from .serialization import deserialize_model, save_model, serialize_model

__all__ = [
    "PID",
    "Adder",
    "BoundaryCdc",
    "CdcSpec",
    "Clamp",
    "ExecutionSession",
    "ExecutionTable",
    "Gain",
    "Instruction",
    "Integrator",
    "Link",
    "Multiplexer",
    "Node",
    "NodeSpec",
    "Pipeline",
    "ResolvedPipeline",
    "StructType",
    "Subtractor",
    "TemperatureRelay",
    "TickDag",
    "UnitDelay",
    "build_pipeline",
    "build_tick_dag",
    "compile_pipeline",
    "deserialize_model",
    "encode_temperature_sample",
    "expanded_graph",
    "export_node_schema",
    "load_pipeline",
    "resolve_pipeline",
    "save_model",
    "serialize_model",
    "slice_domain",
    "slice_unit",
]
