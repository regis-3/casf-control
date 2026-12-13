from enum import Enum
from typing import Any, Dict
from pydantic import BaseModel, Field


class StorageMode(str, Enum):
    RO = "RO"
    WO = "WO"
    RW = "RW"


class BaseEntity(BaseModel):
    id: str
    params: Dict[str, Any] = Field(default_factory=dict)