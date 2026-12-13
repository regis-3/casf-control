#ifndef HARDWARE_RUNTIME_DEVICE_H
#define HARDWARE_RUNTIME_DEVICE_H

#include <stdint.h>
#include <stdbool.h>

typedef enum {
    DEVICE_STATUS_OFFLINE = 0,
    DEVICE_STATUS_OK,
    DEVICE_STATUS_WARNING,
    DEVICE_STATUS_FAULT
} device_status_t;

typedef struct {
    char            id[16];
    uint8_t         kind;
    device_status_t status;
    bool            is_initialized;
    uint32_t        bus_errors;
    uint64_t        last_update_us;

    float accel[3];
    float gyro[3];
    float temp_c;
} device_t;

void device_init(device_t* dev, const char* id, uint8_t kind);
void device_update_data(device_t* dev, const float accel[3], const float gyro[3], float temp, uint64_t now_us);
void device_record_error(device_t* dev);

#endif /* HARDWARE_RUNTIME_DEVICE_H */