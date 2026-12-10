"""Resolved slice data consumed by direct and table execution."""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Union

from ..model.schema import Domain


@dataclass
class ResolvedLeaf:
    path: str
    op_type: str
    domain: str
    cfg: Dict[str, float]
    state_init: Dict[str, float]
    params: Dict[str, Any]


@dataclass
class ResolvedWire:
    src: str
    dst: str
    cdc_spec: Optional[Union[str, Dict[str, Any]]]


@dataclass
class SlicedModel:
    model_id: str
    domains: Dict[str, Domain]
    leaves: List[ResolvedLeaf]
    wires: List[ResolvedWire]
    external_inputs: List[str]
    external_outputs: List[str]
