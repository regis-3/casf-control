"""Generate static C pipeline data; operator implementations remain in c_runtime/control_model_ops.c."""

from __future__ import annotations

import math
import re
import struct
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Tuple

if TYPE_CHECKING:
    from ..execution.pipeline import CompiledPlan, Pipeline


OP_INFO = {
    "ConstSource": ("CONTROL_MODEL_OP_CONST_SOURCE", 0, 1, 1, 0),
    "Integrator": ("CONTROL_MODEL_OP_INTEGRATOR", 1, 1, 1, 1),
    "KinematicsCos": ("CONTROL_MODEL_OP_KINEMATICS_COS", 2, 1, 1, 0),
    "PID_Advanced": ("CONTROL_MODEL_OP_PID_ADVANCED", 1, 1, 3, 1),
    "PID_Basic": ("CONTROL_MODEL_OP_PID_BASIC", 1, 1, 3, 1),
    "Subtractor": ("CONTROL_MODEL_OP_SUBTRACTOR", 2, 1, 0, 0),
    "Clamp": ("CONTROL_MODEL_OP_CLAMP", 1, 1, 1, 0),
    "MotorInertia1D": ("CONTROL_MODEL_OP_MOTOR_INERTIA_1D", 1, 2, 3, 2),
    "Gain": ("CONTROL_MODEL_OP_GAIN", 1, 1, 1, 0),
    "Mux2": ("CONTROL_MODEL_OP_MUX2", 3, 1, 0, 0),
    "ZOH": ("CONTROL_MODEL_OP_ZOH", 1, 1, 0, 0),
    "UnitDelay": ("CONTROL_MODEL_OP_UNIT_DELAY", 1, 1, 0, 1),
}

C_ARTIFACT_VERSION = 1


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
        if row.op_type not in OP_INFO:
            raise ValueError(f"No static C operator for {row.op_type!r} at {row.path!r}")
        op, ni, no, nc, ns = OP_INFO[row.op_type]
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

    upper = symbol.upper()
    macros: Dict[str, int] = {}
    for name, domain_id in layout["domains"].items():
        macro = f"{upper}_DOMAIN_{_macro_part(name)}"
        if macro in macros:
            raise ValueError(f"C macro collision: {macro}")
        macros[macro] = domain_id
    for domain_name, index in plan.indices.items():
        for direction, ports in (("IN", index.in_ports), ("OUT", index.out_ports)):
            for port_name, slot in ports.items():
                macro = f"{upper}_{direction}_{_macro_part(domain_name)}_{_macro_part(port_name)}"
                if macro in macros:
                    raise ValueError(f"C macro collision: {macro}")
                macros[macro] = slot
    macro_lines = "\n".join(f"#define {name} {value}u" for name, value in macros.items())
    sizes = {
        "ROW_COUNT": len(row_values), "SLOT_COUNT": len(slots),
        "DOMAIN_ROW_COUNT": len(domain_rows), "DOMAIN_COUNT": len(domains),
        "POOL_SIZE": layout["pool_size"], "NEXT_STATE_COUNT": next_state_count,
        "CONFIG_COUNT": len(config_slots), "TOP_OUTPUT_COUNT": len(top_outputs),
        "CDC_CHANNEL_COUNT": layout["channel_count"], "FIFO_SIZE": layout["fifo_size"],
    }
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
        f"sizeof(ControlModelCdcDesc) * {max(1, sizes['CDC_CHANNEL_COUNT'])}u",
        "sizeof(ControlModelPipelinePlan)",
    ))
    guard = f"{upper}_PIPELINE_H"
    header = f"""/* Generated model interface. Operator code is in control_model_ops.c. */
#ifndef {guard}
#define {guard}
#include "control_model_pipeline.h"

#define {upper}_ARTIFACT_VERSION {C_ARTIFACT_VERSION}u
#if CONTROL_MODEL_C_ARTIFACT_VERSION != {upper}_ARTIFACT_VERSION
#error "Generated model and control_model C runtime artifact versions differ"
#endif

{size_lines}
#define {upper}_RAM_OBJECT_BYTES ({ram_bytes})
#define {upper}_FLASH_OBJECT_BYTES ({flash_bytes})

{macro_lines}

bool {symbol}_init(void);
void {symbol}_reset(void);
bool {symbol}_step(uint32_t domain, float dt, bool has_dt);
ControlModelPipeline *{symbol}_instance(void);
float *{symbol}_pool_data(void);

#endif
"""
    source = "\n\n".join([
        f'#include "{symbol}_pipeline.h"',
        f"static float {symbol}_pool[{max(1, layout['pool_size'])}];\n"
        f"static float {symbol}_next[{max(1, next_state_count)}];\n"
        f"static ControlModelCdcState {symbol}_cdc_states[{max(1, layout['channel_count'])}];\n"
        f"static float {symbol}_fifo[{max(1, layout['fifo_size'])}];",
        _array("float", f"{symbol}_initial", init_values),
        _array("uint32_t", f"{symbol}_slots", [f"{value}u" for value in slots]),
        _array("ControlModelOpRow", f"{symbol}_rows", row_values),
        _array("uint32_t", f"{symbol}_domain_rows", [f"{value}u" for value in domain_rows]),
        _array("ControlModelDomainDesc", f"{symbol}_domains", domain_values),
        _array("uint32_t", f"{symbol}_config_slots", [f"{value}u" for value in config_slots]),
        _array("uint32_t", f"{symbol}_top_outputs", [f"{value}u" for value in top_outputs]),
        _array("ControlModelCdcDesc", f"{symbol}_cdc_desc", cdc_values),
        f"""static const ControlModelPipelinePlan {symbol}_plan = {{
    {symbol}_rows, {len(row_values)}u, {symbol}_slots, {len(slots)}u,
    {symbol}_domain_rows, {symbol}_domains, {len(domains)}u,
    {symbol}_initial, {symbol}_config_slots, {len(config_slots)}u,
    {symbol}_top_outputs, {len(top_outputs)}u, {layout['pool_size']}u, {next_state_count}u
}};
static ControlModelPipeline {symbol}_runtime = {{
    &{symbol}_plan, {symbol}_pool, {symbol}_next,
    {{{symbol}_cdc_desc, {symbol}_cdc_states, {layout['channel_count']}u,
      {symbol}_fifo, {layout['fifo_size']}u, {symbol}_pool, {layout['pool_size']}u, {len(domains)}u}},
    false
}};

bool {symbol}_init(void) {{ return control_model_pipeline_init(&{symbol}_runtime); }}
void {symbol}_reset(void) {{ control_model_pipeline_reset(&{symbol}_runtime); }}
bool {symbol}_step(uint32_t domain, float dt, bool has_dt) {{
    return control_model_pipeline_step(&{symbol}_runtime, domain, dt, has_dt);
}}
ControlModelPipeline *{symbol}_instance(void) {{ return &{symbol}_runtime; }}
float *{symbol}_pool_data(void) {{ return {symbol}_pool; }}
""",
    ]) + "\n"
    output = Path(directory)
    output.mkdir(parents=True, exist_ok=True)
    header_path = output / f"{symbol}_pipeline.h"
    source_path = output / f"{symbol}_pipeline.c"
    header_path.write_text(header, encoding="utf-8")
    source_path.write_text(source, encoding="utf-8")
    return header_path, source_path
