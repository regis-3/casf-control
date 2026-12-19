#include <assert.h>
#include <stdint.h>

#include "cs_scalar_storage.h"

int main(void) {
    uint32_t committed_cells[3] = {0};
    uint32_t pending_cells[3] = {0};
    CsScalarStorage committed, pending;
    assert(cs_scalar_storage_init(&committed, committed_cells, 3u));
    assert(cs_scalar_storage_init(&pending, pending_cells, 3u));

    assert(cs_scalar_storage_set(&committed, 0u, cs_f32(1.25f)));
    assert(cs_scalar_storage_set(&committed, 1u, cs_bool(true)));
    assert(cs_scalar_storage_set(&committed, 2u, cs_i32(-7)));
    assert(cs_scalar_storage_copy(&pending, &committed));

    CsValue value;
    assert(cs_scalar_storage_get(&pending, 0u, CS_VALUE_F32, &value));
    assert(value.as.scalar.f32 == 1.25f);
    assert(cs_scalar_storage_get(&pending, 1u, CS_VALUE_BOOL, &value));
    assert(value.as.scalar.boolean);
    assert(cs_scalar_storage_get(&pending, 2u, CS_VALUE_I32, &value));
    assert(value.as.scalar.i32 == -7);
    assert(!cs_scalar_storage_set(&pending, 0u, cs_f64(1.0)));
    assert(!cs_scalar_storage_get(&pending, 0u, CS_VALUE_STRUCT, &value));

    cs_scalar_storage_zero(&pending);
    assert(cs_scalar_storage_get(&pending, 0u, CS_VALUE_F32, &value));
    assert(value.as.scalar.f32 == 0.0f);
    return 0;
}
