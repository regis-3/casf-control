#ifndef FW_STM32_SCHEMA_H
#define FW_STM32_SCHEMA_H

#include <stdint.h>
#include <stdbool.h>

// Дзеркало Stm32PllConfig з Python
typedef struct {
    uint32_t m;
    uint32_t n;
    uint32_t p;
    uint32_t q;
    uint32_t r;
} stm32_pll_config_t;

// Дзеркало Stm32RccConfig з Python
typedef struct {
    uint32_t           hse_frequency_hz;
    stm32_pll_config_t pll1;
    uint32_t           sysclk_hz;
} stm32_rcc_config_t;

// Дзеркало Stm32MemoryRegion з Python
typedef struct {
    uint32_t start_address;
    uint32_t size_bytes;
} stm32_memory_region_t;

// Дзеркало Stm32FirmwareConfig (шар 1.5)
typedef struct {
    stm32_rcc_config_t     rcc;
    bool                   use_icache;
    bool                   use_dcache;
    uint32_t               vtor_offset;
    uint32_t               dma_alignment;
    stm32_memory_region_t  regions[4];
    uint8_t                region_count;
} stm32_firmware_config_t;

#endif /* FW_STM32_SCHEMA_H */