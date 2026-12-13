// generated_board_manifest.h (Автоматично сформовано з hardware.yaml & system.yaml)
#ifndef GENERATED_BOARD_MANIFEST_H
#define GENERATED_BOARD_MANIFEST_H

#include "hardware/schemas/core.h"
#include "main.h"

static const board_manifest_t g_board_manifest = {
    .magic = MANIFEST_MAGIC_HEADER,
    .board_id = "UNICORN_CONTROLLER_V2",
    .sysclk_hz = 512000000,
    .device_count = 4,
    .devices = {
        [0] = {
            .id = "IMU_1",
            .kind = DEVICE_KIND_ICM20602,
            .port = { .bus_id = 1, .port_id = (uintptr_t)GPIOE, .pin_id = 8 }
        },
        [1] = {
            .id = "IMU_2",
            .kind = DEVICE_KIND_ICM20602,
            .port = { .bus_id = 1, .port_id = (uintptr_t)GPIOE, .pin_id = 9 }
        },
        [2] = {
            .id = "IMU_3",
            .kind = DEVICE_KIND_ICM20602,
            .port = { .bus_id = 1, .port_id = (uintptr_t)GPIOE, .pin_id = 10 }
        },
        [3] = {
            .id = "IMU_4",
            .kind = DEVICE_KIND_ICM20602,
            .port = { .bus_id = 1, .port_id = (uintptr_t)GPIOE, .pin_id = 11 }
        }
    }
};

#endif /* GENERATED_BOARD_MANIFEST_H */