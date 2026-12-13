#include "hardware/runtime/registry.h"
#include <string.h>

void registry_init(device_type_registry_t* reg) {
    if (!reg) return;
    memset(reg, 0, sizeof(device_type_registry_t));
}

bool registry_register_type(device_type_registry_t* reg, device_kind_t kind) {
    if (!reg || reg->count >= MAX_DEVICES_PER_BOARD) return false;
    reg->registered_kinds[reg->count++] = (uint8_t)kind;
    return true;
}

bool registry_is_known(const device_type_registry_t* reg, device_kind_t kind) {
    if (!reg) return false;
    for (int i = 0; i < reg->count; i++) {
        if (reg->registered_kinds[i] == (uint8_t)kind) return true;
    }
    return false;
}