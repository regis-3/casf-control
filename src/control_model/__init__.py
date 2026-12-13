"""Public API for building, running, and exporting control models.

Load or build a Pipeline, bind it to an ExecutionSession, and advance one
domain at a time with TableExecutor. The model can also be exported for C.
"""

from .builder import build_pipeline
from .compiler.node_schema import encode_temperature_sample, export_node_schema
from .execution import ExecutionSession, TableExecutor
from .export import expanded_graph
from .graph import build_pipeline_signal_graph, resolve_graph
from .loader import load_pipeline
from .models import BoundaryCdc, CdcSpec, Link, NodeSpec, StructType
from .models.execution import ExecutionTable, Instruction, TickDag
from .models.graph import PipelineSignalGraph, ResolvedGraph
from .nodes import Node, Pipeline
from .operators import PID, Adder, Clamp, Gain, Integrator, Multiplexer, Subtractor, UnitDelay
from .partition import slice_unit
from .planning import ExecutionPlan, build_tick_dag, compile_pipeline
from .serialization import deserialize_model, save_model, serialize_model

__all__ = [
    "PID",
    "Adder",
    "BoundaryCdc",
    "CdcSpec",
    "Clamp",
    "ExecutionPlan",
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
    "PipelineSignalGraph",
    "ResolvedGraph",
    "StructType",
    "Subtractor",
    "TableExecutor",
    "TickDag",
    "UnitDelay",
    "build_pipeline",
    "build_pipeline_signal_graph",
    "build_tick_dag",
    "compile_pipeline",
    "deserialize_model",
    "encode_temperature_sample",
    "expanded_graph",
    "export_node_schema",
    "load_pipeline",
    "resolve_graph",
    "save_model",
    "serialize_model",
    "slice_unit",
]
