#ifndef PAL_H
#define PAL_H

#include "hardware/schemas/core.h"
#include "stm32h7xx_hal.h"

typedef struct {
    SPI_HandleTypeDef* spi_buses[4];
} pal_bsp_context_t;

typedef struct {
    pal_bsp_context_t bsp;
    pal_port_t        device_ports[MAX_DEVICES_PER_BOARD];
    uint8_t           registered_count;
} pal_instance_t;

void pal_init(pal_instance_t* pal, SPI_HandleTypeDef* hspi1, SPI_HandleTypeDef* hspi3, SPI_HandleTypeDef* hspi4);
void pal_register_device_port(pal_instance_t* pal, uint8_t dev_id, const pal_port_t* port);

// Запити до заліза за абстрактним dev_id (PAL сам керує пінами CS та шинами)
bool pal_spi_transfer_sync_by_dev_id(pal_instance_t* pal, uint8_t dev_id, const uint8_t* tx, uint8_t* rx, uint16_t len);
bool pal_spi_transfer_dma_by_dev_id(pal_instance_t* pal, uint8_t dev_id, const uint8_t* tx, uint8_t* rx, uint16_t len);
void pal_delay_ms(uint32_t ms);

#endif /* PAL_H */