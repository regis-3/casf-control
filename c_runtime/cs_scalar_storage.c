#include "cs_scalar_storage.h"

#include <string.h>

static bool scalar_type(CsValueType type) {
    return type == CS_VALUE_F32 || type == CS_VALUE_I32 || type == CS_VALUE_BOOL;
}

bool cs_scalar_storage_init(CsScalarStorage *storage, uint32_t *cells, uint32_t count) {
    if (!storage || (count != 0u && !cells)) return false;
    storage->cells = cells;
    storage->count = count;
    return true;
}

bool cs_scalar_storage_get(const CsScalarStorage *storage, uint32_t slot,
                           CsValueType type, CsValue *value) {
    if (!storage || !value || slot >= storage->count || !storage->cells || !scalar_type(type)) {
        return false;
    }
    const uint32_t cell = storage->cells[slot];
    switch (type) {
        case CS_VALUE_F32: {
            float sample;
            memcpy(&sample, &cell, sizeof sample);
            *value = cs_f32(sample);
            return true;
        }
        case CS_VALUE_I32: {
            int32_t sample;
            memcpy(&sample, &cell, sizeof sample);
            *value = cs_i32(sample);
            return true;
        }
        case CS_VALUE_BOOL:
            *value = cs_bool(cell != 0u);
            return true;
        default:
            return false;
    }
}

bool cs_scalar_storage_set(CsScalarStorage *storage, uint32_t slot, CsValue value) {
    if (!storage || slot >= storage->count || !storage->cells || !scalar_type(value.type)) {
        return false;
    }
    uint32_t cell = 0u;
    switch (value.type) {
        case CS_VALUE_F32:
            memcpy(&cell, &value.as.scalar.f32, sizeof cell);
            break;
        case CS_VALUE_I32:
            memcpy(&cell, &value.as.scalar.i32, sizeof cell);
            break;
        case CS_VALUE_BOOL:
            cell = value.as.scalar.boolean ? 1u : 0u;
            break;
        default:
            return false;
    }
    storage->cells[slot] = cell;
    return true;
}

void cs_scalar_storage_zero(CsScalarStorage *storage) {
    if (!storage || !storage->cells) return;
    memset(storage->cells, 0, storage->count * sizeof *storage->cells);
}

bool cs_scalar_storage_copy(CsScalarStorage *destination, const CsScalarStorage *source) {
    if (!destination || !source || destination->count != source->count ||
        (source->count != 0u && (!destination->cells || !source->cells))) {
        return false;
    }
    if (source->count != 0u) {
        memcpy(destination->cells, source->cells, source->count * sizeof *source->cells);
    }
    return true;
}
