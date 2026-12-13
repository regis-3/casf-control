# engine/hardware/schemas/core.py
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class PortRole(str, Enum):
    BUS_SCK = "BUS_SCK"
    BUS_MISO = "BUS_MISO"
    BUS_MOSI = "BUS_MOSI"
    BUS_SDA = "BUS_SDA"
    BUS_SCL = "BUS_SCL"
    CHIP_SELECT = "CHIP_SELECT"
    INTERRUPT = "INTERRUPT"
    RESET = "RESET"
    GENERIC_IO = "GENERIC_IO"


class PortDirection(str, Enum):
    IN = "IN"
    OUT = "OUT"
    INOUT = "INOUT"


class LogicalPortSpec(BaseModel):
    """Абстрактний опис логічного порта пристрою без прив'язки до контролера."""
    dir: PortDirection
    role: PortRole = PortRole.GENERIC_IO


class DeviceType(BaseModel):
    """Універсальний шаблон специфікації пристрою (з файлів у library/devices/*.yaml)."""
    device_type: str
    kind: str = "DEVICE"
    driver_name: Optional[str] = None

    register_map: Dict[str, int] = Field(default_factory=dict)
    default_params: Dict[str, Any] = Field(default_factory=dict)
    ports: Dict[str, LogicalPortSpec] = Field(default_factory=dict)


class DeviceSpec(BaseModel):
    """Фізичний логічний екземпляр пристрою на платі (з маніфесту hardware_board.yaml)."""
    id: str
    device_type: str
    kind: str = "DEVICE"
    driver_name: Optional[str] = None

    ports: Dict[str, LogicalPortSpec] = Field(default_factory=dict)
    params: Dict[str, Any] = Field(default_factory=dict)

    # Рекурсивна вкладеність для будь-якої глибини Lego-дерева
    subdevices: List["DeviceSpec"] = Field(default_factory=list)


DeviceSpec.model_rebuild()