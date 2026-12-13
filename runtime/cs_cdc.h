/* Scalar CDC descriptors, state, and domain tick phases.
 * A single owner advances and reads channels before evaluating a domain, then
 * publishes outgoing samples after the domain succeeds.
 */

#ifndef CS_CDC_H
#define CS_CDC_H

#include <stdbool.h>
#include <stdint.h>

/* Numeric values match the scalar CDC modes in the binary schema. */
typedef enum {
    CS_CDC_ZOH = 0,
    CS_CDC_UNIT_DELAY = 1,
    CS_CDC_FIFO = 2,
    CS_CDC_PULSE = 3
} CsCdcMode;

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
} CsCdcDesc;

/* Mutable state. FIFO samples live in a separate, fixed-size float array. */
typedef struct {
    float current;
    float next;
    float last;
    uint32_t head;
    uint32_t count;
} CsCdcState;

typedef struct {
    const CsCdcDesc *descs;
    CsCdcState *states;
    uint32_t channel_count;
    float *fifo;
    uint32_t fifo_size;
    float *pool;
    uint32_t pool_size;
    uint32_t domain_count;
} CsCdcRuntime;

/* Validate once during startup, before entering the control loop. */
bool cs_cdc_validate(const CsCdcRuntime *runtime);
bool cs_cdc_init(CsCdcRuntime *runtime);
bool cs_cdc_reset(CsCdcRuntime *runtime);
/* Called by one owner of this runtime; scheduling and synchronization are external. */
bool cs_cdc_begin_domain(CsCdcRuntime *runtime, uint32_t domain);
bool cs_cdc_end_domain(CsCdcRuntime *runtime, uint32_t domain);

#endif
