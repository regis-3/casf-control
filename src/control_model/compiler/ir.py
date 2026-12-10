"""Intermediate records used only while compiling a model."""

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class Instruction:
    """Flattened operator before ordering and slot resolution."""

    path: str
    op_type: str
    domain: str
    unit: str
    params: Dict[str, Any]
    in_slots: List[int]
    out_slots: List[int]
    cfg_slots: List[int] = field(default_factory=list)
    state_slots: List[int] = field(default_factory=list)
