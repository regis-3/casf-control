#include "supervisor/supervisor.h"
#include "hardware/runtime/factory.h"
#include <string.h>

bool supervisor_boot(engine_supervisor_t* sv, pal_instance_t* pal, const board_manifest_t* manifest) {
    if (!sv || !pal || !manifest) return false;
    memset(sv, 0, sizeof(engine_supervisor_t));

    sv->pal = pal;
    memcpy(&sv->manifest, manifest, sizeof(board_manifest_t));

    ingestion_init(&sv->ingestion);
    if (!ingestion_mount_manifest(&sv->ingestion, sv->pal, &sv->manifest)) {
        return false;
    }

    for (uint8_t i = 0; i < sv->manifest.device_count; i++) {
        factory_create_driver(
            &sv->manifest.devices[i],
            i,
            &sv->hw_devices[i],
            &sv->drivers[i],
            sv->driver_contexts[i],
            sv->pal
        );
    }

    sv->is_ready = true;
    return true;
}

void supervisor_process(engine_supervisor_t* sv, uint32_t now_ms, uint32_t now_us) {
    if (!sv || !sv->is_ready) return;

    for (uint8_t i = 0; i < sv->manifest.device_count; i++) {
        hw_driver_instance_t* drv = &sv->drivers[i];
        device_t* dev = &sv->hw_devices[i];

        if (drv->ops && drv->ops->poll) {
            drv->ops->poll(drv->ctx, dev, sv->pal, i, now_us);
        }
    }
}

void supervisor_dma_irq_handler(engine_supervisor_t* sv, uint8_t bus_id, uint64_t now_us) {
    if (!sv || !sv->is_ready) return;

    uint8_t dev_id = sv->current_dma_dev_id;
    hw_driver_instance_t* drv = &sv->drivers[dev_id];
    device_t* dev = &sv->hw_devices[dev_id];

    if (drv->ops && drv->ops->parse_dma) {
        drv->ops->parse_dma(drv->ctx, sv->dma_rx_buf1, dev, now_us);
    }
}