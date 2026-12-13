#include "hardware/targets/stm32/schemas.h"
#include "pal.h"

void stm32_apply_pin_binding(const stm32_pin_binding_t* binding) {
    if (!binding) return;
    // Налаштування фізичних регістрів GPIO/AF для STM32 через PAL шар
    pal_gpio_handle_t gpio = {
        .bus_id  = 0,
        .port_id = binding->port_base,
        .pin_id  = binding->pin
    };
    pal_gpio_write(&gpio, true);
}