#include "imu_fusion.h"
#include <math.h>
#include <string.h>

static float median4(float a, float b, float c, float d) {
    float arr[4] = {a, b, c, d};
    for (int i = 0; i < 3; i++) {
        for (int j = i + 1; j < 4; j++) {
            if (arr[i] > arr[j]) {
                float tmp = arr[i]; arr[i] = arr[j]; arr[j] = tmp;
            }
        }
    }
    return (arr[1] + arr[2]) * 0.5f;
}

void imu_fusion_init(ImuFusionContext_t* ctx) {
    if (!ctx) return;
    memset(ctx, 0, sizeof(ImuFusionContext_t));
    ctx->orientation.w = 1.0f;
}

void imu_fusion_update(ImuFusionContext_t* ctx, uint32_t current_us) {
    if (!ctx) return;

    float dt = (float)(current_us - ctx->last_us) * 1e-6f;
    if (dt <= 0.0f || dt > 0.1f) dt = 0.001f;
    ctx->last_us = current_us;

    // 1. Медіанне фільтрування 4x IMU
    ctx->filtered_acc.x = median4(ctx->sensors[0].aX, ctx->sensors[1].aX, ctx->sensors[2].aX, ctx->sensors[3].aX);
    ctx->filtered_acc.y = median4(ctx->sensors[0].aY, ctx->sensors[1].aY, ctx->sensors[2].aY, ctx->sensors[3].aY);
    ctx->filtered_acc.z = median4(ctx->sensors[0].aZ, ctx->sensors[1].aZ, ctx->sensors[2].aZ, ctx->sensors[3].aZ);

    ctx->filtered_gyro.x = median4(ctx->sensors[0].wX, ctx->sensors[1].wX, ctx->sensors[2].wX, ctx->sensors[3].wX);
    ctx->filtered_gyro.y = median4(ctx->sensors[0].wY, ctx->sensors[1].wY, ctx->sensors[2].wY, ctx->sensors[3].wY);
    ctx->filtered_gyro.z = median4(ctx->sensors[0].wZ, ctx->sensors[1].wZ, ctx->sensors[2].wZ, ctx->sensors[3].wZ);

    // 2. Кватерніон орієнтації
    float gx = ctx->filtered_gyro.x * 0.5f * dt;
    float gy = ctx->filtered_gyro.y * 0.5f * dt;
    float gz = ctx->filtered_gyro.z * 0.5f * dt;

    float qw = ctx->orientation.w, qx = ctx->orientation.x;
    float qy = ctx->orientation.y, qz = ctx->orientation.z;

    ctx->orientation.w += -qx * gx - qy * gy - qz * gz;
    ctx->orientation.x +=  qw * gx + qy * gz - qz * gy;
    ctx->orientation.y +=  qw * gy - qx * gz + qz * gx;
    ctx->orientation.z +=  qw * gz + qx * gy - qy * gx;

    float norm = sqrtf(ctx->orientation.w * ctx->orientation.w + ctx->orientation.x * ctx->orientation.x +
                       ctx->orientation.y * ctx->orientation.y + ctx->orientation.z * ctx->orientation.z);
    if (norm > 0.00001f) {
        ctx->orientation.w /= norm; ctx->orientation.x /= norm;
        ctx->orientation.y /= norm; ctx->orientation.z /= norm;
    }
}