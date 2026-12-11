#ifndef CONTROL_MODEL_OWNER_H
#define CONTROL_MODEL_OWNER_H

#include <stdatomic.h>
#include <casf/runtime/ipc.h>

/* Application callback runs only in the owner task, never in the producer IRQ. */
typedef bool (*ControlModelOwnerConsume)(void *context, const void *sample);

typedef struct {
    rt_queue_t samples;
    atomic_bool ready;
    void *scratch;
    ControlModelOwnerConsume consume;
    void *context;
} ControlModelOwner;

/* Initialize before enabling the sole producer. Storage and scratch are owned
   by the caller and must be disjoint and live until the producer is stopped. */
bool control_model_owner_init(ControlModelOwner *owner, void *storage,
                              size_t storage_slots, size_t sample_size,
                              void *scratch, ControlModelOwnerConsume consume,
                              void *context);

/* Copies one complete sample; RT_FULL rejects it without changing the model. */
rt_status_t control_model_owner_push_isr(ControlModelOwner *owner, const void *sample);

/* Sole consumer. budget limits how many model ticks run in one call. */
bool control_model_owner_poll(ControlModelOwner *owner, uint32_t budget,
                              uint32_t *processed);

/* Stop and model configuration belong to the owner task. */
void control_model_owner_stop(ControlModelOwner *owner);
bool control_model_owner_is_ready(const ControlModelOwner *owner);

#endif
