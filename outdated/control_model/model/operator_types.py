"""Versioned operator type declarations shared by Python and generated C metadata."""

from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import dataclass
from importlib.resources import files
from types import MappingProxyType
from typing import Mapping


@dataclass(frozen=True)
class PortType:
    name: str
    type: str


@dataclass(frozen=True)
class FieldType:
    name: str
    type: str
    default: float
    reset: str = "initial"
    ge: float | None = None
    gt: float | None = None
    le: float | None = None
    lt: float | None = None

    def valid(self, value: float) -> bool:
        return (math.isfinite(value) and
                (self.ge is None or value >= self.ge) and
                (self.gt is None or value > self.gt) and
                (self.le is None or value <= self.le) and
                (self.lt is None or value < self.lt))


@dataclass(frozen=True)
class OperatorType:
    id: int
    name: str
    c_enum: str
    c_step: str | None
    execution: str
    inputs: tuple[PortType, ...]
    outputs: tuple[PortType, ...]
    parameters: tuple[FieldType, ...]
    state: tuple[FieldType, ...]
    relations: tuple[tuple[str, str, str], ...] = ()
    state_init_parameter: str | None = None

    def index_of(self, group: str, name: str) -> int:
        return next(index for index, field in enumerate(getattr(self, group)) if field.name == name)

    def validate_config(self, config: Mapping[str, float]) -> None:
        for field in self.parameters:
            if not field.valid(config[field.name]):
                bounds = []
                for key in ("ge", "gt", "le", "lt"):
                    value = getattr(field, key)
                    if value is not None:
                        bounds.append(f"{field.name} { {'ge': '>=', 'gt': '>', 'le': '<=', 'lt': '<'}[key] } {value:g}")
                raise ValueError(f"{self.name} requires {' and '.join(bounds)}")
        for left, relation, right in self.relations:
            if relation == "le" and config[left] > config[right]:
                raise ValueError(f"{self.name} requires {left} <= {right}")


def _load_types() -> Mapping[str, OperatorType]:
    raw = json.loads(files("control_model.model").joinpath("operator_types.json").read_text(encoding="utf-8"))
    if raw.get("version") != 1:
        raise ValueError("Unsupported operator type catalog version")
    result: dict[str, OperatorType] = {}
    ids: set[int] = set()
    c_enums: set[str] = set()
    for item in raw["operators"]:
        op = OperatorType(
            id=item["id"], name=item["name"], c_enum=item["c_enum"],
            c_step=item["c_step"], execution=item["execution"],
            inputs=tuple(PortType(**port) for port in item["inputs"]),
            outputs=tuple(PortType(**port) for port in item["outputs"]),
            parameters=tuple(FieldType(**field) for field in item["parameters"]),
            state=tuple(FieldType(**field) for field in item["state"]),
            relations=tuple((r["left"], r["op"], r["right"]) for r in item.get("relations", ())),
            state_init_parameter=item.get("state_init_parameter"),
        )
        groups = (op.inputs, op.outputs, op.parameters, op.state)
        fields = (*op.parameters, *op.state)
        if (op.name in result or type(op.id) is not int or op.id in ids or op.c_enum in c_enums or
            op.execution not in ("step", "delay") or
            (op.execution == "step" and not op.c_step) or
            (op.execution == "delay" and op.c_step is not None) or
            not re.fullmatch(r"CS_OP_[A-Z0-9_]+", op.c_enum) or
            (op.c_step is not None and not re.fullmatch(r"[a-z][a-z0-9_]*", op.c_step)) or
            any(len({field.name for field in group}) != len(group) for group in groups) or
            any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", field.name)
                for group in groups for field in group) or
            any(field.type != "f32" for group in groups for field in group) or
            any(field.reset != "preserve" for field in op.parameters) or
            any(field.reset != "initial" for field in op.state) or
            any(not math.isfinite(field.default) or
                not math.isfinite(struct.unpack("f", struct.pack("f", field.default))[0])
                for field in fields) or
            any(left not in {field.name for field in op.parameters} or
                right not in {field.name for field in op.parameters} or relation != "le"
                for left, relation, right in op.relations)):
            raise ValueError(f"Invalid operator type declaration: {op.name}")
        ids.add(op.id)
        c_enums.add(op.c_enum)
        result[op.name] = op
    if ids != set(range(len(ids))):
        raise ValueError("Operator IDs must be contiguous and stable")
    return MappingProxyType(result)


OPERATOR_TYPES = _load_types()
