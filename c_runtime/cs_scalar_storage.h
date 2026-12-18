#ifndef CS_SCALAR_STORAGE_H
#define CS_SCALAR_STORAGE_H

#include "cs_value.h"

/* Compact storage for scalar-only generated artifacts.
 *
 * The slot type remains in the execution plan; the storage keeps only the
 * four-byte scalar payload. Structured CsValue values are deliberately
 * rejected so this backend cannot silently truncate them.
 */
typedef struct {
    uint32_t *cells;
    uint32_t count;
} CsScalarStorage;

bool cs_scalar_storage_init(CsScalarStorage *storage, uint32_t *cells, uint32_t count);
bool cs_scalar_storage_get(const CsScalarStorage *storage, uint32_t slot,
                           CsValueType type, CsValue *value);
bool cs_scalar_storage_set(CsScalarStorage *storage, uint32_t slot, CsValue value);
void cs_scalar_storage_zero(CsScalarStorage *storage);
bool cs_scalar_storage_copy(CsScalarStorage *destination, const CsScalarStorage *source);

#endif
