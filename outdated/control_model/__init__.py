"""Functional control models, compilation, and deterministic execution.

Subpackages are imported only when their public names are requested, so importing
the pure model definitions does not initialize the compiler or execution engine.
"""

from importlib import import_module


_EXPORTS = {
    **dict.fromkeys(("BlockSchema", "DirectStepFn", "Domain", "Link", "Node"), "model"),
    **dict.fromkeys(("GraphCompilationError", "Instruction", "NodeFlattener", "SchemaCompiler",
                     "SlicedModel", "SymbolTable"), "compiler"),
    **dict.fromkeys(("CdcChannel", "DirectRunner", "ExecutableRow", "FifoChannel", "Index",
                     "OPS", "OpSpec", "Pipeline", "PoolStepFn", "PulseChannel", "TableRow",
                     "TableRunner", "UnitDelayChannel", "ZohChannel", "create_cdc", "register_op"), "execution"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str):
    subpackage = _EXPORTS.get(name)
    if subpackage is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{subpackage}", __name__), name)
    globals()[name] = value
    return value
