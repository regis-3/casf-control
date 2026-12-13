#ifndef HARDWARE_TARGETS_STM32_SCHEMAS_H
#define HARDWARE_TARGETS_STM32_SCHEMAS_H

#include <stdint.h>
#include <stdbool.h>
#include "hardware/schemas/core.h"

typedef enum {
    STM32_GPIO_MODE_INPUT = 0,
    STM32_GPIO_MODE_OUTPUT_PP,
    STM32_GPIO_MODE_OUTPUT_OD,
    STM32_GPIO_MODE_ALT_FUNC_PP,
    STM32_GPIO_MODE_ALT_FUNC_OD,
    STM32_GPIO_MODE_ANALOG,
    STM32_GPIO_MODE_EXTI
} stm32_gpio_mode_t;

typedef enum {
    STM32_GPIO_PULL_NOPULL = 0,
    STM32_GPIO_PULL_UP,
    STM32_GPIO_PULL_DOWN
} stm32_gpio_pull_t;

typedef struct {
    uint32_t          port_base; // GPIOA, GPIOB, GPIOE...
    uint16_t          pin;       // 0..15
    stm32_gpio_mode_t mode;
    stm32_gpio_pull_t pull;
    uint8_t           alternate_function;
} stm32_pin_binding_t;

typedef struct {
    uint8_t              bus_ref;    // SPI1, I2C2...
    stm32_pin_binding_t  cs_pin;
} stm32_target_binding_t;

void stm32_apply_pin_binding(const stm32_pin_binding_t* binding);

#endif /* HARDWARE_TARGETS_STM32_SCHEMAS_H */
