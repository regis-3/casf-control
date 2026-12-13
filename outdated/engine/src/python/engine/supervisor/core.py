# engine/supervisor/core.py
from pathlib import Path
from typing import Dict, Optional, Union

from python.engine.hardware.runtime.loader import HardwareLoader
from python.engine.hardware.runtime.registry import DeviceTypeRegistry
from python.engine.hardware.runtime.driver import driver_registry
from python.engine.hardware.runtime.factory import HardwareFactory
from python.engine.hardware.schemas.core import DeviceSpec
from python.engine.hardware.runtime.driver import BaseDriver
from python.engine.hardware.runtime.device import Device


class DynamicSupervisor:
    """Чистий оркестратор рантайму Hypervisor без FSM менеджера станів."""

    def __init__(self) -> None:
        self.device_registry = DeviceTypeRegistry()

        # 1. Специфікації (YAML)
        self.specs_tree: Optional[DeviceSpec] = None

        # 2. Рантайм-об'єкти
        self.drivers: Dict[str, BaseDriver] = {}
        self.devices: Dict[str, Device] = {}

        self._loader = HardwareLoader()
        self._factory = HardwareFactory(self.device_registry)

        # Простий прапорець готовності системи
        self.is_ready: bool = False

    def boot(
            self,
            devices_lib_dir: Union[str, Path] = "configs/library/devices",
            board_hardware_file: Union[str, Path] = "configs/system/unicorn_controller_v2/hardware.yaml",
            drivers_package: str = "engine.hardware.drivers",
    ) -> bool:
        """Проста послідовна ініціалізація заліза."""
        try:
            print("[SUPERVISOR] Starting hardware bootstrap...")

            # 1. Скануємо та імпортуємо декоратори @register_driver
            self._loader.load_drivers_directory(drivers_package)

            # 2. Завантажуємо YAML типи та маніфест плати
            self._loader.load_device_types_directory(devices_lib_dir, self.device_registry)
            raw_board_data = self._loader.load_board_manifest_raw(board_hardware_file)
            self.specs_tree = self._factory.build_board_tree(raw_board_data)

            # 3. Інстанціюємо об'єкти драйверів і моделей Device
            self._init_drivers_recursive(self.specs_tree)

            # 4. Фізична ініціалізація кожного чипа
            for driver in self.drivers.values():
                driver.initialize()

            self.is_ready = True
            print("[SUPERVISOR] Hardware initialised successfully! System is READY.")
            return True

        except Exception as e:
            self.is_ready = False
            print(f"[SUPERVISOR CRITICAL] Boot failed: {e}")
            return False

    def _init_drivers_recursive(self, spec: DeviceSpec) -> None:
        """Створюємо драйвери тільки для тих вузлів, які мають відповідний Driver клас."""
        if driver_registry.get_driver_class(spec.device_type) is not None:
            driver_instance = self._factory.create_driver(spec)
            self.drivers[spec.id] = driver_instance
            self.devices[spec.id] = driver_instance.device

        for child in spec.subdevices:
            self._init_drivers_recursive(child)