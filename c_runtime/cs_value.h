#ifndef CS_VALUE_H
#define CS_VALUE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef uint32_t CsValueType;

enum {
    CS_VALUE_EMPTY = 0,
    CS_VALUE_F32 = 1,
    CS_VALUE_F64 = 2,
    CS_VALUE_I32 = 3,
    CS_VALUE_U32 = 4,
    CS_VALUE_BOOL = 5
};

/* Low bits contain one three-bit scalar type per field, first field first. */
#define CS_VALUE_STRUCT UINT32_C(0x80000000)
#define CS_STRUCT_MAX_FIELDS 10u
#define CS_STRUCT_MAX_BYTES 24u

typedef struct {
    CsValueType type;
    union {
        float f32;
        double f64;
        int32_t i32;
        uint32_t u32;
        bool boolean;
        uint8_t fields[CS_STRUCT_MAX_BYTES];
    } as;
} CsValue;

static inline CsValue cs_f32(float value) {
    return (CsValue){.type = CS_VALUE_F32, .as.f32 = value};
}

static inline CsValue cs_f64(double value) {
    return (CsValue){.type = CS_VALUE_F64, .as.f64 = value};
}

static inline CsValue cs_i32(int32_t value) {
    return (CsValue){.type = CS_VALUE_I32, .as.i32 = value};
}

static inline CsValue cs_u32(uint32_t value) {
    return (CsValue){.type = CS_VALUE_U32, .as.u32 = value};
}

static inline CsValue cs_bool(bool value) {
    return (CsValue){.type = CS_VALUE_BOOL, .as.boolean = value};
}

/* The exact little-endian payload size, or zero for an invalid type. */
size_t cs_value_wire_size(CsValueType type);
bool cs_value_valid(CsValue sample, CsValueType type);
/* Failed decodes leave the output unchanged. */
bool cs_value_decode(CsValueType type, const uint8_t *data, size_t length, CsValue *sample);
bool cs_value_field(const CsValue *sample, size_t index, CsValue *field);

#endif
