#ifndef CS_OWNER_H
#define CS_OWNER_H

#include <stdatomic.h>
#include <casf/runtime/ipc.h>

/* Application callback runs only in the owner task, never in the producer IRQ. */
typedef bool (*CsOwnerConsume)(void *context, const void *sample);

typedef struct {
    rt_queue_t samples;
    atomic_bool ready;
    void *scratch;
    CsOwnerConsume consume;
    void *context;
} CsOwner;

/* Initialize before enabling the sole producer. Storage and scratch are owned
   by the caller and must be disjoint and live until the producer is stopped. */
bool cs_owner_init(CsOwner *owner, void *storage,
                              size_t storage_slots, size_t sample_size,
                              void *scratch, CsOwnerConsume consume,
                              void *context);

/* Copies one complete sample; RT_FULL rejects it without changing the model. */
rt_status_t cs_owner_push_isr(CsOwner *owner, const void *sample);

/* Sole consumer. budget limits how many model ticks run in one call. */
bool cs_owner_poll(CsOwner *owner, uint32_t budget,
                              uint32_t *processed);

/* Stop and model configuration belong to the owner task. */
void cs_owner_stop(CsOwner *owner);
bool cs_owner_is_ready(const CsOwner *owner);

#endif
