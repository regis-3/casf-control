from typing import List
from pydantic import BaseModel, ConfigDict, Field, field_validator


class Stm32MemoryRegion(BaseModel):
    name: str  # "FLASH", "DTCM", "ITCM", "AXI_SRAM", "SRAM1"
    start_address: str  # "0x08000000"
    size_bytes: int

    @field_validator("start_address")
    @classmethod
    def validate_hex_address(cls, v: str) -> str:
        if not v.startswith(("0x", "0X")):
            raise ValueError(f"Memory region start_address must start with '0x', got: '{v}'")
        try:
            int(v, 16)
        except ValueError:
            raise ValueError(f"Invalid hex address: '{v}'")
        return v


class Stm32Firmware(BaseModel):
    """Специфікація L1.5 для STM32 H7/F4."""
    model_config = ConfigDict(populate_by_name=True)

    mcu_family: str = "STM32H7"
    vtor_offset: str = "0x00000000"  # Зсув VTOR
    nvic_priority_grouping: int = 4  # 4 bits for pre-emption priority
    dma_buffer_alignment: int = 32   # 32-byte alignment for STM32H7 Cache line

    memory_regions: List[Stm32MemoryRegion] = Field(
        default_factory=lambda: [
            Stm32MemoryRegion(name="FLASH", start_address="0x08000000", size_bytes=128 * 1024),
            Stm32MemoryRegion(name="DTCM", start_address="0x20000000", size_bytes=128 * 1024),
            Stm32MemoryRegion(name="AXI_SRAM", start_address="0x24000000", size_bytes=512 * 1024),
        ]
    )

    @field_validator("vtor_offset")
    @classmethod
    def validate_vtor(cls, v: str) -> str:
        if not v.startswith(("0x", "0X")):
            raise ValueError(f"VTOR offset must be hex string, got '{v}'")
        val = int(v, 16)
        if val % 128 != 0:
            raise ValueError(f"VTOR offset '{v}' must be 128-byte aligned for Cortex-M!")
        return v
