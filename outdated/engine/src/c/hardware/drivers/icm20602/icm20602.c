#include "hardware/drivers/icm20602/icm20602.h"
#include <string.h>

static bool icm20602_write_reg(icm20602_driver_ctx_t* ctx, uint8_t reg, uint8_t data) {
    uint8_t tx[2] = { reg & 0x7F, data };
    uint8_t rx[2] = { 0 };
    return pal_spi_transfer_sync_by_dev_id(ctx->pal, ctx->dev_id, tx, rx, 2);
}

static uint8_t icm20602_read_reg(icm20602_driver_ctx_t* ctx, uint8_t reg) {
    uint8_t tx[2] = { reg | 0x80, 0x00 };
    uint8_t rx[2] = { 0 };
    pal_spi_transfer_sync_by_dev_id(ctx->pal, ctx->dev_id, tx, rx, 2);
    return rx[1];
}

static bool icm20602_init_impl(void* driver_ctx, device_t* dev, pal_instance_t* pal, uint8_t dev_id) {
    if (!driver_ctx || !dev || !pal) return false;

    icm20602_driver_ctx_t* ctx = (icm20602_driver_ctx_t*)driver_ctx;
    ctx->dev_id = dev_id;
    ctx->pal = pal;

    icm20602_write_reg(ctx, ICM20602_REG_PWR_MGMT_1, 0x80);
    pal_delay_ms(10);
    icm20602_write_reg(ctx, ICM20602_REG_PWR_MGMT_1, 0x01);
    icm20602_write_reg(ctx, ICM20602_REG_PWR_MGMT_2, 0x00);

    uint8_t whoami = icm20602_read_reg(ctx, ICM20602_REG_WHO_AM_I);
    if (whoami != ICM20602_WHO_AM_I_VAL) {
        device_record_error(dev);
        return false;
    }

    icm20602_write_reg(ctx, ICM20602_REG_CONFIG, 0x01);
    icm20602_write_reg(ctx, ICM20602_REG_GYRO_CONFIG, 0x18);
    icm20602_write_reg(ctx, ICM20602_REG_ACCEL_CONFIG, 0x18);
    icm20602_write_reg(ctx, ICM20602_REG_ACCEL_CONFIG2, 0x01);

    ctx->accel_lsb_to_mps2 = (16.0f / 32768.0f) * GRAVITY_EARTH;
    ctx->gyro_lsb_to_rads  = (2000.0f / 32768.0f) * DEG_TO_RAD;

    dev->is_initialized = true;
    dev->status = DEVICE_STATUS_OK;
    return true;
}

static void icm20602_parse_dma_impl(void* driver_ctx, const uint8_t* raw_buf, device_t* dev, uint64_t now_us) {
    if (!driver_ctx || !raw_buf || !dev) return;

    icm20602_driver_ctx_t* ctx = (icm20602_driver_ctx_t*)driver_ctx;
    const uint8_t* data = &raw_buf[1];

    int16_t raw_ax = (int16_t)((data[0]  << 8) | data[1]);
    int16_t raw_ay = (int16_t)((data[2]  << 8) | data[3]);
    int16_t raw_az = (int16_t)((data[4]  << 8) | data[5]);
    int16_t raw_t  = (int16_t)((data[6]  << 8) | data[7]);
    int16_t raw_gx = (int16_t)((data[8]  << 8) | data[9]);
    int16_t raw_gy = (int16_t)((data[10] << 8) | data[11]);
    int16_t raw_gz = (int16_t)((data[12] << 8) | data[13]);

    float accel[3] = {
        (float)raw_ax * ctx->accel_lsb_to_mps2,
        (float)raw_ay * ctx->accel_lsb_to_mps2,
        (float)raw_az * ctx->accel_lsb_to_mps2
    };

    float gyro[3] = {
        (float)raw_gx * ctx->gyro_lsb_to_rads,
        (float)raw_gy * ctx->gyro_lsb_to_rads,
        (float)raw_gz * ctx->gyro_lsb_to_rads
    };

    float temp_c = ((float)raw_t / 326.8f) + 25.0f;

    device_update_data(dev, accel, gyro, temp_c, now_us);
}

const driver_ops_t g_icm20602_driver_ops = {
    .init      = icm20602_init_impl,
    .poll      = NULL,
    .parse_dma = icm20602_parse_dma_impl,
    .shutdown  = NULL
};