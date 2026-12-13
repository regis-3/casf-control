/* Move scalar samples across execution domains.
 * The begin phase advances producer delays and reads incoming channels. The
 * end phase publishes outgoing samples. The caller owns the tick transaction.
 */

#include "cs_cdc.h"

#include <math.h>

bool cs_cdc_validate(const CsCdcRuntime *runtime) {
    if (runtime == 0 || (runtime->channel_count != 0 && (runtime->descs == 0 || runtime->states == 0)) ||
        (runtime->fifo_size != 0 && runtime->fifo == 0) ||
        (runtime->pool_size != 0 && runtime->pool == 0)) {
        return false;
    }
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const CsCdcDesc *d = &runtime->descs[i];

        if (d->mode > CS_CDC_PULSE || !isfinite(d->init) || d->src_slot >= runtime->pool_size ||
            d->dst_slot >= runtime->pool_size || d->producer_domain >= runtime->domain_count ||
            d->consumer_domain >= runtime->domain_count) {
            return false;
        }

        if (d->mode == CS_CDC_FIFO) {
            if (d->fifo_capacity == 0 || d->fifo_offset > runtime->fifo_size ||
                d->fifo_capacity > runtime->fifo_size - d->fifo_offset) {
                return false;
            }
            for (uint32_t j = 0; j < i; ++j) {
                const CsCdcDesc *other = &runtime->descs[j];
                if (other->mode == CS_CDC_FIFO &&
                    d->fifo_offset < other->fifo_offset + other->fifo_capacity &&
                    other->fifo_offset < d->fifo_offset + d->fifo_capacity) {
                    return false;
                }
            }
        } else if (d->fifo_capacity != 0) {
            return false;
        }
    }
    return true;
}

bool cs_cdc_init(CsCdcRuntime *runtime) {
    return cs_cdc_reset(runtime);
}

bool cs_cdc_reset(CsCdcRuntime *runtime) {
    if (!cs_cdc_validate(runtime)) return false;
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const CsCdcDesc *d = &runtime->descs[i];
        CsCdcState *s = &runtime->states[i];
        s->current = d->init;
        s->next = d->init;
        s->last = d->init;
        s->head = 0;
        s->count = 0;
        runtime->pool[d->dst_slot] = d->init;
    }
    for (uint32_t i = 0; i < runtime->fifo_size; ++i) {
        runtime->fifo[i] = 0.0f;
    }
    return true;
}

bool cs_cdc_begin_domain(CsCdcRuntime *runtime, uint32_t domain) {
    if (runtime == 0 || domain >= runtime->domain_count)
        return false;

    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const CsCdcDesc *d = &runtime->descs[i];

        if (d->producer_domain == domain && d->mode == CS_CDC_UNIT_DELAY) {
            runtime->states[i].current = runtime->states[i].next;
        }
    }
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const CsCdcDesc *d = &runtime->descs[i];

        CsCdcState *s = &runtime->states[i];

        if (d->consumer_domain != domain) {
            continue;
        }

        switch (d->mode) {
            case CS_CDC_ZOH:
            case CS_CDC_UNIT_DELAY:
                runtime->pool[d->dst_slot] = s->current;
                break;
            case CS_CDC_FIFO:
                if (s->count != 0) {
                    s->last = runtime->fifo[d->fifo_offset + s->head];
                    s->head = (s->head + 1) % d->fifo_capacity;
                    --s->count;
                }
                runtime->pool[d->dst_slot] = s->last;
                break;
            case CS_CDC_PULSE:
                runtime->pool[d->dst_slot] = s->current;
                s->current = d->init;
                break;
            default:
                break; /* cs_cdc_validate() rejects this before runtime. */
        }
    }
    return true;
}

bool cs_cdc_end_domain(CsCdcRuntime *runtime, uint32_t domain) {
    if (runtime == 0 || domain >= runtime->domain_count) return false;
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const CsCdcDesc *d = &runtime->descs[i];
        CsCdcState *s = &runtime->states[i];
        if (d->producer_domain != domain) {
            continue;
        }
        const float sample = runtime->pool[d->src_slot];
        switch (d->mode) {
            case CS_CDC_ZOH:
            case CS_CDC_PULSE:
                s->current = sample;
                break;
            case CS_CDC_UNIT_DELAY:
                s->next = sample;
                break;
            case CS_CDC_FIFO:
                if (s->count == d->fifo_capacity) {
                    runtime->fifo[d->fifo_offset + s->head] = sample;
                    s->head = (s->head + 1) % d->fifo_capacity;
                } else {
                    const uint32_t remaining = d->fifo_capacity - s->head;
                    const uint32_t tail = s->count < remaining ? s->head + s->count : s->count - remaining;
                    runtime->fifo[d->fifo_offset + tail] = sample;
                    ++s->count;
                }
                break;
            default:
                break; /* cs_cdc_validate() rejects this before runtime. */
        }
    }
    return true;
}
