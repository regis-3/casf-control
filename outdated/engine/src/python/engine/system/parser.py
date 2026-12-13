# engine/system/parser.py
from typing import Dict, List
from python.engine.hardware.schemas.core import DeviceSpec
from python.engine.system.schema import SystemL2Manifest


class SystemL2CrossValidator:
    """Крос-валідатор зв'язків між L2 (System), L1.5 (Firmware) та L1 (Hardware)."""

    def __init__(self, manifest: SystemL2Manifest, hw_nodes: List[DeviceSpec]):
        self.manifest = manifest
        self.hw_nodes_map: Dict[str, DeviceSpec] = {node.id: node for node in hw_nodes}

    def validate(self) -> bool:
        self._validate_storage_nodes()
        self._validate_memory_regions()
        return True

    def _validate_storage_nodes(self) -> None:
        """Перевірка наявності HW-ноди для кожного монтованого StorageVolume."""
        for volume in self.manifest.storage:
            if volume.target_hw_node not in self.hw_nodes_map:
                raise ValueError(
                    f"[L2 Error] StorageVolume '{volume.id}' references non-existent "
                    f"HardwareNode '{volume.target_hw_node}'"
                )

    def _validate_memory_regions(self) -> None:
        """Перевірка, чи черги опираються на дійсні регіони пам'яті з L1.5 (Firmware)."""
        valid_regions = {r.name for r in self.manifest.firmware_config.memory_regions}
        if not valid_regions:
            return  # Якщо список регіонів дефолтний, пропускаємо строгу перевірку

        for queue in self.manifest.system_queues:
            if queue.target_memory_region not in valid_regions:
                raise ValueError(
                    f"[L2 Error] SystemQueue '{queue.id}' assigned to unknown "
                    f"MemoryRegion '{queue.target_memory_region}'. Available: {valid_regions}"
                )