from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .schema import Domain

StepFn = Callable[[float, List[float], List[int], List[int], List[int], List[int]], None]


@dataclass
class Instruction:
    """Сирий рядок інструкції на етапі компіляції."""
    path: str
    op_type: str
    domain: str
    unit: str
    params: Dict[str, Any]
    in_slots: List[int]
    out_slots: List[int]
    cfg_slots: List[int] = field(default_factory=list)
    state_slots: List[int] = field(default_factory=list)


@dataclass(frozen=True)
class ExecutableRow:
    """Скомпільований рядок головної таблиці ExecutionTable."""
    op_idx: int
    path: str
    domain: str
    unit: str
    step_fn: StepFn
    in_slots: List[int]
    out_slots: List[int]
    cfg_slots: List[int]
    state_slots: List[int]


@dataclass
class Index:
    """Універсальний індекс вибірки рядків з головної таблиці."""
    name: str
    spec: Optional[Domain] = None
    row_indices: List[int] = field(default_factory=list)
    in_ports: Dict[str, int] = field(default_factory=dict)
    out_ports: Dict[str, int] = field(default_factory=dict)


class Pipeline:
    """Єдина плоска таблиця виконання + суцільний масив пам'яті pool[] (сигнали + конфіги + стани)."""

    def __init__(
        self,
        schema_id: str,
        unit: str,
        pool_size: int,
        slot_names: Dict[str, int],
        cfg_slot_names: Dict[str, int],
        state_slot_names: Dict[str, int],
        init_values: Dict[int, float],
        table: List[ExecutableRow],
        indices: Dict[str, Index],
        top_out_ports: Dict[str, int],
    ) -> None:
        self.schema_id = schema_id
        self.unit = unit
        self._pool: List[float] = [0.0] * pool_size
        self._slot_names = slot_names
        self._cfg_slot_names = cfg_slot_names
        self._state_slot_names = state_slot_names
        self._cfg_slot_ids: set[int] = set(cfg_slot_names.values())
        self._init_values = dict(init_values)
        self.table = table
        self.indices = indices
        self._top_out_ports = top_out_ports
        self.enabled: bool = True

        for slot, val in self._init_values.items():
            self._pool[slot] = val

    @property
    def index_names(self) -> List[str]:
        return list(self.indices.keys())

    def resolve_slot(self, signal_path: str) -> int:
        """Повертає числовий індекс у pool[] один раз при ініціалізації для O(1) читання."""
        for mapping in (self._slot_names, self._state_slot_names, self._cfg_slot_names):
            if signal_path in mapping:
                return mapping[signal_path]
        out_alias = f"{signal_path}.out"
        if out_alias in self._slot_names:
            return self._slot_names[out_alias]
        raise KeyError(f"Unknown signal path '{signal_path}'.")

    def probe(self, signal_path: str) -> float:
        return self._pool[self.resolve_slot(signal_path)]

    def reset(self) -> None:
        """Скидає сигнальні та state-слоти у початковий стан, не чіпаючи конфігурацію."""
        for i in range(len(self._pool)):
            if i not in self._cfg_slot_ids:
                self._pool[i] = self._init_values.get(i, 0.0)

    def snapshot(self) -> List[float]:
        """Повертає повний знімок усієї пам'яті Pipeline (сигнали + стани інтеграторів + конфіги)."""
        return list(self._pool)

    def restore(self, pool_snapshot: List[float]) -> None:
        """Миттєво відновлює повний стан Pipeline зі знімка."""
        if len(pool_snapshot) != len(self._pool):
            raise ValueError(f"Snapshot size mismatch: expected {len(self._pool)}, got {len(pool_snapshot)}.")
        self._pool[:] = pool_snapshot

    def get_config(self) -> Dict[str, float]:
        return {path: self._pool[slot] for path, slot in self._cfg_slot_names.items()}

    def apply_config(self, config: Dict[str, Any]) -> int:
        applied = 0
        for path, val in config.items():
            if path in self._cfg_slot_names and isinstance(val, (int, float)):
                self._pool[self._cfg_slot_names[path]] = float(val)
                applied += 1
        return applied

    def step(
        self,
        dt: Optional[float] = None,
        index: Optional[str] = None,
        inputs: Optional[Dict[str, float]] = None,
    ) -> Dict[str, float]:
        if index is None:
            if len(self.indices) != 1:
                raise ValueError(f"Specify index explicitly from: {list(self.indices.keys())}")
            index = next(iter(self.indices.keys()))

        idx = self.indices[index]
        if idx.spec is not None:
            raw_dt = dt if dt is not None else (idx.spec.dt or 0.0)
            safe_dt = idx.spec.clamp_dt(raw_dt)
        else:
            safe_dt = dt if dt is not None else 0.0

        if inputs:
            for port_name, val in inputs.items():
                if port_name in idx.in_ports:
                    self._pool[idx.in_ports[port_name]] = float(val)

        if self.enabled:
            for row_id in idx.row_indices:
                row = self.table[row_id]
                row.step_fn(safe_dt, self._pool, row.in_slots, row.out_slots, row.cfg_slots, row.state_slots)
        else:
            for out_idx in self._top_out_ports.values():
                self._pool[out_idx] = 0.0

        return {name: self._pool[slot] for name, slot in idx.out_ports.items()}
