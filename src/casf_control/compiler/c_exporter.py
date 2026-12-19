"""Render an execution plan as static C tables and storage.

Map instructions and channels to C descriptors, then render the source and
header with Jinja. The generated entry points delegate each tick to the
portable C runtime copied alongside the model.
"""

from __future__ import annotations

import re
import struct
from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path
from shutil import copyfile

from jinja2 import Environment, PackageLoader, StrictUndefined

from ..graph.export import operator_config
from ..models.execution import CdcInstruction, ExecutionTable, Instruction
from ..models.ports import PortType, SignalValue, StructType, initial_value, validate_value
from ..numeric import finite_f32
from ..operators import (PD, PI, PID, TruncateI32, Absolute, Adder, ArcCosine, ArcSine, ArcTangent,
                         BooleanAnd, BooleanNot, BooleanOr,
                         InverseHyperbolicCosine, InverseHyperbolicSine, InverseHyperbolicTangent,
                         Atan2, Ceil, Clamp, Constant, Cosine, Divide, Equal, Exponential, Floor,
                         Gain, HyperbolicCosine, HyperbolicSine, HyperbolicTangent,
                         GreaterThan, GreaterThanOrEqual, Derivative, Integrator, LessThan, LessThanOrEqual,
                         Log10, Maximum, Minimum, Modulo, Multiplexer, Multiply,
                         NaturalLog, Negate, NotEqual, Power, Relay, Sign, Sine, SquareRoot,
                         Subtractor, Tangent, TimeScale, UnitDelay, Expression)
from ..operators.expression_ir import compile_expression
from .node_schema import MAX_NODE_INPUTS, _type_id, encode_sample
from .models import (
    CLayout,
    CNode,
    CNodeType,
    ChannelRow,
    DomainRow,
    InitialValue,
    OperatorRow,
    SlotGroup,
    TickRow,
    NodeOidAddress,
)

_ARTIFACT_VERSION = 15
_UINT32_MAX = 2**32 - 1
_CDC_MODES = {
    "zoh": "CS_CDC_ZOH",
    "unit_delay": "CS_CDC_UNIT_DELAY",
    "fifo": "CS_CDC_FIFO",
    "pulse": "CS_CDC_PULSE",
}


_NODE_TYPES = {
    PID: CNodeType("CsPid", "CsPidType", "params."),
    PI: CNodeType("CsPi", "CsPiType", "params."),
    PD: CNodeType("CsPd", "CsPdType", "params."),
    TruncateI32: CNodeType("CsNode", "CsTruncateI32Type", sample_type=None,
                           input_types=("f32",), output_type="i32"),
    Gain: CNodeType("CsGain", "CsGainType"),
    Adder: CNodeType("CsNode", "CsAdderType"),
    Clamp: CNodeType("CsClamp", "CsClampType"),
    Constant: CNodeType("CsConstant", "CsConstantType"),
    Integrator: CNodeType("CsIntegrator", "CsIntegratorType"),
    Derivative: CNodeType("CsDerivative", "CsDerivativeType"),
    TimeScale: CNodeType("CsNode", "CsTimeScaleType"),
    Subtractor: CNodeType("CsNode", "CsSubtractorType"),
    UnitDelay: CNodeType("CsUnitDelay", "CsUnitDelayType"),
    Relay: CNodeType("CsNode", "CsRelayType", sample_type=None),
    Multiply: CNodeType("CsNode", "CsMultiplyType"),
    Divide: CNodeType("CsNode", "CsDivideType"),
    Modulo: CNodeType("CsNode", "CsModuloType"),
    Power: CNodeType("CsNode", "CsPowerType"),
    Minimum: CNodeType("CsNode", "CsMinimumType"),
    Maximum: CNodeType("CsNode", "CsMaximumType"),
    Atan2: CNodeType("CsNode", "CsAtan2Type"),
    Negate: CNodeType("CsNode", "CsNegateType"),
    Absolute: CNodeType("CsNode", "CsAbsoluteType"),
    SquareRoot: CNodeType("CsNode", "CsSquareRootType"),
    Exponential: CNodeType("CsNode", "CsExponentialType"),
    NaturalLog: CNodeType("CsNode", "CsNaturalLogType"),
    Log10: CNodeType("CsNode", "CsLog10Type"),
    Sine: CNodeType("CsNode", "CsSineType"),
    Cosine: CNodeType("CsNode", "CsCosineType"),
    Tangent: CNodeType("CsNode", "CsTangentType"),
    ArcSine: CNodeType("CsNode", "CsArcSineType"),
    ArcCosine: CNodeType("CsNode", "CsArcCosineType"),
    ArcTangent: CNodeType("CsNode", "CsArcTangentType"),
    HyperbolicSine: CNodeType("CsNode", "CsHyperbolicSineType"),
    HyperbolicCosine: CNodeType("CsNode", "CsHyperbolicCosineType"),
    HyperbolicTangent: CNodeType("CsNode", "CsHyperbolicTangentType"),
    InverseHyperbolicSine: CNodeType("CsNode", "CsInverseHyperbolicSineType"),
    InverseHyperbolicCosine: CNodeType("CsNode", "CsInverseHyperbolicCosineType"),
    InverseHyperbolicTangent: CNodeType("CsNode", "CsInverseHyperbolicTangentType"),
    Floor: CNodeType("CsNode", "CsFloorType"),
    Ceil: CNodeType("CsNode", "CsCeilType"),
    Sign: CNodeType("CsNode", "CsSignType"),
    Multiplexer: CNodeType("CsNode", "CsMultiplexerType", sample_type=None,
                           input_types=("f32", "f32", "bool"), output_type="f32"),
    LessThan: CNodeType("CsNode", "CsLessThanType", sample_type=None,
                        input_types=("f32", "f32"), output_type="bool"),
    LessThanOrEqual: CNodeType("CsNode", "CsLessThanOrEqualType", sample_type=None,
                               input_types=("f32", "f32"), output_type="bool"),
    Equal: CNodeType("CsNode", "CsEqualType", sample_type=None,
                     input_types=("f32", "f32"), output_type="bool"),
    NotEqual: CNodeType("CsNode", "CsNotEqualType", sample_type=None,
                        input_types=("f32", "f32"), output_type="bool"),
    GreaterThan: CNodeType("CsNode", "CsGreaterThanType", sample_type=None,
                           input_types=("f32", "f32"), output_type="bool"),
    GreaterThanOrEqual: CNodeType("CsNode", "CsGreaterThanOrEqualType", sample_type=None,
                                  input_types=("f32", "f32"), output_type="bool"),
    BooleanAnd: CNodeType("CsNode", "CsBooleanAndType", sample_type=None,
                          input_types=("bool", "bool"), output_type="bool"),
    BooleanOr: CNodeType("CsNode", "CsBooleanOrType", sample_type=None,
                         input_types=("bool", "bool"), output_type="bool"),
    BooleanNot: CNodeType("CsNode", "CsBooleanNotType", sample_type=None,
                          input_types=("bool",), output_type="bool"),
    Expression: CNodeType("CsExpressionNode", "", expression=True),
}


def _append_group(table: list[int], entries: tuple[int, ...]) -> SlotGroup:
    group = SlotGroup(offset=len(table), count=len(entries))
    table.extend(entries)
    return group


def _layout(plan: ExecutionTable) -> CLayout:
    slot_types = tuple(plan.signal_types[name] for name in plan.names)
    signal_slots = plan.signal_slots
    rows: list[OperatorRow] = []
    instruction_inputs: list[int] = []
    config: dict[str, InitialValue] = {}
    node_initial_state: list[InitialValue] = []
    node_calls = {row.path: row for row in plan.instructions
                  if isinstance(row, Instruction) and row.kind != "delay_read"}
    node_indices = {call.path: index for index, call in enumerate(plan.calls)}
    for path in node_indices:
        call = node_calls[path]
        node = call.node
        node_type = _NODE_TYPES.get(type(node))
        if isinstance(node, Relay) and type(node).step is Relay.step:
            node_type = _NODE_TYPES[Relay]
        min_inputs = 0 if isinstance(node, Constant) else 1
        if node_type is None or not min_inputs <= len(call.inputs) <= MAX_NODE_INPUTS or len(call.outputs) != 1:
            raise ValueError(f"No C implementation for {call.path} ({node.type_name})")
        shared_type = node_type.sample_type or node_type.output_type or slot_types[call.outputs[0]]
        expected_inputs = node_type.input_types or tuple(shared_type for _ in call.inputs)
        expected_output = node_type.output_type or node_type.sample_type or slot_types[call.outputs[0]]
        if (len(expected_inputs) != len(call.inputs) or
                any(expected is not None and slot_types[slot] != expected
                    for slot, expected in zip(call.inputs, expected_inputs)) or
                slot_types[call.outputs[0]] != expected_output or
                (node_type.sample_type is not None and any(
                    slot_types[slot] != node_type.sample_type for slot in (*call.inputs, *call.outputs)))):
            raise ValueError(f"Port types do not match the C operator at {call.path}")
        expression_program = compile_expression(node.expression) if isinstance(node, Expression) else None
        native = CNode(f"node_{len(rows)}", node_type, node.type_name or "Expression", expression_program)
        params, state = ({}, {}) if expression_program is not None else operator_config(node)
        for name, value in params.items():
            target = f"{native.name}.{node_type.param_prefix}{name}"
            param_path = f"{call.path}.{name}"
            config[param_path] = InitialValue(target, finite_f32(value, param_path),
                                              name in node.nonnegative_parameters, param_path)
        for name, sample in state.items():
            value = finite_f32(sample, f"{call.path}.{name} initial state")
            node_initial_state.append(InitialValue(f"{native.name}.state.{name}", value))
        input_offset = len(instruction_inputs)
        instruction_inputs.extend(call.inputs)
        rows.append(OperatorRow(call.path, native, call.inputs, call.outputs[0], input_offset))

    domain_rows: list[int] = []
    tick_rows: list[TickRow] = []
    domains: list[DomainRow] = []
    domain_ids = {name: index for index, name in enumerate(plan.domains or (None,))}
    channel_indices = {route.id: index for index, route in enumerate(plan.routes)}
    for domain in domain_ids:
        timing = plan.timing[domain]
        indices = tuple(node_indices[call.path] for call in plan.node_calls(domain))
        offset = len(tick_rows)
        for index in plan.domain_steps[domain].rows:
            row = plan.instructions[index]
            ref = channel_indices[row.route.id] if isinstance(row, CdcInstruction) else node_indices[row.path]
            tick_rows.append(TickRow(f"CS_TICK_ROW_{row.kind.upper()}", ref))
        group = SlotGroup(offset, len(tick_rows) - offset)
        domains.append(DomainRow(domain or "default", _append_group(domain_rows, indices), group,
                                 timing.default_dt, timing.min_dt, timing.max_dt))

    channels: list[ChannelRow] = []
    fifo_size = 0
    for route in plan.routes:
        spec = route.config
        capacity = (spec.capacity or 8) if spec.type == "fifo" else 0
        if fifo_size + capacity > _UINT32_MAX:
            raise ValueError("CDC FIFO storage exceeds the C slot range")
        dtype = plan.signal_types[route.destination]
        channels.append(ChannelRow(
            link_id=route.link_id,
            mode=_CDC_MODES[spec.type],
            src_slot=signal_slots[route.source],
            dst_slot=signal_slots[route.destination],
            from_domain=_UINT32_MAX if route.input_port is not None else domain_ids[route.producer],
            to_domain=domain_ids[route.consumer],
            fifo_offset=fifo_size,
            fifo_capacity=capacity,
            init=validate_value(initial_value(dtype) if spec.init is None else spec.init, dtype, route.id),
            dtype=dtype,
        ))
        fifo_size += capacity
    return CLayout(
        rows=rows, instruction_inputs=tuple(instruction_inputs), domain_rows=domain_rows,
        tick_rows=tick_rows, domains=domains,
        config=config, node_initial_state=node_initial_state,
        inputs={port: signal_slots[f"in.{port}"] for port in plan.root.input_ports},
        outputs={port: signal_slots[signal] for port, signal in plan.outputs.items()},
        channels=channels, fifo_size=fifo_size, signal_names=plan.names, slot_types=slot_types,
        node_oids=[NodeOidAddress(path, node.oid_path or ())
                   for path, node in plan.resolved_pipeline.nodes.items()],
        scalar_only=not channels and all(slot_type in ("f32", "bool", "i32") for slot_type in slot_types),
    )


def _constants(layout: CLayout) -> dict[str, int]:
    constants = {"CDC_COUNT": len(layout.channels), "CONFIG_COUNT": len(layout.config)}
    groups = (
        ("DOMAIN", [(domain.name, index) for index, domain in enumerate(layout.domains)]),
        ("IN", layout.inputs.items()),
        ("OUT", layout.outputs.items()),
    )
    for prefix, entries in groups:
        for name, value in entries:
            label = re.sub(r"[^A-Za-z0-9_]", "_", name).upper()
            key = f"{prefix}_{label}"
            if key in constants:
                raise ValueError(f"Duplicate generated C constant {key!r}")
            constants[key] = value
            if prefix in ("IN", "OUT"):
                type_key = f"TYPE_{key}"
                constants[type_key] = _type_id(layout.slot_types[value])
    for index, path in enumerate(layout.config):
        label = re.sub(r"[^A-Za-z0-9_]", "_", path).upper()
        key = f"CONFIG_{label}"
        while key in constants:
            key = f"{key}_{index}"
        constants[key] = index
    return constants


def _c_float(value: float) -> str:
    rounded = struct.unpack("f", struct.pack("f", value))[0]
    return rounded.hex() + "f"


def _c_type(dtype: PortType) -> str:
    kind = _type_id(dtype)
    return f"UINT32_C(0x{kind:08x})" if isinstance(dtype, StructType) else f"CS_VALUE_{dtype.upper()}"


def _c_value(sample: SignalValue, dtype: PortType) -> str:
    kind = _c_type(dtype)
    if isinstance(dtype, StructType):
        payload = ", ".join(f"0x{byte:02x}" for byte in encode_sample(dtype, sample))
        return f"{{.type = {kind}, .as = {{.structure = {{.bytes = {{{payload}}}}}}}}}"
    if dtype == "f32":
        value = _c_float(sample)
    elif dtype == "f64":
        value = sample.hex()
    elif dtype == "bool":
        return f"{{.type = {kind}, .as = {{.scalar = {{.boolean = {'true' if sample else 'false'}}}}}}}"
    else:
        value = str(sample) + ("u" if dtype == "u32" else "")
    return f"{{.type = {kind}, .as = {{.scalar = {{.{dtype} = {value}}}}}}}"


def _comment(text: str) -> str:
    return " ".join(text.split()).replace("*/", "* /")


def _c_string(value: str) -> str:
    return '"' + "".join(chr(byte) if 32 <= byte <= 126 and byte not in b'"\\?'
                         else f"\\{byte:03o}" for byte in value.encode("utf-8")) + '"'


def _runtime_directory() -> Path:
    source = Path(__file__).resolve().parents[3] / "c_runtime"
    if (source / "cs_runtime.h").is_file():
        return source
    try:
        installed = distribution("casf-control")
    except PackageNotFoundError:
        installed = None
    if installed is not None:
        relative = ("share", "casf-control", "c_runtime", "cs_runtime.h")
        target = Path(installed.locate_file(Path(*relative)))
        if target.is_file():
            return target.parent
        for entry in installed.files or ():
            if entry.parts[-4:] == relative:
                header = Path(installed.locate_file(entry))
                if header.is_file():
                    return header.parent
    raise FileNotFoundError("C runtime files are missing from casf-control")


def export_c(plan: ExecutionTable, directory: str | Path, symbol: str = "cs_model") -> tuple[Path, Path]:
    """Write model C tables and the portable runtime needed to compile them."""
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", symbol) or symbol.lower() in {"cs", "cs_pipeline"}:
        raise ValueError("Expected a C identifier distinct from the shared runtime")
    layout = _layout(plan)
    context = {
        "symbol": symbol, "prefix": symbol.upper(), "layout": layout,
        "constants": _constants(layout), "artifact_version": _ARTIFACT_VERSION,
    }
    env = Environment(loader=PackageLoader("casf_control.compiler", "templates"),
                      undefined=StrictUndefined, autoescape=False,
                      trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True)
    env.filters.update(c_float=_c_float, c_value=_c_value, c_type=_c_type, c_comment=_comment, c_string=_c_string)
    header = env.get_template("pipeline.h.j2").render(context)
    source = env.get_template("pipeline.c.j2").render(context)

    output = Path(directory)
    runtime = output / "c_runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    source_runtime = _runtime_directory()
    if source_runtime.resolve() != runtime.resolve():
        for resource in source_runtime.iterdir():
            if resource.suffix in (".c", ".h"):
                copyfile(resource, runtime / resource.name)
    header_path = output / f"{symbol}_pipeline.h"
    source_path = output / f"{symbol}_pipeline.c"
    header_path.write_text(header, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")
    return header_path, source_path
