#include "cs_owner.h"

#include <stdint.h>

bool cs_owner_init(CsOwner *owner, void *storage,
                              size_t storage_slots, size_t sample_size,
                              void *scratch, CsOwnerConsume consume,
                              void *context) {
    if (owner == 0 || storage == 0 || scratch == 0 || consume == 0 ||
        sample_size == 0u || storage_slots < 2u ||
        storage_slots > SIZE_MAX / sample_size) return false;
    atomic_init(&owner->ready, false);
    owner->scratch = scratch;
    owner->consume = consume;
    owner->context = context;
    if (rt_queue_init(&owner->samples, storage, storage_slots * sample_size,
                      sample_size) != RT_OK ||
        !rt_queue_is_lock_free(&owner->samples) ||
        !atomic_is_lock_free(&owner->ready)) return false;
    atomic_store_explicit(&owner->ready, true, memory_order_release);
    return true;
}

rt_status_t cs_owner_push_isr(CsOwner *owner, const void *sample) {
    if (owner == 0 || sample == 0 ||
        !atomic_load_explicit(&owner->ready, memory_order_acquire)) return RT_INVALID;
    return rt_queue_push_isr(&owner->samples, sample);
}

bool cs_owner_poll(CsOwner *owner, uint32_t budget,
                              uint32_t *processed) {
    if (processed != 0) *processed = 0u;
    if (!cs_owner_is_ready(owner)) return false;
    for (uint32_t i = 0; i < budget; ++i) {
        rt_status_t status = rt_queue_pop(&owner->samples, owner->scratch);
        if (status == RT_EMPTY) return true;
        if (status != RT_OK || !owner->consume(owner->context, owner->scratch)) {
            cs_owner_stop(owner);
            return false;
        }
        if (processed != 0) ++*processed;
    }
    return true;
}

void cs_owner_stop(CsOwner *owner) {
    if (owner != 0) atomic_store_explicit(&owner->ready, false, memory_order_release);
}

bool cs_owner_is_ready(const CsOwner *owner) {
    return owner != 0 && atomic_load_explicit(&owner->ready, memory_order_acquire);
}
