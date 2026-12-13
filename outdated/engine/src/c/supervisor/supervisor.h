#ifndef C_ENGINE_SUPERVISOR_H
#define C_ENGINE_SUPERVISOR_H

#include "hardware/schemas/core.h"
#include "hardware/runtime/device.h"
#include "hardware/runtime/driver.h"
#include "hardware/port/pal.h"
#include "supervisor/ingestion.h"

#define DMA_BUF_LENGTH 64

typedef struct {
    bool                        is_ready;
    board_manifest_t            manifest;

    device_t                    hw_devices[MAX_DEVICES_PER_BOARD];
    hw_driver_instance_t        drivers[MAX_DEVICES_PER_BOARD];
    uint8_t                     driver_contexts[MAX_DEVICES_PER_BOARD][64];

    dynamic_ingestion_manager_t ingestion;
    pal_instance_t*             pal;

    uint8_t dma_tx_cmd[DMA_BUF_LENGTH]  __attribute__((aligned(32)));
    uint8_t dma_rx_buf1[DMA_BUF_LENGTH] __attribute__((aligned(32)));

    volatile uint8_t            current_dma_dev_id;
} engine_supervisor_t;

bool supervisor_boot(engine_supervisor_t* sv, pal_instance_t* pal, const board_manifest_t* manifest);
void supervisor_process(engine_supervisor_t* sv, uint32_t now_ms, uint32_t now_us);
void supervisor_dma_irq_handler(engine_supervisor_t* sv, uint8_t bus_id, uint64_t now_us);

#endif /* C_ENGINE_SUPERVISOR_H */