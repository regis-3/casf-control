/* Scalar CDC descriptors, state, and domain tick phases.
 * A single owner advances and reads channels before evaluating a domain, then
 * publishes outgoing samples after the domain succeeds.
 */

#ifndef CS_CDC_H
#define CS_CDC_H

#include <stdbool.h>
#include <stdint.h>

#include "cs_value.h"

#define CS_EXTERNAL_DOMAIN UINT32_MAX

/* Numeric values match the scalar CDC modes in the binary schema. */
typedef enum {
    CS_CDC_ZOH = 0,
    CS_CDC_UNIT_DELAY = 1,
    CS_CDC_FIFO = 2,
    CS_CDC_PULSE = 3
} CsCdcMode;

/* Immutable, compile-time data. All indices refer to caller-owned arrays. */
typedef struct {
    const char *link_id;
    uint32_t mode;
    uint32_t src_slot;
    uint32_t dst_slot;
    uint32_t from_domain;
    uint32_t to_domain;
    uint32_t fifo_offset;
    uint32_t fifo_capacity;
    CsValue init;
} CsCdcDesc;

/* Mutable state. FIFO samples live in a separate, fixed-size float array. */
typedef struct {
    CsValue current;
    CsValue next;
    CsValue last;
    uint32_t head;
    uint32_t count;
} CsCdcState;

typedef struct {
    const CsCdcDesc *descs;
    CsCdcState *states;
    uint32_t channel_count;
    CsValue *fifo;
    uint32_t fifo_size;
    CsValue *pool;
    const CsValueType *slot_types;
    uint32_t pool_size;
    uint32_t domain_count;
} CsCdcRuntime;

/* Validate once during startup, before entering the control loop. */
bool cs_cdc_validate(const CsCdcRuntime *runtime);
bool cs_cdc_reset(CsCdcRuntime *runtime);
/* Individual actions use an index from a validated execution table. */
void cs_cdc_advance(CsCdcRuntime *runtime, uint32_t index);
void cs_cdc_read(CsCdcRuntime *runtime, uint32_t index);
void cs_cdc_write(CsCdcRuntime *runtime, uint32_t index);

#endif
