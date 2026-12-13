#ifndef PAL_STM32H7_H
#define PAL_STM32H7_H

#include "hardware/schemas/core.h"
#include "stm32h7xx_hal.h"

typedef struct {
    SPI_HandleTypeDef* spi_buses[4]; // Доступні шини (SPI1, SPI3, SPI4)
} pal_bsp_context_t;

// Таблиця апаратури PAL: мапує dev_id -> Фізичний пін та Шину
typedef struct {
    pal_bsp_context_t bsp;
    pal_port_t        device_ports[MAX_DEVICES_PER_BOARD]; // Порт для кожного dev_id
    uint8_t           registered_count;
} pal_instance_t;

void pal_init(pal_instance_t* pal, SPI_HandleTypeDef* hspi1, SPI_HandleTypeDef* hspi3, SPI_HandleTypeDef* hspi4);
void pal_register_device_port(pal_instance_t* pal, uint8_t dev_id, const pal_port_t* port);

// Запуск передачі по dev_id (PAL сам знає, який пін і шина для цього dev_id!)
bool pal_spi_transfer_dma_by_dev_id(pal_instance_t* pal, uint8_t dev_id, const uint8_t* tx, uint8_t* rx, uint16_t len);

#endif /* PAL_STM32H7_H */