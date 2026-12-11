#ifndef CONTROL_MODEL_CDC_H
#define CONTROL_MODEL_CDC_H

#include <stdbool.h>
#include <stdint.h>

/* Numeric values match Pipeline.cdc_static_layout(). */
typedef enum {
    CONTROL_MODEL_CDC_ZOH = 0,
    CONTROL_MODEL_CDC_UNIT_DELAY = 1,
    CONTROL_MODEL_CDC_FIFO = 2,
    CONTROL_MODEL_CDC_PULSE = 3
} ControlModelCdcMode;

/* Immutable, compile-time data. All indices refer to caller-owned arrays. */
typedef struct {
    uint32_t mode;
    uint32_t src_slot;
    uint32_t dst_slot;
    uint32_t producer_domain;
    uint32_t consumer_domain;
    uint32_t fifo_offset;
    uint32_t fifo_capacity;
    float init;
} ControlModelCdcDesc;

/* Mutable state. FIFO samples live in a separate, fixed-size float array. */
typedef struct {
    float current;
    float next;
    float last;
    uint32_t head;
    uint32_t count;
} ControlModelCdcState;

typedef struct {
    const ControlModelCdcDesc *descs;
    ControlModelCdcState *states;
    uint32_t channel_count;
    float *fifo;
    uint32_t fifo_size;
    float *pool;
    uint32_t pool_size;
    uint32_t domain_count;
} ControlModelCdcRuntime;

/* Validate once during startup, before entering the control loop. */
bool control_model_cdc_validate(const ControlModelCdcRuntime *runtime);
bool control_model_cdc_init(ControlModelCdcRuntime *runtime);
bool control_model_cdc_reset(ControlModelCdcRuntime *runtime);
/* Called by one owner of this runtime; scheduling and synchronization are external. */
bool control_model_cdc_begin_domain(ControlModelCdcRuntime *runtime, uint32_t domain);
bool control_model_cdc_end_domain(ControlModelCdcRuntime *runtime, uint32_t domain);

#endif
