#ifndef HARDWARE_RUNTIME_DRIVER_H
#define HARDWARE_RUNTIME_DRIVER_H

#include <stdint.h>
#include <stdbool.h>
#include "hardware/runtime/device.h"

// Forward-декларація PAL
typedef struct pal_instance_t pal_instance_t;

// VTable поліморфного драйвера
typedef struct {
    bool (*init)(void* ctx, device_t* dev, pal_instance_t* pal, uint8_t dev_id);
    void (*poll)(void* ctx, device_t* dev, pal_instance_t* pal, uint8_t dev_id, uint64_t now_us);
    void (*parse_dma)(void* ctx, const uint8_t* raw_buf, device_t* dev, uint64_t now_us);
    void (*shutdown)(void* ctx);
} driver_ops_t;

// Абстрактний інстанс драйвера
typedef struct {
    void*               ctx; // Окремий приватний контекст конкретного чипа
    const driver_ops_t* ops; // Вказівник на таблицю VTable
} hw_driver_instance_t;

#endif /* HARDWARE_RUNTIME_DRIVER_H */