#include "cs_value.h"

#include <float.h>
#include <math.h>
#include <string.h>

_Static_assert(sizeof(float) == sizeof(uint32_t) && FLT_RADIX == 2 &&
               FLT_MANT_DIG == 24 && FLT_MAX_EXP == 128, "Expected binary32 float");
_Static_assert(sizeof(double) == sizeof(uint64_t) && DBL_MANT_DIG == 53 &&
               DBL_MAX_EXP == 1024, "Expected binary64 double");

static size_t scalar_size(CsValueType type) {
    switch (type) {
        case CS_VALUE_F32:
        case CS_VALUE_I32:
        case CS_VALUE_U32: return 4;
        case CS_VALUE_F64: return 8;
        case CS_VALUE_BOOL: return 1;
        default: return 0;
    }
}

size_t cs_value_wire_size(CsValueType type) {
    if (!(type & CS_VALUE_STRUCT)) return scalar_size(type);
    CsValueType layout = type & ~CS_VALUE_STRUCT;
    size_t size = 0;
    for (size_t i = 0; layout && i < CS_STRUCT_MAX_FIELDS; ++i, layout >>= 3) {
        const size_t width = scalar_size(layout & 7u);
        if (!width) return 0;
        size += width;
    }
    return !layout && size <= CS_STRUCT_MAX_BYTES ? size : 0;
}

static bool decode_scalar(CsValueType type, const uint8_t *data, size_t size, CsValue *sample) {
    uint64_t bits = 0;
    for (size_t i = 0; i < size; ++i) bits |= (uint64_t)data[i] << (8 * i);
    CsValue value = {.type = type};
    const uint32_t low = (uint32_t)bits;
    switch (type) {
        case CS_VALUE_F32:
            memcpy(&value.as.scalar.f32, &low, sizeof low);
            if (!isfinite(value.as.scalar.f32)) return false;
            break;
        case CS_VALUE_F64:
            memcpy(&value.as.scalar.f64, &bits, sizeof bits);
            if (!isfinite(value.as.scalar.f64)) return false;
            break;
        case CS_VALUE_I32:
            value.as.scalar.i32 = low <= INT32_MAX ? (int32_t)low : -1 - (int32_t)(UINT32_MAX - low);
            break;
        case CS_VALUE_U32:
            value.as.scalar.u32 = low;
            break;
        case CS_VALUE_BOOL:
            if (bits > 1) return false;
            value.as.scalar.boolean = bits != 0;
            break;
        default: return false;
    }
    *sample = value;
    return true;
}

static bool valid_fields(CsValueType layout, const uint8_t *data) {
    for (; layout; layout >>= 3) {
        const CsValueType type = layout & 7u;
        const size_t size = scalar_size(type);
        CsValue field;
        if (!decode_scalar(type, data, size, &field)) return false;
        data += size;
    }
    return true;
}

bool cs_value_valid(CsValue sample, CsValueType type) {
    if (sample.type != type) return false;
    switch (type) {
        case CS_VALUE_F32: return isfinite(sample.as.scalar.f32);
        case CS_VALUE_F64: return isfinite(sample.as.scalar.f64);
        case CS_VALUE_I32:
        case CS_VALUE_U32:
        case CS_VALUE_BOOL: return true;
        default: return (type & CS_VALUE_STRUCT) && cs_value_wire_size(type) &&
                        valid_fields(type & ~CS_VALUE_STRUCT, sample.as.structure.bytes);
    }
}

bool cs_value_decode(CsValueType type, const uint8_t *data, size_t length, CsValue *sample) {
    if (!data || !sample || !length || cs_value_wire_size(type) != length) return false;
    if (!(type & CS_VALUE_STRUCT)) return decode_scalar(type, data, length, sample);
    if (!valid_fields(type & ~CS_VALUE_STRUCT, data)) return false;
    CsValue value = {.type = type, .as.structure.bytes = {0}};
    memcpy(value.as.structure.bytes, data, length);
    *sample = value;
    return true;
}

bool cs_value_field(const CsValue *sample, size_t index, CsValue *field) {
    if (!sample || !field || !(sample->type & CS_VALUE_STRUCT) || !cs_value_wire_size(sample->type))
        return false;
    CsValueType layout = sample->type & ~CS_VALUE_STRUCT;
    const uint8_t *data = sample->as.structure.bytes;
    for (; layout && index; layout >>= 3, --index) data += scalar_size(layout & 7u);
    const CsValueType type = layout & 7u;
    return layout && decode_scalar(type, data, scalar_size(type), field);
}
