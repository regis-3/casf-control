#ifndef CS_VALUE_H
#define CS_VALUE_H

#include <math.h>
#include <stdbool.h>

typedef enum {
    CS_VALUE_EMPTY = 0,
    CS_VALUE_F32 = 1,
    CS_VALUE_TEMPERATURE = 2
} CsValueType;

typedef struct {
    float temperature;
    bool valid;
} CsTemperatureSample;

typedef struct {
    CsValueType type;
    union {
        float f32;
        CsTemperatureSample temperature;
    } as;
} CsValue;

static inline CsValue cs_f32(float value) {
    return (CsValue){.type = CS_VALUE_F32, .as.f32 = value};
}

static inline CsValue cs_temperature(CsTemperatureSample sample) {
    return (CsValue){.type = CS_VALUE_TEMPERATURE, .as.temperature = sample};
}

static inline bool cs_value_valid(CsValue sample, CsValueType type) {
    if (sample.type != type) return false;
    switch (type) {
        case CS_VALUE_F32: return isfinite(sample.as.f32);
        case CS_VALUE_TEMPERATURE: return isfinite(sample.as.temperature.temperature);
        default: return false;
    }
}

#endif
