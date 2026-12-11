"""Generate static C pipeline data; operator implementations remain in c_runtime/control_model_ops.c."""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from importlib.resources import files
from string import Template
from typing import TYPE_CHECKING, Dict, List, Tuple

from ..execution.operators import OPS

if TYPE_CHECKING:
    from ..execution.pipeline import CompiledPlan, Pipeline


C_OP_ENUM = {
    "ConstSource": "CONTROL_MODEL_OP_CONST_SOURCE",
    "Integrator": "CONTROL_MODEL_OP_INTEGRATOR",
    "KinematicsCos": "CONTROL_MODEL_OP_KINEMATICS_COS",
    "PID_Advanced": "CONTROL_MODEL_OP_PID_ADVANCED",
    "PID_Basic": "CONTROL_MODEL_OP_PID_BASIC",
    "Subtractor": "CONTROL_MODEL_OP_SUBTRACTOR",
    "Clamp": "CONTROL_MODEL_OP_CLAMP",
    "MotorInertia1D": "CONTROL_MODEL_OP_MOTOR_INERTIA_1D",
    "Gain": "CONTROL_MODEL_OP_GAIN",
    "Mux2": "CONTROL_MODEL_OP_MUX2",
    "ZOH": "CONTROL_MODEL_OP_ZOH",
    "UnitDelay": "CONTROL_MODEL_OP_UNIT_DELAY",
    "Adder": "CONTROL_MODEL_OP_ADDER",
    "Multiplier": "CONTROL_MODEL_OP_MULTIPLIER",
    "Divider": "CONTROL_MODEL_OP_DIVIDER",
    "LPF": "CONTROL_MODEL_OP_LPF",
    "Derivative": "CONTROL_MODEL_OP_DERIVATIVE",
    "RateLimiter": "CONTROL_MODEL_OP_RATE_LIMITER",
    "Deadband": "CONTROL_MODEL_OP_DEADBAND",
    "SaturateAsym": "CONTROL_MODEL_OP_SATURATE_ASYM",
}


def _op_info(op_type: str) -> Tuple[str, int, int, int, int]:
    spec = OPS[op_type]
    return (
        C_OP_ENUM[op_type],
        len(spec.in_ports),
        len(spec.out_ports),
        len(spec.cfg_ports),
        len(spec.state_ports),
    )


C_ARTIFACT_VERSION = 4


def _render_template(name: str, values: Dict[str, object]) -> str:
    template = files("control_model.compiler").joinpath("templates", name).read_text(encoding="utf-8")
    return Template(template).substitute(values)


def _f32(value: float) -> str:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("C float initializer must be finite")
    try:
        rounded = struct.unpack("f", struct.pack("f", value))[0]
    except OverflowError as exc:
        raise ValueError("C float initializer is out of range") from exc
    return rounded.hex() + "f"


def _array(type_name: str, name: str, values: List[str]) -> str:
    entries = ",\n    ".join(values or ["0"])
    return f"static const {type_name} {name}[{max(1, len(values))}] = {{\n    {entries}\n}};"


def _macro_part(value: str) -> str:
    part = re.sub(r"[^A-Za-z0-9_]", "_", value).upper().strip("_")
    if not part:
        raise ValueError(f"Cannot form a C macro from {value!r}")
    return part


def export_pipeline_c(pipeline: CompiledPlan | Pipeline, directory: str | Path, symbol: str = "generated_model") -> Tuple[Path, Path]:
    """Write one generated header and translation unit containing only model data."""
    from ..execution.pipeline import Pipeline

    plan = pipeline.plan if isinstance(pipeline, Pipeline) else pipeline
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", symbol):
        raise ValueError("symbol must be a valid ASCII C identifier")
    if symbol == "control_model":
        raise ValueError("symbol 'control_model' conflicts with the shared C runtime header")
    layout = plan.cdc_static_layout()
    domains = list(plan.indices)
    slots: List[int] = []
    next_state_count = 0
    row_values: List[str] = []
    for row in plan.table:
        if row.op_type not in C_OP_ENUM or row.op_type not in OPS:
            raise ValueError(f"No static C operator for {row.op_type!r} at {row.path!r}")
        op, ni, no, nc, ns = _op_info(row.op_type)
        counts = tuple(map(len, (row.in_slots, row.out_slots, row.cfg_slots, row.state_slots)))
        if counts != (ni, no, nc, ns):
            raise ValueError(f"C operator port count mismatch at {row.path!r}: {counts}")
        offsets = []
        for group in (row.in_slots, row.out_slots, row.cfg_slots, row.state_slots):
            offsets.append(len(slots))
            slots.extend(group)
        row_values.append("{" + ", ".join((
            op, f"{offsets[0]}u", f"{ni}u", f"{offsets[1]}u", f"{no}u",
            f"{offsets[2]}u", f"{nc}u", f"{offsets[3]}u", f"{ns}u",
            f"{next_state_count}u",
        )) + "}")
        next_state_count += ns

    domain_rows: List[int] = []
    domain_values: List[str] = []
    for name in domains:
        index = plan.indices[name]
        spec = index.spec
        row_offset = len(domain_rows)
        domain_rows.extend(index.row_indices)
        default_dt = spec.dt if spec is not None else None
        min_dt = spec.min_dt if spec is not None else 0.0
        max_dt = spec.max_dt if spec is not None else 0.1
        if min_dt > max_dt:
            raise ValueError(f"Invalid dt bounds for domain {name!r}")
        domain_values.append("{" + ", ".join((
            f"{row_offset}u", f"{len(index.row_indices)}u", _f32(default_dt or 0.0),
            _f32(min_dt), _f32(max_dt), f"{int(default_dt is not None)}u",
        )) + "}")

    cdc_values = ["{" + ", ".join((
        f"{item['mode']}u", f"{item['src_slot']}u", f"{item['dst_slot']}u",
        f"{item['producer_domain']}u", f"{item['consumer_domain']}u",
        f"{item['fifo_offset']}u", f"{item['fifo_capacity']}u", _f32(item["init"]),
    )) + "}" for item in layout["channels"]]
    init_values = [_f32(plan.init_values.get(i, 0.0)) for i in range(layout["pool_size"])]
    config_slots = list(plan.cfg_slot_names.values())
    top_outputs = list(plan.top_out_ports.values())
    input_slots = sorted({slot for index in plan.indices.values() for slot in index.in_ports.values()})
    output_slots = sorted({*top_outputs, *(slot for index in plan.indices.values() for slot in index.out_ports.values())})

    upper = symbol.upper()
    sizes = {
        "ROW_COUNT": len(row_values), "SLOT_COUNT": len(slots),
        "DOMAIN_ROW_COUNT": len(domain_rows), "DOMAIN_COUNT": len(domains),
        "POOL_SIZE": layout["pool_size"], "NEXT_STATE_COUNT": next_state_count,
        "CONFIG_COUNT": len(config_slots), "TOP_OUTPUT_COUNT": len(top_outputs),
        "INPUT_COUNT": len(input_slots), "OUTPUT_COUNT": len(output_slots),
        "CDC_CHANNEL_COUNT": layout["channel_count"], "FIFO_SIZE": layout["fifo_size"],
    }
    reserved_macros = {
        f"{upper}_PIPELINE_H",
        f"{upper}_ARTIFACT_VERSION",
        f"{upper}_RAM_OBJECT_BYTES",
        f"{upper}_FLASH_OBJECT_BYTES",
        *(f"{upper}_{name}" for name in sizes),
    }
    macros: Dict[str, int] = {}
    for name, domain_id in layout["domains"].items():
        macro = f"{upper}_DOMAIN_{_macro_part(name)}"
        if macro in macros or macro in reserved_macros:
            raise ValueError(f"C macro collision: {macro}")
        macros[macro] = domain_id
    for domain_name, index in plan.indices.items():
        for direction, ports in (("IN", index.in_ports), ("OUT", index.out_ports)):
            for port_name, slot in ports.items():
                macro = f"{upper}_{direction}_{_macro_part(domain_name)}_{_macro_part(port_name)}"
                if macro in macros or macro in reserved_macros:
                    raise ValueError(f"C macro collision: {macro}")
                macros[macro] = slot
    for config_id, path in enumerate(plan.cfg_slot_names):
        macro = f"{upper}_CONFIG_{_macro_part(path)}"
        if macro in macros or macro in reserved_macros:
            raise ValueError(f"C macro collision: {macro}")
        macros[macro] = config_id
    macro_lines = "\n".join(f"#define {name} {value}u" for name, value in macros.items())
    size_lines = "\n".join(f"#define {upper}_{name} {value}u" for name, value in sizes.items())
    ram_bytes = " + ".join((
        f"sizeof(float) * {max(1, sizes['POOL_SIZE'])}u",
        f"sizeof(float) * {max(1, sizes['NEXT_STATE_COUNT'])}u",
        f"sizeof(ControlModelCdcState) * {max(1, sizes['CDC_CHANNEL_COUNT'])}u",
        f"sizeof(float) * {max(1, sizes['FIFO_SIZE'])}u",
        "sizeof(ControlModelPipeline)",
    ))
    flash_bytes = " + ".join((
        f"sizeof(float) * {max(1, sizes['POOL_SIZE'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['SLOT_COUNT'])}u",
        f"sizeof(ControlModelOpRow) * {max(1, sizes['ROW_COUNT'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['DOMAIN_ROW_COUNT'])}u",
        f"sizeof(ControlModelDomainDesc) * {max(1, sizes['DOMAIN_COUNT'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['CONFIG_COUNT'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['TOP_OUTPUT_COUNT'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['INPUT_COUNT'])}u",
        f"sizeof(uint32_t) * {max(1, sizes['OUTPUT_COUNT'])}u",
        f"sizeof(ControlModelCdcDesc) * {max(1, sizes['CDC_CHANNEL_COUNT'])}u",
        "sizeof(ControlModelPipelinePlan)",
    ))
    guard = f"{upper}_PIPELINE_H"
    header = _render_template("pipeline.h.tpl", {
        "guard": guard, "upper": upper, "symbol": symbol,
        "artifact_version": C_ARTIFACT_VERSION, "size_lines": size_lines,
        "ram_bytes": ram_bytes, "flash_bytes": flash_bytes, "macro_lines": macro_lines,
    })
    arrays = "\n\n".join([
        _array("float", f"{symbol}_initial", init_values),
        _array("uint32_t", f"{symbol}_slots", [f"{value}u" for value in slots]),
        _array("ControlModelOpRow", f"{symbol}_rows", row_values),
        _array("uint32_t", f"{symbol}_domain_rows", [f"{value}u" for value in domain_rows]),
        _array("ControlModelDomainDesc", f"{symbol}_domains", domain_values),
        _array("uint32_t", f"{symbol}_config_slots", [f"{value}u" for value in config_slots]),
        _array("uint32_t", f"{symbol}_top_outputs", [f"{value}u" for value in top_outputs]),
        _array("uint32_t", f"{symbol}_input_slots", [f"{value}u" for value in input_slots]),
        _array("uint32_t", f"{symbol}_output_slots", [f"{value}u" for value in output_slots]),
        _array("ControlModelCdcDesc", f"{symbol}_cdc_desc", cdc_values),
    ])
    source = _render_template("pipeline.c.tpl", {
        "symbol": symbol, "arrays": arrays,
        "pool_capacity": max(1, layout["pool_size"]),
        "next_capacity": max(1, next_state_count),
        "cdc_capacity": max(1, layout["channel_count"]),
        "fifo_capacity": max(1, layout["fifo_size"]),
        "row_count": len(row_values), "slot_count": len(slots),
        "domain_count": len(domains), "config_count": len(config_slots),
        "top_output_count": len(top_outputs), "input_count": len(input_slots),
        "output_count": len(output_slots), "pool_size": layout["pool_size"],
        "next_state_count": next_state_count, "cdc_count": layout["channel_count"],
        "fifo_size": layout["fifo_size"],
    })
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    header_path = output / f"{symbol}_pipeline.h"
    source_path = output / f"{symbol}_pipeline.c"
    header_path.write_text(header, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")
    return header_path, source_path
