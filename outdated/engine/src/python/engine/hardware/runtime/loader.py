# engine/hardware/loader.py
import importlib
import json
import pkgutil
from pathlib import Path
from typing import Any, Dict, Union
import yaml

from python.engine.hardware.schemas.core import DeviceType
from python.engine.hardware.runtime.registry import DeviceTypeRegistry


class HardwareLoader:
    """Універсальний завантажувач та парсер конфігурацій заліза L1."""

    def load_device_type(self, file_path: Union[str, Path]) -> DeviceType:
        """Парсить один файл типу пристрою та повертає екземпляр DeviceType."""
        path = Path(file_path)
        data = self._parse_file(path)
        return DeviceType.model_validate(data)

    def load_device_types_directory(
        self, devices_dir: Union[str, Path], registry: DeviceTypeRegistry
    ) -> int:
        """Сканує директорію, парсить усі YAML/JSON файли пристроїв та реєструє їх."""
        dir_path = Path(devices_dir)
        if not dir_path.exists():
            return 0

        loaded_count = 0
        for file_path in dir_path.glob("*"):
            if file_path.suffix in [".yaml", ".yml", ".json"]:
                dev_type_obj = self.load_device_type(file_path)
                registry.register_type(dev_type_obj)
                loaded_count += 1

        return loaded_count

    def load_board_manifest_raw(self, file_path: Union[str, Path]) -> Dict[str, Any]:
        """Зчитує сирий файл маніфесту плати у словник."""
        path = Path(file_path)
        return self._parse_file(path)

    def load_drivers_directory(self, drivers_package_path: str = "engine.hardware.drivers") -> None:
        """Автоматично імпортує всі модулі з папки драйверів для спрацьовування @register_driver."""
        try:
            package = importlib.import_module(drivers_package_path)
            for _, module_name, _ in pkgutil.walk_packages(package.__path__, package.__name__ + "."):
                importlib.import_module(module_name)
        except ModuleNotFoundError:
            print(f"[LOADER WARNING] Drivers package '{drivers_package_path}' not found, skipping auto-import.")

    def _parse_file(self, path: Path) -> Dict[str, Any]:
        if not path.exists():
            raise FileNotFoundError(f"[LOADER ERROR] File not found: {path}")

        with open(path, "r", encoding="utf-8") as f:
            if path.suffix in [".yaml", ".yml"]:
                return yaml.safe_load(f)
            elif path.suffix == ".json":
                return json.load(f)
            else:
                raise ValueError(f"[LOADER ERROR] Unsupported file format: {path.suffix}")