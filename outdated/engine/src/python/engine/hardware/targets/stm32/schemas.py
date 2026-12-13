from enum import Enum
from typing import Dict, Optional
from pydantic import BaseModel, Field


class Stm32GpioMode(str, Enum):
    INPUT = "INPUT"
    OUTPUT_PP = "OUTPUT_PP"
    OUTPUT_OD = "OUTPUT_OD"
    ALT_FUNC_PP = "ALT_FUNC_PP"
    ALT_FUNC_OD = "ALT_FUNC_OD"
    ANALOG = "ANALOG"
    EXTI = "EXTI"


class Stm32GpioPull(str, Enum):
    NOPULL = "NOPULL"
    PULLUP = "PULLUP"
    PULLDOWN = "PULLDOWN"


class Stm32PinBinding(BaseModel):
    """Фізичне мапування абстрактного порта на GPIO ніжку STM32H723."""
    port: str                           # "GPIOA", "GPIOB", "GPIOE"
    pin: int                            # 0..15
    mode: Stm32GpioMode = Stm32GpioMode.ALT_FUNC_PP
    pull: Stm32GpioPull = Stm32GpioPull.NOPULL
    alternate_function: Optional[int] = None  # AF0..AF15 (наприклад, 5 для SPI1)
    trigger: Optional[str] = None       # "RISING_EDGE", "FALLING_EDGE" для EXTI


class Stm32TargetBinding(BaseModel):
    """Конфігурація прив'язки пристрою до конкретної периферії STM32."""
    bus_ref: Optional[str] = None       # "SPI1", "I2C2", "FDCAN1"
    dma_stream: Optional[str] = None     # "DMA1_Stream0"
    pins: Dict[str, Stm32PinBinding] = Field(default_factory=dict)


class Stm32BoundDevice(BaseModel):
    """Підсумковий вузол рантайму: Логічний Device + Фізичний STM32 Target Binding."""
    device_id: str                      # Наприклад, "IMU_1"
    device_type: str                    # Наприклад, "ICM20602"
    binding: Stm32TargetBinding