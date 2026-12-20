"""Public API for building, running, and exporting control models.

Load or build a Pipeline, bind it to an ExecutionSession, and advance one
domain at a time with session.step(). The model can also be exported for C.
"""

from .graph.builder import build_pipeline
from .compiler.node_schema import encode_sample, export_manifest, export_node_schema
from .compiler.capabilities import validate_artifact_capabilities
from .runtime.execution import ExecutionSession
from .operators.expression import Expression
from .graph.export import expanded_graph, export_model_descriptor
from .serialization.loader import load_pipeline
from .models import BoundaryCdc, CdcSpec, Link, NodeSpec, StructType
from .models.execution import ExecutionTable, Instruction, TickDag
from .models.storage import (ExecutionStorageSchema, StorageSignal,
                             build_execution_storage_schema, build_lifetime_storage_schema)
from .models.resolved_pipeline import ResolvedPipeline
from .runtime.nodes import CsNode, Node, Pipeline
from .object_tree import (ObjectDescriptor, ObjectProvider, ObjectReference, ObjectTree,
                          StaticObjectProvider)
from .control_protocol import ControlRequest, ControlResponse
from .event_protocol import Event
from .operators import (PD, PI, PID, TruncateI32, Absolute, Adder, ArcCosine, ArcSine, ArcTangent,
                        BooleanAnd, BooleanNot, BooleanOr, Equal, GreaterThan,
                        GreaterThanOrEqual,
                        InverseHyperbolicCosine, InverseHyperbolicSine, InverseHyperbolicTangent,
                        Atan2, Ceil, Clamp, Constant, Cosine, Divide, Exponential, Floor,
                        Gain, HyperbolicCosine, HyperbolicSine, HyperbolicTangent,
                        Derivative, Integrator, LessThan, LessThanOrEqual, Log10, Maximum,
                        Minimum, Modulo, Multiplexer, Multiply, NaturalLog, Negate,
                        NotEqual, Power, Relay, Sign, Sine, SquareRoot, Subtractor,
                        Tangent, TimeScale, UnitDelay)
from .graph.partition import slice_domain, slice_unit
from .graph.planning import build_tick_dag, compile_pipeline
from .graph.resolver import resolve_pipeline
from .serialization.serialization import deserialize_model, save_model, serialize_model
from .observation import (ObservationBuffer, ObservationCollector, ObservationConfig,
                          ObservationOverflowError, ObservationSubscription,
                          load_observation_config)

__all__ = [
    "PID",
    "PI",
    "PD",
    "TruncateI32",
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
    "CsNode",
    "Clamp",
    "Constant",
    "Cosine",
    "Divide",
    "Exponential",
    "Floor",
    "ExecutionSession",
    "Expression",
    "ExecutionTable",
    "ExecutionStorageSchema",
    "StorageSignal",
    "build_execution_storage_schema",
    "build_lifetime_storage_schema",
    "Equal",
    "Gain",
    "GreaterThan",
    "GreaterThanOrEqual",
    "Instruction",
    "Integrator",
    "Derivative",
    "TimeScale",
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
    "ObjectDescriptor",
    "ObjectProvider",
    "ObjectReference",
    "ObjectTree",
    "StaticObjectProvider",
    "ControlRequest",
    "ControlResponse",
    "Event",
    "build_pipeline",
    "build_tick_dag",
    "compile_pipeline",
    "deserialize_model",
    "encode_sample",
    "validate_artifact_capabilities",
    "expanded_graph", "export_model_descriptor",
    "export_node_schema",
    "export_manifest",
    "load_pipeline",
    "resolve_pipeline",
    "save_model",
    "serialize_model",
    "slice_domain",
    "slice_unit",
    "ObservationConfig",
    "ObservationCollector",
    "ObservationBuffer",
    "ObservationOverflowError",
    "ObservationSubscription",
    "load_observation_config",
]
