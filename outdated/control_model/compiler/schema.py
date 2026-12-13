from __future__ import annotations

import copy
import difflib
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

from ..execution.cdc import create_cdc
from ..execution.pipeline import BoundaryCdcLink, CdcLink, CompiledCdcLink, CompiledPlan, ExecutableRow, Index, Pipeline
from ..model.schema import BlockSchema, Domain, Node
from ..model.format import load_json_document, validate_schema_document
from ..model.parameters import finite_f32, validate_operator_config
from ..execution.operators import OPS
from .ir import Instruction


class GraphCompilationError(Exception):
    """Raised on invalid schema topology, type mismatch, or algebraic loop. / Виникає при помилці топології, типів або алгебраїчній петлі."""


def _finite_f32(value: Any, label: str) -> float:
    try:
        return finite_f32(value, label)
    except ValueError as exc:
        raise GraphCompilationError(str(exc)) from exc


def _validate_domain(domain: Domain) -> None:
    if domain.mode not in ("periodic", "event"):
        raise GraphCompilationError(f"Domain '{domain.name}' has unknown mode '{domain.mode}'")
    low = _finite_f32(domain.min_dt, f"Domain '{domain.name}' min_dt")
    high = _finite_f32(domain.max_dt, f"Domain '{domain.name}' max_dt")
    if low < 0 or high < low:
        raise GraphCompilationError(f"Domain '{domain.name}' has invalid dt bounds")
    if domain.dt is not None:
        default = _finite_f32(domain.dt, f"Domain '{domain.name}' dt")
        if not low <= default <= high:
            raise GraphCompilationError(f"Domain '{domain.name}' dt is outside [{low}, {high}]")


def _validate_operator(path: str, op_type: str, params: Dict[str, Any], state_init: Dict[str, float]) -> None:
    spec = OPS[op_type]
    allowed_params = set(spec.cfg_ports) | (
        {spec.definition.state_init_parameter} if spec.definition.state_init_parameter else set()
    )
    for name in params:
        if name not in allowed_params:
            raise GraphCompilationError(f"Unknown parameter '{name}' for {op_type} at '{path}'")
    for name in state_init:
        if name not in spec.state_ports:
            raise GraphCompilationError(f"Unknown state '{name}' for {op_type} at '{path}'")
    cfg = {name: _finite_f32(params.get(name, default), f"{path}.{name}")
           for name, default in spec.cfg_ports.items()}
    for name, value in state_init.items():
        _finite_f32(value, f"{path}.state.{name}")
    if spec.definition.state_init_parameter in params:
        alias = spec.definition.state_init_parameter
        _finite_f32(params[alias], f"{path}.{alias}")
    try:
        validate_operator_config(path, op_type, cfg)
    except ValueError as exc:
        raise GraphCompilationError(str(exc)) from exc


@dataclass
class SymbolTable:
    """Compilation symbol table allocating slots in the flat execution pool. / Таблиця символів компіляції для виділення слотів у плоскому пулі."""

    domains: Dict[str, Domain]
    next_slot: int = 0
    slot_names: Dict[str, int] = field(default_factory=dict)
    cfg_slot_names: Dict[str, int] = field(default_factory=dict)
    state_slot_names: Dict[str, int] = field(default_factory=dict)
    port_slot: Dict[str, int] = field(default_factory=dict)
    port_type: Dict[str, str] = field(default_factory=dict)
    port_direction: Dict[str, str] = field(default_factory=dict)
    instructions: List[Instruction] = field(default_factory=list)
    links: List[Tuple[str, str, Optional[Any]]] = field(default_factory=list)
    init_values: Dict[int, float] = field(default_factory=dict)

    def alloc(self, name: str, dtype: str = "f32", init: float = 0.0, is_cfg: bool = False, is_state: bool = False, direction: Optional[str] = None) -> int:
        idx = self.next_slot
        self.next_slot += 1
        if is_cfg:
            self.cfg_slot_names[name] = idx
        elif is_state:
            self.state_slot_names[name] = idx
        else:
            self.slot_names[name] = idx
        self.port_type[name] = dtype
        if direction is not None:
            self.port_direction[name] = direction
        if init != 0.0:
            self.init_values[idx] = init
        return idx

    def alloc_port(self, name: str, dtype: str, direction: str) -> int:
        if name in self.port_slot:
            if self.port_type[name] != dtype or self.port_direction[name] != direction:
                raise GraphCompilationError(f"Conflicting port declaration '{name}'")
            return self.port_slot[name]
        slot = self.alloc(name, dtype, direction=direction)
        self.port_slot[name] = slot
        return slot


class NodeFlattener:
    """Flattens hierarchical composite nodes into flat instructions and resolved links. / Розгортає ієрархічне дерево вузлів у плоский список інструкцій."""

    def __init__(self, schemas: Dict[str, BlockSchema], ir: SymbolTable, root_id: Optional[str] = None) -> None:
        self.schemas = schemas
        self.ir = ir
        self.override_paths: List[str] = []
        self._stack: List[str] = [root_id] if root_id else []

    def _register_domains(self, domains: Dict[str, Domain]) -> None:
        for name, spec in domains.items():
            _validate_domain(spec)
            if name in self.ir.domains and self.ir.domains[name] != spec:
                raise GraphCompilationError(f"Conflicting domain definition '{name}'")
            self.ir.domains[name] = spec

    def visit(self, node: Node, prefix: str, domain: str, unit: str, overrides: Dict[str, Any]) -> None:
        curr_dom = node.domain or domain
        curr_unit = node.unit or unit
        if isinstance(node, BlockSchema):
            self._register_domains(node.domains)

        self._alloc_boundary_ports(node, prefix)

        for child in node.nodes:
            cpath = f"{prefix}.{child.id}" if prefix else child.id
            cdom = child.domain or curr_dom
            cunit = child.unit or curr_unit
            cparams, child_ov = self._merge_params(child, overrides)
            if child.type in OPS and child.nodes:
                raise GraphCompilationError(f"Atomic operator '{child.type}' at '{cpath}' cannot have child nodes")
            if child.type not in OPS:
                for key in child.params:
                    if "." not in key:
                        raise GraphCompilationError(f"Unknown composite parameter '{key}' at '{cpath}'")
                    self.override_paths.append(f"{cpath}.{key}")
                if child.state_init:
                    raise GraphCompilationError(f"Composite node '{cpath}' cannot define state_init")

            if not child.nodes and child.type in OPS:
                self._visit_atomic(child, cpath, cdom, cunit, cparams)
            else:
                self._visit_composite(child, cpath, cdom, cunit, child_ov)

        self._bind_links(node, prefix)

    def _visit_atomic(self, node: Node, path: str, dom: str, unit: str, params: Dict[str, Any]) -> None:
        spec = OPS[node.type]  # type: ignore[index]
        _validate_operator(path, node.type, params, node.state_init)
        ins = [self.ir.alloc_port(f"{path}.{p}", "f32", "in") for p in spec.in_ports]
        outs = [self.ir.alloc_port(f"{path}.{p}", "f32", "out") for p in spec.out_ports]
        cfgs = [
            self.ir.alloc(
                name=f"{path}.{cname}",
                init=float(params.get(cname, default_val)),
                is_cfg=True,
            )
            for cname, default_val in spec.cfg_ports.items()
        ]
        states = [
            self.ir.alloc(
                name=f"{path}.state.{sname}",
                init=float(node.state_init.get(sname, params.get(spec.definition.state_init_parameter, default_val)
                                               if spec.definition.state_init_parameter else default_val)),
                is_state=True,
            )
            for sname, default_val in spec.state_ports.items()
        ]
        self.ir.instructions.append(Instruction(path, node.type, dom, unit, params, ins, outs, cfgs, states))  # type: ignore[arg-type]

    def _visit_composite(self, node: Node, path: str, dom: str, unit: str, overrides: Dict[str, Any]) -> None:
        if node.type and node.type in self._stack:
            cycle = " -> ".join([*self._stack, node.type])
            raise GraphCompilationError(f"Cyclic composite schema reference: {cycle}")
        base = self.schemas.get(node.type) if node.type else None
        if base is None and not node.nodes:
            raise GraphCompilationError(f"Unknown node type '{node.type}' at '{path}'.")
        if base is not None:
            self._register_domains(base.domains)
            for key in base.params:
                if "." not in key:
                    raise GraphCompilationError(f"Unknown composite parameter '{key}' at '{path}'")
                self.override_paths.append(f"{path}.{key}")
            if base.state_init:
                raise GraphCompilationError(f"Composite schema '{base.id}' cannot define state_init")

        eff_dom = node.domain or (base.domain if base and base.domain != "default" else None) or dom
        eff_unit = node.unit or (base.unit if base and base.unit != "default" else None) or unit
        merged_overrides = {**(base.params if base else {}), **overrides}

        merged = Node(
            id=node.id,
            domain=eff_dom,
            unit=eff_unit,
            inputs={**(base.inputs if base else {}), **node.inputs},
            outputs={**(base.outputs if base else {}), **node.outputs},
            children=list(base.nodes if base else []) + list(node.nodes),
            links=list(base.links if base else []) + list(node.links),
        )
        if node.type:
            self._stack.append(node.type)
        try:
            self.visit(merged, path, eff_dom, eff_unit, merged_overrides)
        finally:
            if node.type:
                self._stack.pop()

    def _alloc_boundary_ports(self, node: Node, prefix: str) -> None:
        for p, t in node.inputs.items():
            ep = f"{prefix}.in.{p}" if prefix else f"in.{p}"
            self.ir.alloc_port(ep, t, "in")
        for p, t in node.outputs.items():
            ep = f"{prefix}.out.{p}" if prefix else f"out.{p}"
            self.ir.alloc_port(ep, t, "out")

    @staticmethod
    def _merge_params(child: Node, parent_ov: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        # Propagate hierarchical overrides downward while preserving local node settings.
        params = copy.deepcopy(child.params)
        child_ov = {k: v for k, v in params.items() if "." in k}
        prefix = f"{child.id}."
        for k, v in parent_ov.items():
            if k.startswith(prefix):
                sub = k[len(prefix) :]
                params[sub] = v
                child_ov[sub] = v
        return params, child_ov

    def _bind_links(self, node: Node, prefix: str) -> None:
        for lnk in node.links:
            srcs = self._expand_group(lnk.src)
            dsts = self._expand_group(lnk.dst)
            if len(srcs) != len(dsts):
                raise GraphCompilationError(f"Port count mismatch: '{lnk.src}' -> '{lnk.dst}'.")
            for rs, rd in zip(srcs, dsts):
                s = self._resolve_ep(node.id, prefix, rs, "source")
                d = self._resolve_ep(node.id, prefix, rd, "destination")
                if self.ir.port_type[s] != self.ir.port_type[d]:
                    raise GraphCompilationError(f"Type mismatch: {s} -> {d}.")
                self.ir.links.append((s, d, lnk.cdc))

    @staticmethod
    def _expand_group(ep: str) -> List[str]:
        if ".[" in ep and ep.endswith("]"):
            head, body = ep.split(".[", 1)
            return [f"{head}.{p.strip()}" for p in body[:-1].split(",") if p.strip()]
        return [ep]

    def _resolve_ep(self, node_id: str, prefix: str, raw: str, role: str) -> str:
        if "." not in raw:
            raise GraphCompilationError(f"Invalid endpoint '{raw}' in '{node_id}'.")
        head, tail = raw.split(".", 1)
        base = f"{prefix}." if prefix else ""
        if head in ("in", "out"):
            if head != ("in" if role == "source" else "out"):
                raise GraphCompilationError(f"Invalid {role} port '{raw}' in '{node_id}'")
            ep = f"{base}{head}.{tail}"
        else:
            direction = "out" if role == "source" else "in"
            cands = (f"{base}{head}.{direction}.{tail}", f"{base}{head}.{tail}")
            ep = next((c for c in cands if c in self.ir.port_slot
                       and self.ir.port_direction[c] == direction), cands[-1])
        if ep not in self.ir.port_slot:
            raise GraphCompilationError(f"Endpoint '{ep}' does not exist.")
        if head not in ("in", "out") and self.ir.port_direction[ep] != direction:
            raise GraphCompilationError(f"Invalid {role} port '{raw}' in '{node_id}'")
        return ep


class SchemaCompiler:
    """Compiles schemas into a domain-indexed flat Pipeline with optional unit boundary slicing. / Компілює схеми у плоский Pipeline з підтримкою виділення межі (target_unit)."""

    def __init__(self, schemas_dirs: Union[str, Path, Iterable[Union[str, Path]]]) -> None:
        dirs = [schemas_dirs] if isinstance(schemas_dirs, (str, Path)) else list(schemas_dirs)
        self._schemas: Dict[str, BlockSchema] = {}
        schema_paths: Dict[str, Path] = {}
        for d in dirs:
            for p in sorted(Path(d).glob("*.json")):
                try:
                    raw = load_json_document(p.read_text(encoding="utf-8"))
                    validate_schema_document(raw)
                    s = BlockSchema.from_dict(raw)
                except (KeyError, TypeError, ValueError) as exc:
                    raise GraphCompilationError(f"Invalid schema file '{p}': {exc}") from exc
                if s.id in self._schemas:
                    raise GraphCompilationError(f"Duplicate schema ID '{s.id}' in '{schema_paths[s.id]}' and '{p}'")
                self._schemas[s.id] = s
                schema_paths[s.id] = p

    def list_units(self, schema_id: str) -> List[str]:
        pipe = self.compile(schema_id)
        return sorted({row.unit for row in pipe.table})

    def extract_unit_config(
        self,
        schema_id: str,
        target_unit: str,
        param_overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, float]:
        return self.compile(schema_id, param_overrides=param_overrides, target_unit=target_unit).get_config()

    def compile(
        self,
        schema_id: str,
        param_overrides: Optional[Dict[str, Any]] = None,
        target_unit: Optional[str] = None,
    ) -> Pipeline:
        """Compile and create one Python execution instance (compatibility API)."""
        return Pipeline(self.compile_plan(schema_id, param_overrides, target_unit))

    def compile_plan(
        self,
        schema_id: str,
        param_overrides: Optional[Dict[str, Any]] = None,
        target_unit: Optional[str] = None,
    ) -> CompiledPlan:
        """Resolve a schema into immutable tables without allocating runtime state."""
        if schema_id not in self._schemas:
            close = difflib.get_close_matches(schema_id, self._schemas, n=1)
            hint = f" Did you mean '{close[0]}'?" if close else " Check --schemas directories."
            raise GraphCompilationError(f"Schema '{schema_id}' not found.{hint}")
        root = self._schemas[schema_id]
        ir = SymbolTable(domains=dict(root.domains))

        flattener = NodeFlattener(self._schemas, ir, root_id=root.id)
        for key in root.params:
            if "." not in key:
                raise GraphCompilationError(f"Unknown composite parameter '{key}' at '{root.id}'")
        root_overrides = {**root.params, **(param_overrides or {})}
        flattener.visit(
            root, "", root.domain or "default", root.unit or "default", root_overrides
        )
        for endpoint in ir.port_slot:
            dtype = ir.port_type[endpoint]
            if dtype != "f32":
                raise GraphCompilationError(f"Unsupported port type '{dtype}' at '{endpoint}'; only f32 is supported")
        for path in (*flattener.override_paths, *root_overrides):
            if path not in ir.cfg_slot_names:
                raise GraphCompilationError(f"Unknown parameter override '{path}'")
        for inst in ir.instructions:
            if inst.domain != "default" and inst.domain not in ir.domains:
                raise GraphCompilationError(f"Unknown domain '{inst.domain}' at '{inst.path}'")

        slot_dom, direct_wires, cut_in_ports, cut_out_ports, cdc_links, boundary_cdc = self._link_and_partition(
            ir, target_unit, fallback_domain=root.domain if root.domain != "default" else None
        )

        table, indices = self._build_pipeline_tables(
            ir, root, slot_dom, direct_wires, target_unit, cut_in_ports, cut_out_ports
        )
        if target_unit is not None and not table:
            raise GraphCompilationError(f"Target unit '{target_unit}' has no operators")

        active_outputs = set(root.outputs) if target_unit is None else {
            name for index in indices.values() for name in index.out_ports if name in root.outputs
        }
        top_out = {
            p: self._trace_wire(ir.port_slot[f"out.{p}"], direct_wires)
            for p in root.outputs if p in active_outputs
        }
        active_cfgs = {
            k: v for k, v in ir.cfg_slot_names.items()
            if target_unit is None or any(k.startswith(f"{r.path}.") for r in table)
        }
        active_states = {
            k: v for k, v in ir.state_slot_names.items()
            if target_unit is None or any(k.startswith(f"{r.path}.") for r in table)
        }

        plan = CompiledPlan.build(
            schema_id=schema_id,
            unit=target_unit or "all",
            pool_size=ir.next_slot,
            slot_names=ir.slot_names,
            cfg_slot_names=active_cfgs,
            state_slot_names=active_states,
            init_values=ir.init_values,
            table=table,
            indices=indices,
            top_out_ports=top_out,
            cdc_links=cdc_links,
            boundary_cdc=tuple(boundary_cdc),
        )
        if target_unit is not None:
            plan = self._compact_slots(plan)
        return plan

    @staticmethod
    def _compact_slots(plan: CompiledPlan) -> CompiledPlan:
        used = set(plan.top_out_ports.values())
        for row in plan.table:
            used.update(row.in_slots)
            used.update(row.out_slots)
            used.update(row.cfg_slots)
            used.update(row.state_slots)
        for index in plan.indices.values():
            used.update(index.in_ports.values())
            used.update(index.out_ports.values())
        for link in plan.cdc_links:
            used.add(link.src_slot)
            used.add(link.dst_slot)

        addresses = {old: new for new, old in enumerate(sorted(used))}
        remap = addresses.__getitem__
        return replace(
            plan,
            pool_size=len(addresses),
            slot_names={name: remap(slot) for name, slot in plan.slot_names.items() if slot in used},
            cfg_slot_names={name: remap(slot) for name, slot in plan.cfg_slot_names.items()},
            state_slot_names={name: remap(slot) for name, slot in plan.state_slot_names.items()},
            init_values={remap(slot): value for slot, value in plan.init_values.items() if slot in used},
            table=tuple(replace(
                row,
                in_slots=tuple(map(remap, row.in_slots)),
                out_slots=tuple(map(remap, row.out_slots)),
                cfg_slots=tuple(map(remap, row.cfg_slots)),
                state_slots=tuple(map(remap, row.state_slots)),
            ) for row in plan.table),
            indices={name: replace(
                index,
                in_ports={port: remap(slot) for port, slot in index.in_ports.items()},
                out_ports={port: remap(slot) for port, slot in index.out_ports.items()},
            ) for name, index in plan.indices.items()},
            top_out_ports={name: remap(slot) for name, slot in plan.top_out_ports.items()},
            cdc_links=tuple(replace(link, src_slot=remap(link.src_slot), dst_slot=remap(link.dst_slot))
                            for link in plan.cdc_links),
        )

    @staticmethod
    def _link_and_partition(
        ir: SymbolTable,
        target_unit: Optional[str],
        fallback_domain: Optional[str] = None,
    ) -> Tuple[Dict[int, str], Dict[int, int], Dict[str, Tuple[str, int]], Dict[str, Tuple[str, int]], List[CdcLink], List[BoundaryCdcLink]]:
        driven: set[int] = set()
        for _, dst_ep, _ in ir.links:
            s_dst = ir.port_slot[dst_ep]
            if s_dst in driven:
                raise GraphCompilationError(f"Multiple drivers on '{dst_ep}'.")
            driven.add(s_dst)

        inst_slots = {s for inst in ir.instructions for s in (*inst.in_slots, *inst.out_slots)}
        slot_dom = {s: inst.domain for inst in ir.instructions for s in (*inst.in_slots, *inst.out_slots)}
        slot_units: Dict[int, set[str]] = {
            s: {inst.unit} for inst in ir.instructions for s in (*inst.in_slots, *inst.out_slots)
        }

        changed = True
        while changed:
            changed = False
            for src_ep, dst_ep, cdc in ir.links:
                s1, s2 = ir.port_slot[src_ep], ir.port_slot[dst_ep]
                if cdc is None:
                    if s1 in slot_dom and s2 not in slot_dom:
                        slot_dom[s2], changed = slot_dom[s1], True
                    elif s2 in slot_dom and s1 not in slot_dom:
                        slot_dom[s1], changed = slot_dom[s2], True
                if cdc is None and s1 not in inst_slots and s2 in slot_units:
                    before = len(slot_units.get(s1, ()))
                    slot_units.setdefault(s1, set()).update(slot_units[s2])
                    if len(slot_units[s1]) != before:
                        changed = True
                if cdc is None and s2 not in inst_slots and s1 in slot_units:
                    before = len(slot_units.get(s2, ()))
                    slot_units.setdefault(s2, set()).update(slot_units[s1])
                    if len(slot_units[s2]) != before:
                        changed = True

        slot_unit: Dict[int, str] = {
            s: next(iter(units)) for s, units in slot_units.items() if len(units) == 1
        }
        pass_dom = fallback_domain or (next(iter(ir.domains)) if len(ir.domains) == 1 else ("default" if not ir.domains else None))

        direct_wires: Dict[int, int] = {}
        cut_in_ports: Dict[str, Tuple[str, int]] = {}
        cut_out_ports: Dict[str, Tuple[str, int]] = {}
        cdc_links: List[CdcLink] = []
        boundary_cdc: List[BoundaryCdcLink] = []

        for src_ep, dst_ep, cdc in ir.links:
            s_src, s_dst = ir.port_slot[src_ep], ir.port_slot[dst_ep]
            d_src, d_dst = slot_dom.get(s_src), slot_dom.get(s_dst)
            u_src, u_dst = slot_unit.get(s_src), slot_unit.get(s_dst)

            # Partition boundary links when slicing a specific target unit.
            if target_unit is not None and u_src and u_dst and u_src != u_dst:
                if u_dst == target_unit:
                    dom_name = d_dst or "default"
                    if src_ep not in cut_in_ports:
                        port = src_ep
                        cut_in_ports[port] = (dom_name, s_dst)
                    else:
                        prev_dom, prev_slot = cut_in_ports[src_ep]
                        if prev_dom == dom_name and cdc is None:
                            direct_wires[s_dst] = prev_slot
                            port = src_ep
                        else:
                            port = dst_ep
                            cut_in_ports[port] = (dom_name, s_dst)
                    if cdc is not None:
                        desc = CompiledCdcLink.freeze(CdcLink(s_src, s_dst, d_src or dom_name,
                                                              dom_name, create_cdc(cdc)))
                        boundary_cdc.append(BoundaryCdcLink(
                            "input", port, src_ep, dst_ep, desc.producer_domain,
                            desc.consumer_domain, desc.mode, desc.init, desc.capacity,
                        ))
                    continue
                if u_src == target_unit:
                    cut_out_ports[src_ep] = (d_src or "default", s_src)
                    if cdc is not None:
                        desc = CompiledCdcLink.freeze(CdcLink(s_src, s_dst, d_src or "default",
                                                              d_dst or "default", create_cdc(cdc)))
                        boundary_cdc.append(BoundaryCdcLink(
                            "output", src_ep, src_ep, dst_ep, desc.producer_domain,
                            desc.consumer_domain, desc.mode, desc.init, desc.capacity,
                        ))
                    continue
                continue

            if target_unit is not None and u_src != target_unit and u_dst != target_unit:
                continue

            if cdc is None and d_src is None and d_dst is None:
                if pass_dom is None:
                    raise GraphCompilationError(
                        f"Pass-through link '{src_ep} -> {dst_ep}' has ambiguous domain across {sorted(ir.domains)}"
                    )
                slot_dom[s_src] = pass_dom
                slot_dom[s_dst] = pass_dom
                d_src = d_dst = pass_dom

            if cdc is not None or (d_src and d_dst and d_src != d_dst):
                cfg = {"type": cdc} if isinstance(cdc, str) else (cdc or {"type": "zoh"})
                init_val = float(cfg.get("init", 0.0))
                if init_val != 0.0:
                    ir.init_values[s_dst] = init_val
                cdc_links.append(CdcLink(
                    src_slot=s_src,
                    dst_slot=s_dst,
                    producer_domain=d_src or d_dst or "default",
                    consumer_domain=d_dst or d_src or "default",
                    channel=create_cdc(cfg),
                ))
            else:
                direct_wires[s_dst] = s_src

        for link in cdc_links:
            link.src_slot = SchemaCompiler._trace_wire(link.src_slot, direct_wires)
        return slot_dom, direct_wires, cut_in_ports, cut_out_ports, cdc_links, boundary_cdc

    def _build_pipeline_tables(
        self,
        ir: SymbolTable,
        root: BlockSchema,
        slot_dom: Dict[int, str],
        direct_wires: Dict[int, int],
        target_unit: Optional[str],
        cut_in_ports: Dict[str, Tuple[str, int]],
        cut_out_ports: Dict[str, Tuple[str, int]],
    ) -> Tuple[List[ExecutableRow], Dict[str, Index]]:
        active_insts = [
            inst for inst in ir.instructions
            if target_unit is None or inst.unit == target_unit
        ]
        prod_by_slot = {s: inst for inst in active_insts for s in inst.out_slots}

        by_dom: Dict[str, List[Instruction]] = {}
        for inst in active_insts:
            by_dom.setdefault(inst.domain, []).append(inst)
        if target_unit is None:
            for p in root.inputs:
                dom = slot_dom.get(ir.port_slot[f"in.{p}"])
                if dom is not None:
                    by_dom.setdefault(dom, [])
            for p in root.outputs:
                dom = slot_dom.get(self._trace_wire(ir.port_slot[f"out.{p}"], direct_wires))
                if dom is not None:
                    by_dom.setdefault(dom, [])

        table: List[ExecutableRow] = []
        indices: Dict[str, Index] = {}

        for dom, insts in by_dom.items():
            ordered = self._toposort(dom, insts, prod_by_slot, direct_wires)
            idx = Index(name=dom, spec=ir.domains.get(dom, Domain(name=dom)))
            for inst in ordered:
                op_spec = OPS[inst.op_type]
                assert op_spec.build is not None
                step_fn = op_spec.build(inst.params)
                row_id = len(table)
                table.append(
                    ExecutableRow(
                        row_id, inst.op_type, inst.path, dom, inst.unit, step_fn,
                        inst.in_slots, inst.out_slots, inst.cfg_slots, inst.state_slots
                    )
                )
                idx.row_indices.append(row_id)

            idx.in_ports = {
                p: ir.port_slot[f"in.{p}"] for p in root.inputs
                if slot_dom.get(ir.port_slot[f"in.{p}"]) == dom
            }
            idx.out_ports = {
                p: r for p in root.outputs
                if slot_dom.get(r := self._trace_wire(ir.port_slot[f"out.{p}"], direct_wires)) == dom
            }

            for ep_name, (p_dom, slot) in cut_in_ports.items():
                if p_dom == dom:
                    idx.in_ports[ep_name] = slot
            for ep_name, (p_dom, slot) in cut_out_ports.items():
                if p_dom == dom:
                    idx.out_ports[ep_name] = self._trace_wire(slot, direct_wires)

            indices[dom] = idx

        for name, slot in list(ir.slot_names.items()):
            ir.slot_names[name] = self._trace_wire(slot, direct_wires)

        return table, indices

    def _toposort(
        self,
        dom: str,
        insts: List[Instruction],
        prod_by_slot: Dict[int, Instruction],
        direct_wires: Dict[int, int],
    ) -> List[Instruction]:
        adj: Dict[str, List[str]] = {i.path: [] for i in insts}
        indeg: Dict[str, int] = {i.path: 0 for i in insts}

        for inst in insts:
            for i, s in enumerate(inst.in_slots):
                root_s = self._trace_wire(s, direct_wires)
                inst.in_slots[i] = root_s
                if OPS[inst.op_type].definition.execution != "delay" and root_s in prod_by_slot:
                    prod = prod_by_slot[root_s]
                    if prod.domain == dom and prod.path != inst.path:
                        adj[prod.path].append(inst.path)
                        indeg[inst.path] += 1

        q = deque(p for p, d in indeg.items() if d == 0)
        by_path = {i.path: i for i in insts}
        ordered: List[Instruction] = []
        while q:
            curr = q.popleft()
            ordered.append(by_path[curr])
            for nxt in adj[curr]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    q.append(nxt)

        if len(ordered) != len(insts):
            raise GraphCompilationError(f"Algebraic loop detected in '{dom}'.")
        return ordered

    @staticmethod
    def _trace_wire(slot: int, wires: Dict[int, int]) -> int:
        seen: set[int] = set()
        while slot in wires:
            if slot in seen:
                raise GraphCompilationError("Combinational wire loop detected.")
            seen.add(slot)
            slot = wires[slot]
        return slot
