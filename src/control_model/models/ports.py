"""Define scalar and structured port types and validate runtime samples.

Validation checks a sample against its declared type and returns f32 samples
rounded to binary32. Structured samples are copied field by field and travel
as one value through the executor and CDC channels.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import TypeGuard

from ..numeric import as_f32, finite_f64

Scalar = bool | int | float
SignalValue = Scalar | dict[str, Scalar]

INTEGER_RANGES = {"i32": (-(2**31), 2**31 - 1), "u32": (0, 2**32 - 1)}
PORT_TYPES = {"f32", "f64", "bool", *INTEGER_RANGES}


@dataclass(frozen=True, init=False)
class StructType:
    """A named sample with an ordered set of scalar fields."""

    name: str
    fields: tuple[tuple[str, str], ...]

    def __init__(self, name: str, fields: Mapping[str, str]) -> None:
        if not is_name(name) or name in PORT_TYPES:
            raise ValueError(f"Invalid struct type name {name!r}")
        if not isinstance(fields, Mapping) or not fields:
            raise ValueError(f"{name} requires named scalar fields")
        for field, dtype in fields.items():
            if not is_name(field) or not isinstance(dtype, str) or dtype not in PORT_TYPES:
                raise ValueError(f"Invalid field {name}.{field}: {dtype!r}")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "fields", tuple(fields.items()))

    def __str__(self) -> str:
        return self.name


PortType = str | StructType


def is_name(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and bool(value) and value.strip() == value and "." not in value


TEMPERATURE_SAMPLE = StructType("TemperatureSample", {"temperature": "f32", "valid": "bool"})


def _validate_initial_scalar(value: object, label: str) -> None:
    if type(value) not in (bool, int, float) or (isinstance(value, float) and not isfinite(value)):
        raise ValueError(f"{label} must be a finite number or boolean")


def validate_initial_sample(value: object, label: str) -> None:
    if isinstance(value, Mapping):
        for field, sample in value.items():
            if not is_name(field):
                raise ValueError(f"{label} has an invalid field name {field!r}")
            _validate_initial_scalar(sample, f"{label}.{field}")
    else:
        _validate_initial_scalar(value, label)


def _validate_scalar(value: object, dtype: str, label: str) -> Scalar:
    if dtype == "f32":
        return as_f32(value, label)
    if dtype == "f64":
        if type(value) not in (int, float):
            raise ValueError(f"{label} must be a finite f64")
        return finite_f64(value, label)
    if dtype == "bool":
        if type(value) is bool:
            return value
        raise ValueError(f"{label} must be a bool")
    low, high = INTEGER_RANGES[dtype]
    if type(value) is int and low <= value <= high:
        return value
    raise ValueError(f"{label} must be a {dtype} integer")


def validate_value(value: object, dtype: PortType, label: str) -> SignalValue:
    if isinstance(dtype, str):
        return _validate_scalar(value, dtype, label)
    if not isinstance(value, Mapping) or value.keys() != {field for field, _ in dtype.fields}:
        fields = ", ".join(field for field, _ in dtype.fields)
        raise ValueError(f"{label} must be a {dtype.name} with fields {fields}")
    return {field: _validate_scalar(value[field], field_type, f"{label}.{field}")
            for field, field_type in dtype.fields}


def _initial_scalar(dtype: str) -> Scalar:
    if dtype == "bool":
        return False
    return 0 if dtype in INTEGER_RANGES else 0.0


def initial_value(dtype: PortType) -> SignalValue:
    if isinstance(dtype, StructType):
        return {field: _initial_scalar(field_type) for field, field_type in dtype.fields}
    return _initial_scalar(dtype)
