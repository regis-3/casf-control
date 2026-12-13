from enum import Enum
from typing import Any, Dict, List
from pydantic import BaseModel, ConfigDict, Field, field_validator


class FirmwareType(str, Enum):
    BOOTLOADER = "BOOTLOADER"
    APPLICATION = "APPLICATION"
    FACTORY_TEST = "FACTORY_TEST"


class BuildProfile(str, Enum):
    DEBUG = "DEBUG"
    RELEASE = "RELEASE"
    RELWITHDEBINFO = "RELWITHDEBINFO"


class MemorySlot(BaseModel):
    """Опис фізичного слота прошивки у Flash-пам'яті (Dual-Bank OTA)."""
    slot_id: str  # "SLOT_A", "SLOT_B", "BOOT_SLOT"
    start_address: str  # "0x08020000"
    size_bytes: int
    is_active: bool = False
    target_hw_node: str = "BOARD.PERIPHERALS.INTERNAL_FLASH"

    @field_validator("start_address")
    @classmethod
    def validate_hex_address(cls, v: str) -> str:
        if not v.startswith(("0x", "0X")):
            raise ValueError(f"MemorySlot start_address must start with '0x', got: '{v}'")
        try:
            int(v, 16)
        except ValueError:
            raise ValueError(f"Invalid hex address: '{v}'")
        return v


class FirmwareMetadata(BaseModel):
    """Платформно-незалежні метадані прошивки."""
    model_config = ConfigDict(populate_by_name=True)

    fw_id: str = "APP_MAIN"
    fw_type: FirmwareType = FirmwareType.APPLICATION
    version: str = Field(default="1.0.0", description="Semantic Versioning (e.g. 1.2.4)")
    git_hash: str = Field(default="0000000", description="Git Short Commit Hash")
    build_profile: BuildProfile = BuildProfile.RELEASE

    active_slot: str = "SLOT_A"
    slots: List[MemorySlot] = Field(default_factory=list)
    build_metadata: Dict[str, Any] = Field(default_factory=dict)