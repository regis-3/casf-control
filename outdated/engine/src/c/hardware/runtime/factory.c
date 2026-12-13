#include "hardware/runtime/factory.h"
#include "hardware/drivers/icm20602/icm20602.h"

bool factory_create_driver(
    const device_spec_t* spec,
    uint8_t dev_id,
    device_t* dev_out,
    hw_driver_instance_t* drv_out,
    void* ctx_buffer,
    pal_instance_t* pal
) {
    if (!spec || !dev_out || !drv_out || !ctx_buffer || !pal) return false;

    device_init(dev_out, spec->id, spec->kind);
    pal_register_device_port(pal, dev_id, &spec->port);

    switch (spec->kind) {
        case DEVICE_KIND_ICM20602:
            drv_out->ctx = ctx_buffer;
            drv_out->ops = &g_icm20602_driver_ops;
            break;

        default:
            return false;
    }

    if (drv_out->ops && drv_out->ops->init) {
        return drv_out->ops->init(drv_out->ctx, dev_out, pal, dev_id);
    }

    return true;
}