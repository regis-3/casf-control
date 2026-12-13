#include "hardware/runtime/device.h"
#include <string.h>

void device_init(device_t* dev, const char* id, uint8_t kind) {
    if (!dev) return;
    memset(dev, 0, sizeof(device_t));
    if (id) {
        strncpy(dev->id, id, sizeof(dev->id) - 1);
    }
    dev->kind = kind;
    dev->status = DEVICE_STATUS_OFFLINE;
}

void device_update_data(device_t* dev, const float accel[3], const float gyro[3], float temp, uint64_t now_us) {
    if (!dev) return;
    memcpy(dev->accel, accel, sizeof(dev->accel));
    memcpy(dev->gyro, gyro, sizeof(dev->gyro));
    dev->temp_c = temp;
    dev->last_update_us = now_us;
    dev->status = DEVICE_STATUS_OK;
}

void device_record_error(device_t* dev) {
    if (!dev) return;
    dev->bus_errors++;
    dev->status = (dev->bus_errors < 5) ? DEVICE_STATUS_WARNING : DEVICE_STATUS_FAULT;
}