from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from .plan import ResolvedLeaf, SlicedModel
from .cdc import CdcChannel, create_cdc
from .pipeline import CdcLink, CompiledCdcLink, PoolStepFn
from .flat_executor import execute_flat_domain
from ..model.schema import DirectStepFn, Domain
from .operators import OPS


def _order_combinational_wires(
    sliced: SlicedModel,
) -> Tuple[Dict[str, List[ResolvedLeaf]], Dict[str, List[Tuple[str, str]]], List[Tuple[str, str, CdcChannel]]]:
    """Order same-domain direct wires; keep clocked and cross-domain wires as channels."""
    leaves = {leaf.path: leaf for leaf in sliced.leaves}
    inputs = {f"{leaf.path}.in.{port}": leaf.path for leaf in sliced.leaves for port in OPS[leaf.op_type].in_ports}
    outputs = {f"{leaf.path}.out.{port}": leaf.path for leaf in sliced.leaves for port in OPS[leaf.op_type].out_ports}
    by_domain: Dict[str, List[ResolvedLeaf]] = {}
    for leaf in sliced.leaves:
        by_domain.setdefault(leaf.domain, []).append(leaf)

    direct: Dict[str, List[Tuple[str, str]]] = {}
    channels: List[Tuple[str, str, CdcChannel]] = []
    successors: Dict[str, List[str]] = {path: [] for path in leaves}
    indegree: Dict[str, int] = {path: 0 for path in leaves}
    for wire in sliced.wires:
        if wire.src not in outputs or wire.dst not in inputs:
            raise ValueError(f"Invalid wire: {wire.src} -> {wire.dst}")
        src_path, dst_path = outputs[wire.src], inputs[wire.dst]
        if wire.cdc_spec is None and leaves[src_path].domain == leaves[dst_path].domain:
            direct.setdefault(dst_path, []).append((wire.src, wire.dst))
            if OPS[leaves[dst_path].op_type].definition.execution != "delay":
                successors[src_path].append(dst_path)
                indegree[dst_path] += 1
        else:
            channels.append((wire.src, wire.dst, create_cdc(wire.cdc_spec)))

    ordered: Dict[str, List[ResolvedLeaf]] = {}
    for domain, domain_leaves in by_domain.items():
        ready = deque(leaf.path for leaf in domain_leaves if indegree[leaf.path] == 0)
        result: List[ResolvedLeaf] = []
        while ready:
            path = ready.popleft()
            result.append(leaves[path])
            for next_path in successors[path]:
                indegree[next_path] -= 1
                if indegree[next_path] == 0:
                    ready.append(next_path)
        if len(result) != len(domain_leaves):
            raise ValueError(f"Combinational loop in domain '{domain}'; add an explicit delay")
        ordered[domain] = result
    return ordered, direct, channels


class DirectRunner:
    """Direct node runner without flat pool overhead for tests or direct calls. / Прямий запуск вузлів без плоского пулу для тестів і прямих викликів."""

    def __init__(self, sliced: SlicedModel) -> None:
        self.sliced = sliced
        self.signals: Dict[str, float] = {}
        self._cfgs: Dict[str, Dict[str, float]] = {}
        self._states: Dict[str, Dict[str, float]] = {}
        self._state_inits: Dict[str, Dict[str, float]] = {}
        self._steps: Dict[str, DirectStepFn] = {}
        self._by_domain: Dict[str, List[ResolvedLeaf]] = {}
        self._cdcs: List[Tuple[str, str, CdcChannel]] = []

        self._by_domain, self._direct_wires, channels = _order_combinational_wires(sliced)
        for lf in sliced.leaves:
            spec = OPS[lf.op_type]
            assert spec.build_direct is not None
            self._cfgs[lf.path] = dict(lf.cfg)
            self._state_inits[lf.path] = dict(lf.state_init)
            self._states[lf.path] = dict(lf.state_init)
            self._steps[lf.path] = spec.build_direct(lf.params)
            for p in spec.in_ports:
                self.signals.setdefault(f"{lf.path}.in.{p}", 0.0)
            for p in spec.out_ports:
                self.signals.setdefault(f"{lf.path}.out.{p}", 0.0)

        self._cdcs = channels
        self._signal_domains = {
            f"{leaf.path}.{direction}.{port}": leaf.domain
            for leaf in sliced.leaves
            for direction, ports in (("in", OPS[leaf.op_type].in_ports), ("out", OPS[leaf.op_type].out_ports))
            for port in ports
        }

    def set_inputs(self, values: Dict[str, float]) -> None:
        for k, v in values.items():
            self.signals[k] = float(v)

    def get_signal(self, path: str) -> float:
        return self.signals[path]

    def reset(self) -> None:
        for k in self.signals:
            self.signals[k] = 0.0
        for path, init_map in self._state_inits.items():
            self._states[path] = dict(init_map)
        for _, _, ch in self._cdcs:
            ch.reset()

    def snapshot(self) -> Dict[str, Any]:
        return {
            "signals": dict(self.signals),
            "config": {path: dict(values) for path, values in self._cfgs.items()},
            "states": {path: dict(values) for path, values in self._states.items()},
            "channels": [channel.snapshot() for _, _, channel in self._cdcs],
        }

    def restore(self, snapshot: Dict[str, Any]) -> None:
        channels = snapshot["channels"]
        if (set(snapshot["signals"]) != set(self.signals)
                or set(snapshot["states"]) != set(self._states)
                or len(channels) != len(self._cdcs)):
            raise ValueError("Snapshot signal, state, or channel count mismatch")
        self.signals.update({key: float(value) for key, value in snapshot["signals"].items()})
        self._cfgs = {path: dict(values) for path, values in snapshot["config"].items()}
        self._states = {path: dict(values) for path, values in snapshot["states"].items()}
        for (_, _, channel), state in zip(self._cdcs, channels):
            channel.restore(state)

    def step_domain(
        self,
        domain_name: str,
        dt: Optional[float] = None,
        inputs: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        if inputs:
            self.set_inputs(inputs)
        dom = self.sliced.domains.get(domain_name, Domain(name=domain_name))
        safe_dt = dom.clamp_dt(dt)

        # Advance producer-clocked delays, then read the visible channel values.
        for src, _, ch in self._cdcs:
            if self._signal_domains[src] == domain_name:
                ch.commit()
        for src, dst, ch in self._cdcs:
            if self._signal_domains[dst] == domain_name:
                self.signals[dst] = ch.read()

        produced: Dict[str, float] = {}
        pending_states: Dict[str, Dict[str, float]] = {}
        delays = [leaf for leaf in self._by_domain.get(domain_name, ())
                  if OPS[leaf.op_type].definition.execution == "delay"]
        for leaf in delays:
            output = f"{leaf.path}.out.out"
            self.signals[output] = self._states[leaf.path]["prev"]
            produced[output] = self.signals[output]
        for lf in self._by_domain.get(domain_name, ()):
            if OPS[lf.op_type].definition.execution == "delay":
                continue
            for src, dst in self._direct_wires.get(lf.path, ()):
                self.signals[dst] = self.signals[src]
            spec = OPS[lf.op_type]
            ins = {p: self.signals[f"{lf.path}.in.{p}"] for p in spec.in_ports}
            outs = {p: self.signals[f"{lf.path}.out.{p}"] for p in spec.out_ports}
            next_state = dict(self._states[lf.path])
            self._steps[lf.path](safe_dt, ins, outs, self._cfgs[lf.path], next_state)
            pending_states[lf.path] = next_state
            for p, val in outs.items():
                sig = f"{lf.path}.out.{p}"
                self.signals[sig] = val
                produced[sig] = val

        # Capture all next states after every combinational output is available.
        for leaf in delays:
            for src, dst in self._direct_wires.get(leaf.path, ()):
                self.signals[dst] = self.signals[src]
            self._states[leaf.path]["prev"] = self.signals[f"{leaf.path}.in.in"]
        self._states.update(pending_states)
        for src, _, ch in self._cdcs:
            if self._signal_domains[src] == domain_name:
                ch.write(self.signals[src])

        return produced


@dataclass(frozen=True)
class TableRow:
    """Row in a flat-pool runner table. / Рядок у таблиці табличного виконавця."""

    row_id: int
    path: str
    domain: str
    step_fn: PoolStepFn
    in_slots: List[int]
    out_slots: List[int]
    cfg_slots: List[int]
    state_slots: List[int]
    op_type: str = ""


class TableRunner:
    """Flat-pool table runner for deterministic stepping, snapshots, and export prep. / Табличний виконавець над плоским масивом pool[] для знімків і детермінованого проходу."""

    def __init__(self, sliced: SlicedModel) -> None:
        self.sliced = sliced
        self.slot_names: Dict[str, int] = {}
        self.cfg_slots: Dict[str, int] = {}
        self.state_slots: Dict[str, int] = {}
        self._init_values: Dict[int, float] = {}
        self._next_slot = 0
        self.table: List[TableRow] = []
        self._domain_rows: Dict[str, List[int]] = {}
        self._cdcs: List[Tuple[int, int, CdcChannel]] = []

        ordered, direct_wires, channels = _order_combinational_wires(sliced)
        self._direct_wires: Dict[str, List[Tuple[int, int]]] = {}
        for lf in sliced.leaves:
            spec = OPS[lf.op_type]
            assert spec.build is not None
            in_s = [self._alloc_sig(f"{lf.path}.in.{p}") for p in spec.in_ports]
            out_s = [self._alloc_sig(f"{lf.path}.out.{p}") for p in spec.out_ports]
            cfg_s = [
                self._alloc_cfg(f"{lf.path}.cfg.{k}", float(lf.cfg.get(k, v)))
                for k, v in spec.cfg_ports.items()
            ]
            st_s = [
                self._alloc_state(f"{lf.path}.state.{k}", float(lf.state_init.get(k, v)))
                for k, v in spec.state_ports.items()
            ]
            row_id = len(self.table)
            self.table.append(
                TableRow(
                    row_id=row_id,
                    path=lf.path,
                    domain=lf.domain,
                    step_fn=spec.build(lf.params),
                    in_slots=in_s,
                    out_slots=out_s,
                    cfg_slots=cfg_s,
                    state_slots=st_s,
                    op_type=lf.op_type,
                )
            )
            self._domain_rows.setdefault(lf.domain, []).append(row_id)

        rows_by_path = {row.path: row.row_id for row in self.table}
        self._domain_rows = {
            domain: [rows_by_path[leaf.path] for leaf in leaves]
            for domain, leaves in ordered.items()
        }
        self._direct_wires = {
            path: [(self.slot_names[src], self.slot_names[dst]) for src, dst in wires]
            for path, wires in direct_wires.items()
        }
        self._cdcs = [
            (self.slot_names[src], self.slot_names[dst], channel)
            for src, dst, channel in channels
        ]
        self._slot_domains = {
            self.slot_names[f"{leaf.path}.{direction}.{port}"]: leaf.domain
            for leaf in sliced.leaves
            for direction, ports in (("in", OPS[leaf.op_type].in_ports), ("out", OPS[leaf.op_type].out_ports))
            for port in ports
        }
        self._cdc_links = [
            CompiledCdcLink.freeze(CdcLink(src, dst, self._slot_domains[src],
                                           self._slot_domains[dst], channel))
            for src, dst, channel in self._cdcs
        ]
        self._channels = [channel for _, _, channel in self._cdcs]

        self._pool: List[float] = [0.0] * self._next_slot
        self.reset()

    def _alloc_sig(self, name: str) -> int:
        if name in self.slot_names:
            return self.slot_names[name]
        idx = self._next_slot
        self._next_slot += 1
        self.slot_names[name] = idx
        return idx

    def _alloc_cfg(self, name: str, init: float) -> int:
        idx = self._next_slot
        self._next_slot += 1
        self.cfg_slots[name] = idx
        self._init_values[idx] = init
        return idx

    def _alloc_state(self, name: str, init: float) -> int:
        idx = self._next_slot
        self._next_slot += 1
        self.state_slots[name] = idx
        self._init_values[idx] = init
        return idx

    def set_inputs(self, values: Dict[str, float]) -> None:
        for name, val in values.items():
            if name in self.slot_names:
                self._pool[self.slot_names[name]] = float(val)

    def get_signal(self, name: str) -> float:
        return self._pool[self.slot_names[name]]

    def snapshot(self) -> Dict[str, Any]:
        return {"pool": list(self._pool), "channels": [channel.snapshot() for _, _, channel in self._cdcs]}

    def restore(self, snap: Dict[str, Any]) -> None:
        if len(snap["pool"]) != len(self._pool) or len(snap["channels"]) != len(self._cdcs):
            raise ValueError("Snapshot pool or channel count mismatch")
        self._pool[:] = [float(value) for value in snap["pool"]]
        for (_, _, channel), state in zip(self._cdcs, snap["channels"]):
            channel.restore(state)

    def reset(self) -> None:
        for i in range(len(self._pool)):
            self._pool[i] = self._init_values.get(i, 0.0)
        for _, _, ch in self._cdcs:
            ch.reset()

    def step_domain(
        self,
        domain_name: str,
        dt: Optional[float] = None,
        inputs: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        if inputs:
            self.set_inputs(inputs)
        dom = self.sliced.domains.get(domain_name, Domain(name=domain_name))
        safe_dt = dom.clamp_dt(dt)

        execute_flat_domain(self._pool, self.table, self._domain_rows.get(domain_name, ()),
                            self._cdc_links, self._channels, domain_name, safe_dt,
                            self._direct_wires)

        return {
            name: self._pool[slot]
            for name, slot in self.slot_names.items()
            if name in self.sliced.external_outputs
        }
