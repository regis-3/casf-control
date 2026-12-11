#include "control_model_cdc.h"

bool control_model_cdc_validate(const ControlModelCdcRuntime *runtime) {
    if (runtime == 0 || (runtime->channel_count != 0 && (runtime->descs == 0 || runtime->states == 0)) ||
        (runtime->fifo_size != 0 && runtime->fifo == 0) ||
        (runtime->pool_size != 0 && runtime->pool == 0)) {
        return false;
    }
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const ControlModelCdcDesc *d = &runtime->descs[i];
        if (d->mode > CONTROL_MODEL_CDC_PULSE || d->src_slot >= runtime->pool_size ||
            d->dst_slot >= runtime->pool_size || d->producer_domain >= runtime->domain_count ||
            d->consumer_domain >= runtime->domain_count) {
            return false;
        }
        if (d->mode == CONTROL_MODEL_CDC_FIFO) {
            if (d->fifo_capacity == 0 || d->fifo_offset > runtime->fifo_size ||
                d->fifo_capacity > runtime->fifo_size - d->fifo_offset) {
                return false;
            }
            for (uint32_t j = 0; j < i; ++j) {
                const ControlModelCdcDesc *other = &runtime->descs[j];
                if (other->mode == CONTROL_MODEL_CDC_FIFO &&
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

bool control_model_cdc_init(ControlModelCdcRuntime *runtime) {
    return control_model_cdc_reset(runtime);
}

bool control_model_cdc_reset(ControlModelCdcRuntime *runtime) {
    if (!control_model_cdc_validate(runtime)) return false;
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const ControlModelCdcDesc *d = &runtime->descs[i];
        ControlModelCdcState *s = &runtime->states[i];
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

bool control_model_cdc_begin_domain(ControlModelCdcRuntime *runtime, uint32_t domain) {
    if (runtime == 0 || domain >= runtime->domain_count) return false;
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const ControlModelCdcDesc *d = &runtime->descs[i];
        if (d->producer_domain == domain && d->mode == CONTROL_MODEL_CDC_UNIT_DELAY) {
            runtime->states[i].current = runtime->states[i].next;
        }
    }
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const ControlModelCdcDesc *d = &runtime->descs[i];
        ControlModelCdcState *s = &runtime->states[i];
        if (d->consumer_domain != domain) {
            continue;
        }
        switch (d->mode) {
            case CONTROL_MODEL_CDC_ZOH:
            case CONTROL_MODEL_CDC_UNIT_DELAY:
                runtime->pool[d->dst_slot] = s->current;
                break;
            case CONTROL_MODEL_CDC_FIFO:
                if (s->count != 0) {
                    s->last = runtime->fifo[d->fifo_offset + s->head];
                    s->head = (s->head + 1) % d->fifo_capacity;
                    --s->count;
                }
                runtime->pool[d->dst_slot] = s->last;
                break;
            case CONTROL_MODEL_CDC_PULSE:
                runtime->pool[d->dst_slot] = s->current;
                s->current = d->init;
                break;
            default:
                break; /* control_model_cdc_validate() rejects this before runtime. */
        }
    }
    return true;
}

bool control_model_cdc_end_domain(ControlModelCdcRuntime *runtime, uint32_t domain) {
    if (runtime == 0 || domain >= runtime->domain_count) return false;
    for (uint32_t i = 0; i < runtime->channel_count; ++i) {
        const ControlModelCdcDesc *d = &runtime->descs[i];
        ControlModelCdcState *s = &runtime->states[i];
        if (d->producer_domain != domain) {
            continue;
        }
        const float sample = runtime->pool[d->src_slot];
        switch (d->mode) {
            case CONTROL_MODEL_CDC_ZOH:
            case CONTROL_MODEL_CDC_PULSE:
                s->current = sample;
                break;
            case CONTROL_MODEL_CDC_UNIT_DELAY:
                s->next = sample;
                break;
            case CONTROL_MODEL_CDC_FIFO:
                if (s->count == d->fifo_capacity) {
                    runtime->fifo[d->fifo_offset + s->head] = sample;
                    s->head = (s->head + 1) % d->fifo_capacity;
                } else {
                    const uint32_t tail = (s->head + s->count) % d->fifo_capacity;
                    runtime->fifo[d->fifo_offset + tail] = sample;
                    ++s->count;
                }
                break;
            default:
                break; /* control_model_cdc_validate() rejects this before runtime. */
        }
    }
    return true;
}
