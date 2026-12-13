#ifndef HARDWARE_RUNTIME_REGISTRY_H
#define HARDWARE_RUNTIME_REGISTRY_H

#include "hardware/schemas/core.h"

typedef struct {
    uint8_t registered_kinds[MAX_DEVICES_PER_BOARD];
    uint8_t count;
} device_type_registry_t;

void registry_init(device_type_registry_t* reg);
bool registry_register_type(device_type_registry_t* reg, device_kind_t kind);
bool registry_is_known(const device_type_registry_t* reg, device_kind_t kind);

#endif /* HARDWARE_RUNTIME_REGISTRY_H */