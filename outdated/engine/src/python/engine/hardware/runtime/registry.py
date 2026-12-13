# engine/hardware/registry.py
from typing import Dict, List, Optional
from python.engine.hardware.schemas.core import DeviceType


class DeviceTypeRegistry:
    """Контейнер типів пристроїв (DeviceType) Гіпервізора.

    Не містить глобальних змінних чи статичного стану.
    Ініціалізується локально всередині DynamicSupervisor.
    """

    def __init__(self) -> None:
        self._device_types: Dict[str, DeviceType] = {}

    def register_type(self, device_type: DeviceType) -> None:
        """Реєструє об'єкт DeviceType у цьому екземплярі реєстру."""
        if device_type.device_type in self._device_types:
            raise KeyError(
                f"[REGISTRY ERROR] DeviceType '{device_type.device_type}' "
                f"is already registered!"
            )
        self._device_types[device_type.device_type] = device_type

    def get_type(self, device_type_name: str) -> Optional[DeviceType]:
        """Повертає специфікацію типу пристрою за назвою."""
        return self._device_types.get(device_type_name)

    def is_known(self, device_type_name: str) -> bool:
        """Перевіряє, чи зареєстрований даний DeviceType."""
        return device_type_name in self._device_types

    def list_all_types(self) -> List[str]:
        """Повертає список назв усіх зареєстрованих типів пристроїв."""
        return list(self._device_types.keys())
