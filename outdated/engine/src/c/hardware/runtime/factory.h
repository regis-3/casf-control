#ifndef HARDWARE_RUNTIME_FACTORY_H
#define HARDWARE_RUNTIME_FACTORY_H

#include "hardware/schemas/core.h"
#include "hardware/runtime/device.h"
#include "hardware/runtime/driver.h"
#include "hardware/port/pal.h"

bool factory_create_driver(
    const device_spec_t* spec,
    uint8_t dev_id,
    device_t* dev_out,
    hw_driver_instance_t* drv_out,
    void* ctx_buffer,
    pal_instance_t* pal
);

#endif /* HARDWARE_RUNTIME_FACTORY_H */