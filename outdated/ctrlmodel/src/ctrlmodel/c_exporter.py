from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List

from .models.pipeline import Pipeline


def _c_ident(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_]", "_", name).upper()


def _c_float(val: float) -> str:
    s = f"{float(val):.8g}"
    if "." not in s and "e" not in s and "E" not in s:
        s += ".0"
    return s + "f"


class CTableExporter:
    """Exports a compiled Python Pipeline into a cm_table_t execution table for C runtime."""

    DEFAULT_OP_MAP: Dict[str, str] = {
        "_const": "CM_OP_CONST",
        "_integrator": "CM_OP_INTEGRATOR",
        "_kinematics_cos": "CM_OP_KINEMATICS_COS",
        "_pid_adv": "CM_OP_PID",
        "_pid_basic": "CM_OP_PID",
        "_sub": "CM_OP_SUBTRACTOR",
        "_clamp": "CM_OP_CLAMP",
        "_motor_1d": "CM_OP_MOTOR_1D",
        "_gain": "CM_OP_GAIN",
        "_mux2": "CM_OP_MUX2",
        "_zoh": "CM_OP_ZOH",
        "_unit_delay": "CM_OP_UNIT_DELAY",
    }

    @staticmethod
    def export(
        pipe: Pipeline,
        out_dir: str | Path,
        table_sym: str = "g_ctrl_exec_table",
        macro_prefix: str = "CTRL",
        op_id_map: Dict[str, str] | None = None,
    ) -> None:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)

        header_name = f"{table_sym}_data.h"
        source_name = f"{table_sym}_data.c"

        (out / header_name).write_text(
            CTableExporter._render_header(pipe, table_sym, macro_prefix), encoding="utf-8"
        )
        (out / source_name).write_text(
            CTableExporter._render_source(pipe, table_sym, macro_prefix, header_name, op_id_map),
            encoding="utf-8",
        )

    @staticmethod
    def _render_header(pipe: Pipeline, table_sym: str, macro_prefix: str) -> str:
        mp = _c_ident(macro_prefix)
        guard = f"{mp}_{_c_ident(table_sym)}_DATA_H"
        lines: List[str] = [
            f"#ifndef {guard}",
            f"#define {guard}",
            "",
            '#include "ctrlmodel.h"',
            "",
            f"#define {mp}_POOL_SIZE {len(pipe._pool)}u",
            f"#define {mp}_ROW_COUNT {len(pipe.table)}u",
            "",
            "/* Slot indices into float pool[] */",
        ]

        all_slots: Dict[str, int] = {}
        all_slots.update(pipe._slot_names)
        all_slots.update(pipe._state_slot_names)
        all_slots.update(pipe._cfg_slot_names)
        for name, slot in sorted(all_slots.items(), key=lambda kv: kv[1]):
            lines.append(f"#define {mp}_SLOT_{_c_ident(name)} {slot}u")

        lines.extend(["", "/* Domain IDs for cm_vm_step_domain() */"])
        for dom_idx, dom_name in enumerate(pipe.indices.keys()):
            lines.append(f"#define {mp}_DOM_{_c_ident(dom_name)} {dom_idx}u")
        lines.append(f"#define {mp}_DOM_COUNT {len(pipe.indices)}u")

        lines.extend([
            "",
            f"extern const cm_table_t {table_sym};",
            f"void {table_sym}_bind_ops(void);",
            "",
            f"#endif /* {guard} */",
            "",
        ])
        return "\n".join(lines)

    @staticmethod
    def _render_source(
        pipe: Pipeline,
        table_sym: str,
        macro_prefix: str,
        header_name: str,
        op_id_map: Dict[str, str] | None = None,
    ) -> str:
        mp = _c_ident(macro_prefix)
        op_map = dict(CTableExporter.DEFAULT_OP_MAP)
        if op_id_map:
            op_map.update(op_id_map)

        row_to_dom = {
            r_id: d_idx
            for d_idx, (_, idx) in enumerate(pipe.indices.items())
            for r_id in idx.row_indices
        }

        lines: List[str] = [
            f'#include "{header_name}"',
            '#include "cm_ops_registry.h"',
            "#include <stddef.h>",
            "",
            f"static const float s_{table_sym}_init_pool[{mp}_POOL_SIZE] = {{",
        ]
        for i, val in enumerate(pipe._pool):
            lines.append(f"    [{i}] = {_c_float(val)},")
        lines.extend(["};", ""])

        for r in pipe.table:
            if r.in_slots:
                lines.append(f"static const uint16_t s_{table_sym}_r{r.op_idx}_ins[] = {{ {', '.join(map(str, r.in_slots))} }};")
            if r.out_slots:
                lines.append(f"static const uint16_t s_{table_sym}_r{r.op_idx}_outs[] = {{ {', '.join(map(str, r.out_slots))} }};")
            if r.cfg_slots:
                lines.append(f"static const uint16_t s_{table_sym}_r{r.op_idx}_cfgs[] = {{ {', '.join(map(str, r.cfg_slots))} }};")
            if r.state_slots:
                lines.append(f"static const uint16_t s_{table_sym}_r{r.op_idx}_states[] = {{ {', '.join(map(str, r.state_slots))} }};")

        lines.extend([
            "",
            f"static const cm_row_t s_{table_sym}_base_rows[{mp}_ROW_COUNT] = {{",
        ])
        row_ops: List[str] = []
        for r in pipe.table:
            op_enum = op_map.get(r.step_fn.__name__, "CM_OP_ZOH")
            row_ops.append(op_enum)
            dom_idx = row_to_dom.get(r.op_idx, 0)
            ins_ptr = f"s_{table_sym}_r{r.op_idx}_ins" if r.in_slots else "NULL"
            outs_ptr = f"s_{table_sym}_r{r.op_idx}_outs" if r.out_slots else "NULL"
            cfgs_ptr = f"s_{table_sym}_r{r.op_idx}_cfgs" if r.cfg_slots else "NULL"
            states_ptr = f"s_{table_sym}_r{r.op_idx}_states" if r.state_slots else "NULL"
            lines.append(
                f"    /* [{r.op_idx}] {r.path} (domain={r.domain}) */ "
                f"{{ {op_enum}, {dom_idx}u, NULL, "
                f"{ins_ptr}, {len(r.in_slots)}u, "
                f"{outs_ptr}, {len(r.out_slots)}u, "
                f"{cfgs_ptr}, {len(r.cfg_slots)}u, "
                f"{states_ptr}, {len(r.state_slots)}u }},"
            )
        lines.extend(["};", ""])

        lines.append(f"static const uint16_t s_{table_sym}_row_ops[{mp}_ROW_COUNT] = {{")
        for i, op_enum in enumerate(row_ops):
            lines.append(f"    [{i}] = {op_enum},")
        lines.extend(["};", ""])

        lines.append(f"static cm_row_t s_{table_sym}_rows_bound[{mp}_ROW_COUNT];")
        lines.extend([
            "",
            f"void {table_sym}_bind_ops(void) {{",
            f"    for (uint16_t i = 0u; i < {mp}_ROW_COUNT; ++i) {{",
            f"        s_{table_sym}_rows_bound[i] = s_{table_sym}_base_rows[i];",
            f"        s_{table_sym}_rows_bound[i].step_fn = cm_registry_resolve(s_{table_sym}_row_ops[i]);",
            f"    }}",
            f"}}",
            "",
        ])

        dom_items = list(pipe.indices.items())
        for dom_idx, (dom_name, idx) in enumerate(dom_items):
            if idx.row_indices:
                vals = ", ".join(map(str, idx.row_indices))
                lines.append(f"static const uint16_t s_{table_sym}_dom{dom_idx}_rows[] = {{ {vals} }};")

        lines.extend([
            "",
            f"static const cm_domain_t s_{table_sym}_domains[{mp}_DOM_COUNT] = {{",
        ])
        for dom_idx, (dom_name, idx) in enumerate(dom_items):
            spec = idx.spec
            def_dt = spec.dt if (spec and spec.dt is not None) else 0.001
            min_dt = spec.min_dt if spec else 0.0
            max_dt = spec.max_dt if spec else 0.1
            rows_ptr = f"s_{table_sym}_dom{dom_idx}_rows" if idx.row_indices else "NULL"
            lines.append(
                f"    /* {dom_name} */ {{ {dom_idx}u, {rows_ptr}, {len(idx.row_indices)}u, "
                f"{_c_float(def_dt)}, {_c_float(min_dt)}, {_c_float(max_dt)} }},"
            )
        lines.extend(["};", ""])

        cfg_set = set(pipe._cfg_slot_names.values())
        lines.append(f"static const uint8_t s_{table_sym}_is_cfg[{mp}_POOL_SIZE] = {{")
        for i in range(len(pipe._pool)):
            lines.append(f"    [{i}] = {1 if i in cfg_set else 0}u,")
        lines.extend(["};", ""])

        top_outs = list(pipe._top_out_ports.values())
        if top_outs:
            lines.append(f"static const uint16_t s_{table_sym}_out_slots[] = {{ {', '.join(map(str, top_outs))} }};")
            out_ptr = f"s_{table_sym}_out_slots"
        else:
            out_ptr = "NULL"

        lines.extend([
            "",
            f"const cm_table_t {table_sym} = {{",
            f"    .rows = s_{table_sym}_rows_bound,",
            f"    .row_count = {mp}_ROW_COUNT,",
            f"    .domains = s_{table_sym}_domains,",
            f"    .domain_count = {mp}_DOM_COUNT,",
            f"    .init_pool = s_{table_sym}_init_pool,",
            f"    .is_cfg_mask = s_{table_sym}_is_cfg,",
            f"    .out_slots = {out_ptr},",
            f"    .out_slot_count = {len(top_outs)}u,",
            f"    .pool_size = {mp}_POOL_SIZE,",
            "};",
            "",
        ])
        return "\n".join(lines)
