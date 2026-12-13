#ifndef HARDWARE_DRIVERS_ICM20602_H
#define HARDWARE_DRIVERS_ICM20602_H

#include "hardware/runtime/driver.h"
#include "hardware/port/pal.h"

#define ICM20602_REG_PWR_MGMT_1     0x6B
#define ICM20602_REG_PWR_MGMT_2     0x6C
#define ICM20602_REG_CONFIG         0x1A
#define ICM20602_REG_GYRO_CONFIG    0x1B
#define ICM20602_REG_ACCEL_CONFIG   0x1C
#define ICM20602_REG_ACCEL_CONFIG2  0x1D
#define ICM20602_REG_ACCEL_XOUT_H   0x3B
#define ICM20602_REG_WHO_AM_I       0x75

#define ICM20602_WHO_AM_I_VAL       0x12
#define GRAVITY_EARTH               9.80665f
#define DEG_TO_RAD                  0.017453292519943295f

typedef struct {
    uint8_t         dev_id;
    pal_instance_t* pal;
    float           accel_lsb_to_mps2;
    float           gyro_lsb_to_rads;
} icm20602_driver_ctx_t;

extern const driver_ops_t g_icm20602_driver_ops;

#endif /* HARDWARE_DRIVERS_ICM20602_H */