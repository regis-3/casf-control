/* Bounded readers for the .csn binary formats.
 * Advance a byte cursor and decode little-endian integers, binary32 values,
 * NUL-terminated names, and length-prefixed blocks.
 */

#ifndef CS_SCHEMA_WIRE_H
#define CS_SCHEMA_WIRE_H

#include "cs_node_schema.h"

#include <float.h>
#include <string.h>

static inline const uint8_t *cs_wire_take(CsArray *reader, size_t count) {
    if (count > reader->count) return NULL;
    const uint8_t *start = reader->items;
    reader->items = start + count;
    reader->count -= count;
    return start;
}

static inline const char *cs_wire_text(CsArray *reader) {
    const uint8_t *start = reader->items;
    const uint8_t *end = memchr(start, 0, reader->count);
    if (!end) return NULL;
    return (const char *)cs_wire_take(reader, (size_t)(end - start) + 1);
}

static inline const char *cs_wire_name(CsArray *reader) {
    const char *value = cs_wire_text(reader);
    return value && *value ? value : NULL;
}

static inline bool cs_wire_u16(CsArray *reader, uint16_t *value) {
    const uint8_t *bytes = cs_wire_take(reader, 2);
    if (!bytes) return false;
    *value = (uint16_t)(bytes[0] | ((uint16_t)bytes[1] << 8));
    return true;
}

static inline bool cs_wire_u32(CsArray *reader, uint32_t *value) {
    const uint8_t *bytes = cs_wire_take(reader, 4);
    if (!bytes) return false;
    *value = (uint32_t)bytes[0] | ((uint32_t)bytes[1] << 8) |
             ((uint32_t)bytes[2] << 16) | ((uint32_t)bytes[3] << 24);
    return true;
}

static inline bool cs_wire_f32(CsArray *reader, float *value) {
    _Static_assert(sizeof(float) == sizeof(uint32_t) && FLT_RADIX == 2 &&
                   FLT_MANT_DIG == 24 && FLT_MAX_EXP == 128, "Expected binary32 float");
    uint32_t bits;
    if (!cs_wire_u32(reader, &bits)) return false;
    memcpy(value, &bits, sizeof bits);
    return true;
}

static inline bool cs_wire_block(CsArray *reader, CsArray *block) {
    uint16_t length;
    if (!cs_wire_u16(reader, &length)) return false;
    const uint8_t *data = cs_wire_take(reader, length);
    if (!data) return false;
    *block = (CsArray){.items = data, .count = length};
    return true;
}

#endif
