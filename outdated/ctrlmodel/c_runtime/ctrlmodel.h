#ifndef CTRLMODEL_H
#define CTRLMODEL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef void (*cm_op_fn)(
    float dt,
    float *pool,
    const uint16_t *ins,
    uint8_t in_count,
    const uint16_t *outs,
    uint8_t out_count,
    const uint16_t *cfgs,
    uint8_t cfg_count,
    const uint16_t *states,
    uint8_t state_count
);

typedef struct {
    uint16_t op_id;
    uint16_t domain_id;
    cm_op_fn step_fn;
    const uint16_t *ins;
    uint8_t in_count;
    const uint16_t *outs;
    uint8_t out_count;
    const uint16_t *cfgs;
    uint8_t cfg_count;
    const uint16_t *states;
    uint8_t state_count;
} cm_row_t;

typedef struct {
    uint16_t domain_id;
    const uint16_t *row_indices;
    uint16_t row_count;
    float default_dt;
    float min_dt;
    float max_dt;
} cm_domain_t;

typedef struct {
    const cm_row_t *rows;
    uint16_t row_count;
    const cm_domain_t *domains;
    uint16_t domain_count;
    const float *init_pool;
    const uint8_t *is_cfg_mask;
    const uint16_t *out_slots;
    uint16_t out_slot_count;
    uint16_t pool_size;
} cm_table_t;

typedef struct {
    const cm_table_t *table;
    float *pool;
    bool enabled;
} cm_vm_t;

bool cm_vm_attach(cm_vm_t *vm, const cm_table_t *table, float *pool_buf, size_t pool_buf_len);
void cm_vm_reset(cm_vm_t *vm);
void cm_vm_step_domain(cm_vm_t *vm, uint16_t domain_id, float dt);
void cm_vm_step_all(cm_vm_t *vm, float dt);

#ifdef __cplusplus
}
#endif

#endif /* CTRLMODEL_H */
