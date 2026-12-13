from typing import List
from pydantic import BaseModel, ConfigDict, Field

from python.engine.common.base import BaseEntity, StorageMode
from python.engine.firmware.targets.stm32.schema import Stm32FirmwareConfig


class SystemCommonConfig(BaseEntity):
    id: str = "SYS_COMMON"
    sys_clock_hz: int = Field(default=168000000, description="Системна частота MCU (Гц)")
    tick_rate_hz: int = Field(default=1000, description="Частота системного тику OS (Гц)")


class FileEntry(BaseEntity):
    path: str
    mode: StorageMode = StorageMode.RW
    max_size_bytes: int = 1024


class StorageVolume(BaseEntity):
    fs_type: str = "LITTLEFS"  # "FATFS", "LITTLEFS", "RAW"
    mount_point: str = "/flash"
    target_hw_node: str = "BOARD.PERIPHERALS.INTERNAL_FLASH"
    files: List[FileEntry] = Field(default_factory=list)


class SystemQueue(BaseEntity):
    """Деталізована статична черга Zero-Malloc."""
    queue_depth: int = 8
    item_size_bytes: int = 64
    target_memory_region: str = "SRAM1"  # "SRAM1", "CCM", "DTCM"


class MemoryPool(BaseEntity):
    """Пул пам'яті фіксованого розміру для Zero-Malloc розміщення."""
    block_size_bytes: int = 128
    block_count: int = 16
    target_memory_region: str = "SRAM1"


# --- ROOT L2 SYSTEM MANIFEST ---
class SystemL2Manifest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    system_id: str = "STM32_SYSTEM_MAIN"

    # Системні параметри
    common: SystemCommonConfig = Field(default_factory=SystemCommonConfig)

    # Вкладена низькорівнева конфігурація прошивки (L1.5)
    firmware_config: Stm32FirmwareConfig = Field(default_factory=Stm32FirmwareConfig)

    # Системні ресурси (L2)
    storage: List[StorageVolume] = Field(default_factory=list)
    system_queues: List[SystemQueue] = Field(default_factory=list)
    memory_pools: List[MemoryPool] = Field(default_factory=list)