from enum import Enum
from typing import List
from pydantic import BaseModel, ConfigDict, Field, field_validator
from python.engine.firmware.schema import FirmwareMetadata


class PwrSupplyMode(str, Enum):
    LDO = "PWR_LDO_SUPPLY"
    DIRECT_SMPS = "PWR_DIRECT_SMPS_SUPPLY"
    EXTERNAL_SOURCE = "PWR_EXTERNAL_SOURCE_SUPPLY"


class Stm32PllConfig(BaseModel):
    """Конфігурація головного PLL (PLL1)"""
    m: int = 2
    n: int = 64
    p: int = 1
    q: int = 2
    r: int = 2
    rge: str = "RCC_PLL1VCIRANGE_3"
    vco_sel: str = "RCC_PLL1VCOWIDE"
    fracn: int = 0


class Stm32RccConfig(BaseModel):
    """Конфігурація тактування RCC та живлення (Layer 1.5)."""
    supply_mode: PwrSupplyMode = PwrSupplyMode.LDO
    voltage_scaling: str = "PWR_REGULATOR_VOLTAGE_SCALE0"

    oscillator_type: str = "RCC_OSCILLATORTYPE_HSE"
    hse_state: str = "RCC_HSE_ON"
    hse_frequency_hz: int = 25_000_000  # Фізична частота зовнішнього кварцу з L1

    pll1: Stm32PllConfig = Field(default_factory=Stm32PllConfig)

    sysclk_divider: str = "RCC_SYSCLK_DIV1"
    ahb_divider: str = "RCC_HCLK_DIV2"
    apb1_divider: str = "RCC_APB1_DIV2"
    apb2_divider: str = "RCC_APB2_DIV2"
    apb3_divider: str = "RCC_APB3_DIV2"
    apb4_divider: str = "RCC_APB4_DIV2"

    flash_latency: str = "FLASH_LATENCY_3"
    enable_mco2: bool = True

    def calculate_sysclk_hz(self) -> int:
        """Автоматичний розрахунок частоти ядра (SYSCLK) на основі PLL."""
        if self.oscillator_type == "RCC_OSCILLATORTYPE_HSE" and self.pll1.m > 0:
            vco_in = self.hse_frequency_hz // self.pll1.m
            vco_out = vco_in * self.pll1.n
            return vco_out // self.pll1.p
        return self.hse_frequency_hz


class Stm32MemoryRegion(BaseModel):
    name: str  # "FLASH", "SRAM1", "SRAM2", "CCM", "DTCM", "ITCM"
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
            raise ValueError(f"Invalid hex string for start_address: '{v}'")
        return v


class Stm32FirmwareConfig(BaseModel):
    """Низькорівнева конфігурація прошивки для STM32 (шар 1.5)."""
    model_config = ConfigDict(populate_by_name=True)

    # Метадані версії та білду
    metadata: FirmwareMetadata = Field(default_factory=FirmwareMetadata)

    # RCC & Power Configuration (System Clocking)
    rcc: Stm32RccConfig = Field(default_factory=Stm32RccConfig)

    # CMSIS & ARM Core Settings
    use_icache: bool = True
    use_dcache: bool = True
    vtor_offset: str = "0x00000000"  # Зміщення вектора переривань

    # MCU Architecture Details
    mcu_family: str = "STM32H7"
    nvic_priority_grouping: int = 4
    dma_buffer_alignment: int = 4
    use_ccm_ram: bool = False

    # Regions & Drivers
    memory_regions: List[Stm32MemoryRegion] = Field(default_factory=list)
    hal_drivers_enabled: List[str] = Field(default_factory=list)

    @field_validator("vtor_offset")
    @classmethod
    def validate_vtor(cls, v: str) -> str:
        if not v.startswith(("0x", "0X")):
            raise ValueError(f"VTOR offset must be hex string, got '{v}'")
        try:
            int(v, 16)
        except ValueError:
            raise ValueError(f"Invalid hex string for VTOR: '{v}'")
        return v