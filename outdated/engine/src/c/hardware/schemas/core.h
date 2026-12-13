#ifndef HARDWARE_SCHEMAS_CORE_H
#define HARDWARE_SCHEMAS_CORE_H

#include <stdint.h>
#include <stdbool.h>

#define MANIFEST_MAGIC_HEADER  0x48595052U // Сигнатура "HYPR"
#define MAX_DEVICES_PER_BOARD  8

typedef enum {
    DEVICE_KIND_UNKNOWN = 0,
    DEVICE_KIND_ICM20602 = 1,
    DEVICE_KIND_BMI270   = 2
} device_kind_t;

// Абстрактна структура підключення порту заліза
typedef struct {
    uint8_t  bus_id;   // 1 = SPI1, 3 = SPI3, 4 = SPI4...
    uint32_t port_id;  // Адреса/ID GPIO Порту (GPIOA, GPIOB, GPIOE...)
    uint16_t pin_id;   // Номер піна Chip Select (0..15)
} pal_port_t;

// Метадані одного пристрою в маніфесті
typedef struct __attribute__((packed)) {
    char          id[16];
    device_kind_t kind;
    pal_port_t    port;
} device_spec_t;

// Декларативний маніфест плати
typedef struct __attribute__((packed)) {
    uint32_t      magic;
    char          board_id[32];
    uint32_t      sysclk_hz;
    uint8_t       device_count;
    device_spec_t devices[MAX_DEVICES_PER_BOARD];
} board_manifest_t;

#endif /* HARDWARE_SCHEMAS_CORE_H */