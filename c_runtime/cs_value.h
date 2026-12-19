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

/* Scalar storage is intentionally separate from the byte storage used by
 * structured values.  A scalar never exposes a misleading fields[] member. */
typedef union {
    float f32;
    double f64;
    int32_t i32;
    uint32_t u32;
    bool boolean;
} CsSingleValue;

typedef struct {
    uint8_t bytes[CS_STRUCT_MAX_BYTES];
} CsStruct;

/* Keep the public CsValue layout compact while naming its two storage modes. */
typedef struct {
    CsValueType type;
    union {
        CsSingleValue scalar;
        CsStruct structure;
    } as;
} CsValue;

static inline CsValue cs_f32(float value) {
    return (CsValue){.type = CS_VALUE_F32, .as.scalar.f32 = value};
}

static inline CsValue cs_f64(double value) {
    return (CsValue){.type = CS_VALUE_F64, .as.scalar.f64 = value};
}

static inline CsValue cs_i32(int32_t value) {
    return (CsValue){.type = CS_VALUE_I32, .as.scalar.i32 = value};
}

static inline CsValue cs_u32(uint32_t value) {
    return (CsValue){.type = CS_VALUE_U32, .as.scalar.u32 = value};
}

static inline CsValue cs_bool(bool value) {
    return (CsValue){.type = CS_VALUE_BOOL, .as.scalar.boolean = value};
}

/* The exact little-endian payload size, or zero for an invalid type. */
size_t cs_value_wire_size(CsValueType type);
bool cs_value_valid(CsValue sample, CsValueType type);
/* Failed decodes leave the output unchanged. */
bool cs_value_decode(CsValueType type, const uint8_t *data, size_t length, CsValue *sample);
bool cs_value_field(const CsValue *sample, size_t index, CsValue *field);

#endif
