# engine/hardware/sim/driver.py
from abc import ABC, abstractmethod
from typing import Dict, Type, Optional

from python.engine.hardware.schemas.core import DeviceSpec as DeviceSpec
from python.engine.hardware.runtime.device import Device



class BaseDriver(ABC):
    """Базовий клас драйвера пристрою з суфіксом Driver."""

    def __init__(self, spec: DeviceSpec) -> None:
        # 1. Специфікація (Конфіг з YAML)
        self.spec: DeviceSpec = spec
        self.device_id: str = spec.id
        self.device_type: str = spec.device_type

        # 2. Рантайм-модель пристрою (Device)
        self.device: Device = Device(
            id=spec.id,
            device_type=spec.device_type
        )

    @abstractmethod
    def initialize(self) -> bool:
        """Фізична ініціалізація периферії та чипа."""
        pass

    @abstractmethod
    def poll(self) -> None:
        """Зчитування даних по шині (викликається з L3 Task Graph)."""
        pass

    @abstractmethod
    def shutdown(self) -> None:
        """Зупинка обміну."""
        pass

class DriverRegistry:
    """Реєстр класів драйверів рантайму."""

    def __init__(self) -> None:
        self._drivers: Dict[str, Type[BaseDriver]] = {}

    def register(self, device_type: str, driver_cls: Type[BaseDriver]) -> None:
        """Зареєструвати клас драйвера під певний device_type."""
        if device_type in self._drivers:
            raise KeyError(f"[DRIVER REGISTRY ERROR] Driver for '{device_type}' is already registered!")
        self._drivers[device_type] = driver_cls

    def get_driver_class(self, device_type: str) -> Optional[Type[BaseDriver]]:
        """Отримати клас драйвера за назвою типу пристрою."""
        return self._drivers.get(device_type)

    def is_registered(self, device_type: str) -> bool:
        return device_type in self._drivers


# Глобальний екземпляр або декоратор реєстратор
driver_registry = DriverRegistry()


def register_driver(device_type: str):
    """Декоратор для автоматичної реєстрації класу драйвера."""
    def decorator(cls: Type[BaseDriver]):
        driver_registry.register(device_type, cls)
        return cls
    return decorator