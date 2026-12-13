#ifndef IMU_FUSION_H
#define IMU_FUSION_H

#include <stdint.h>
#include <stdbool.h>

typedef struct { float x, y, z; } Vector3_t;
typedef struct { float w, x, y, z; } Quaternion_t;

typedef struct {
    float aX, aY, aZ;
    float wX, wY, wZ;
} ImuSensorRaw_t;

typedef struct {
    ImuSensorRaw_t sensors[4];
    Vector3_t      filtered_acc;
    Vector3_t      filtered_gyro;
    Quaternion_t   orientation;
    uint32_t       last_us;
} ImuFusionContext_t;

void imu_fusion_init(ImuFusionContext_t* ctx);
void imu_fusion_update(ImuFusionContext_t* ctx, uint32_t current_us);

#endif /* IMU_FUSION_H */