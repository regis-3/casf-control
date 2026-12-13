# engine/hardware/sim/device.py
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List
import time


class DeviceStatus(str, Enum):
    OK = "OK"
    WARNING = "WARNING"
    FAULT = "FAULT"
    OFFLINE = "OFFLINE"


@dataclass
class Device:
    """Жива модель пристрою в рантаймі (Runtime Model)."""
    id: str
    device_type: str

    # Поточний стан та діагностика
    status: DeviceStatus = DeviceStatus.OFFLINE
    is_initialized: bool = False
    bus_errors: int = 0
    last_update_us: int = 0

    # Поточні дані / телеметрія пристрою
    data: Dict[str, Any] = field(default_factory=dict)

    def update_data(self, new_data: Dict[str, Any]) -> None:
        """Оновлення даних з драйвера."""
        self.data.update(new_data)
        self.last_update_us = int(time.time() * 1_000_000)
        self.status = DeviceStatus.OK

    def record_error(self) -> None:
        """Фіксація помилки обміну по шині."""
        self.bus_errors += 1
        self.status = DeviceStatus.WARNING if self.bus_errors < 5 else DeviceStatus.FAULT