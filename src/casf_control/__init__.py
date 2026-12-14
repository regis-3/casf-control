"""Public API for building, running, and exporting control models.

Load or build a Pipeline, bind it to an ExecutionSession, and advance one
domain at a time with session.step(). The model can also be exported for C.
"""

from .graph.builder import build_pipeline
from .compiler.node_schema import encode_sample, export_manifest, export_node_schema
from .runtime.execution import ExecutionSession
from .operators.expression import Expression
from .graph.export import expanded_graph
from .serialization.loader import load_pipeline
from .models import BoundaryCdc, CdcSpec, Link, NodeSpec, StructType
from .models.execution import ExecutionTable, Instruction, TickDag
from .models.resolved_pipeline import ResolvedPipeline
from .runtime.nodes import Node, Pipeline
from .operators import (PID, Absolute, Adder, ArcCosine, ArcSine, ArcTangent,
                        BooleanAnd, BooleanNot, BooleanOr, Equal, GreaterThan,
                        GreaterThanOrEqual,
                        InverseHyperbolicCosine, InverseHyperbolicSine, InverseHyperbolicTangent,
                        Atan2, Ceil, Clamp, Cosine, Divide, Exponential, Floor,
                        Gain, HyperbolicCosine, HyperbolicSine, HyperbolicTangent,
                        Integrator, LessThan, LessThanOrEqual, Log10, Maximum,
                        Minimum, Modulo, Multiplexer, Multiply, NaturalLog, Negate,
                        NotEqual, Power, Relay, Sign, Sine, SquareRoot, Subtractor,
                        Tangent, UnitDelay)
from .graph.partition import slice_domain, slice_unit
from .graph.planning import build_tick_dag, compile_pipeline
from .graph.resolver import resolve_pipeline
from .serialization.serialization import deserialize_model, save_model, serialize_model

__all__ = [
    "PID",
    "Adder",
    "Absolute",
    "ArcCosine",
    "ArcSine",
    "ArcTangent",
    "InverseHyperbolicCosine",
    "InverseHyperbolicSine",
    "InverseHyperbolicTangent",
    "Atan2",
    "Ceil",
    "BoundaryCdc",
    "BooleanAnd",
    "BooleanNot",
    "BooleanOr",
    "CdcSpec",
    "Clamp",
    "Cosine",
    "Divide",
    "Exponential",
    "Floor",
    "ExecutionSession",
    "Expression",
    "ExecutionTable",
    "Equal",
    "Gain",
    "GreaterThan",
    "GreaterThanOrEqual",
    "Instruction",
    "Integrator",
    "LessThan",
    "LessThanOrEqual",
    "HyperbolicCosine",
    "HyperbolicSine",
    "HyperbolicTangent",
    "Log10",
    "Maximum",
    "Minimum",
    "Modulo",
    "Link",
    "Multiplexer",
    "Multiply",
    "NaturalLog",
    "Negate",
    "NotEqual",
    "Node",
    "NodeSpec",
    "Pipeline",
    "Power",
    "Relay",
    "ResolvedPipeline",
    "StructType",
    "Subtractor",
    "Sign",
    "Sine",
    "SquareRoot",
    "Tangent",
    "TickDag",
    "UnitDelay",
    "build_pipeline",
    "build_tick_dag",
    "compile_pipeline",
    "deserialize_model",
    "encode_sample",
    "expanded_graph",
    "export_node_schema",
    "export_manifest",
    "load_pipeline",
    "resolve_pipeline",
    "save_model",
    "serialize_model",
    "slice_domain",
    "slice_unit",
]
