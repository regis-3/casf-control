"""Turn authored pipelines into checked graphs and executable schedules.

The main path is ``build_pipeline`` → ``resolve_pipeline`` →
``build_tick_dag`` → ``compile_pipeline``. Resolution keeps names and types
visible; planning classifies time dependencies; compilation assigns numeric
slots and per-domain instruction rows. The package also exposes graph views
and slicing operations.
"""

from .builder import build_pipeline
from .export import expanded_graph, export_model_descriptor, operator_config
from .partition import slice_domain, slice_unit
from .planning import build_tick_dag, compile_pipeline
from .resolver import collect_struct_types, resolve_pipeline

__all__ = [
    "build_pipeline", "build_tick_dag", "collect_struct_types", "compile_pipeline",
    "expanded_graph", "export_model_descriptor", "operator_config", "resolve_pipeline", "slice_domain", "slice_unit",
]
