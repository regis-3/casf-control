#include "ctrlmodel.h"
#include <string.h>

static float cm_clamp_dt(const cm_domain_t *dom, float dt) {
    float val = (dt > 0.0f) ? dt : dom->default_dt;
    if (val < dom->min_dt) val = dom->min_dt;
    if (val > dom->max_dt) val = dom->max_dt;
    return val;
}

static void cm_exec_row(const cm_row_t *row, float *pool, float dt) {
    if (!row || !row->step_fn) return;
    row->step_fn(
        dt,
        pool,
        row->ins, row->in_count,
        row->outs, row->out_count,
        row->cfgs, row->cfg_count,
        row->states, row->state_count
    );
}

bool cm_vm_attach(cm_vm_t *vm, const cm_table_t *table, float *pool_buf, size_t pool_buf_len) {
    if (!vm || !table || !pool_buf) return false;
    if (pool_buf_len < (size_t)table->pool_size) return false;

    vm->table = table;
    vm->pool = pool_buf;
    vm->enabled = true;

    if (table->init_pool) {
        memcpy(vm->pool, table->init_pool, (size_t)table->pool_size * sizeof(float));
    } else {
        memset(vm->pool, 0, (size_t)table->pool_size * sizeof(float));
    }
    return true;
}

void cm_vm_reset(cm_vm_t *vm) {
    if (!vm || !vm->table || !vm->pool) return;
    const cm_table_t *t = vm->table;

    for (uint16_t i = 0; i < t->pool_size; ++i) {
        uint8_t is_cfg = (t->is_cfg_mask) ? t->is_cfg_mask[i] : 0u;
        if (!is_cfg) {
            vm->pool[i] = (t->init_pool) ? t->init_pool[i] : 0.0f;
        }
    }
}

void cm_vm_step_domain(cm_vm_t *vm, uint16_t domain_id, float dt) {
    if (!vm || !vm->table || !vm->pool) return;
    const cm_table_t *t = vm->table;

    if (!vm->enabled) {
        for (uint16_t i = 0; i < t->out_slot_count; ++i) {
            vm->pool[t->out_slots[i]] = 0.0f;
        }
        return;
    }

    if (domain_id >= t->domain_count) return;
    const cm_domain_t *dom = &t->domains[domain_id];
    const float safe_dt = cm_clamp_dt(dom, dt);

    for (uint16_t i = 0; i < dom->row_count; ++i) {
        uint16_t r_idx = dom->row_indices[i];
        if (r_idx < t->row_count) {
            cm_exec_row(&t->rows[r_idx], vm->pool, safe_dt);
        }
    }
}

void cm_vm_step_all(cm_vm_t *vm, float dt) {
    if (!vm || !vm->table || !vm->pool) return;
    const cm_table_t *t = vm->table;

    if (!vm->enabled) {
        for (uint16_t i = 0; i < t->out_slot_count; ++i) {
            vm->pool[t->out_slots[i]] = 0.0f;
        }
        return;
    }

    for (uint16_t i = 0; i < t->row_count; ++i) {
        cm_exec_row(&t->rows[i], vm->pool, dt);
    }
}
