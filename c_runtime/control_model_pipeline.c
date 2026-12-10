#include "control_model_pipeline.h"

#include <math.h>

static bool within(uint32_t offset, uint32_t count, uint32_t total) {
    return offset <= total && count <= total - offset;
}

bool control_model_pipeline_validate(const ControlModelPipeline *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0) {
        return false;
    }
    const ControlModelPipelinePlan *p = pipeline->plan;
    if ((p->pool_size != 0 && (pipeline->pool == 0 || p->init_pool == 0)) ||
        (p->next_state_count != 0 && pipeline->next_state == 0) ||
        (p->row_count != 0 && p->rows == 0) ||
        (p->row_count != 0 && p->domain_rows == 0) ||
        (p->slot_count != 0 && p->slots == 0) ||
        (p->domain_count != 0 && p->domains == 0) ||
        (p->config_count != 0 && p->config_slots == 0) ||
        (p->top_output_count != 0 && p->top_outputs == 0) ||
        (pipeline->cdc.pool != pipeline->pool || pipeline->cdc.pool_size != p->pool_size ||
         pipeline->cdc.domain_count != p->domain_count) || !control_model_cdc_validate(&pipeline->cdc)) {
        return false;
    }
    for (uint32_t i = 0; i < p->slot_count; ++i) {
        if (p->slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->config_count; ++i) {
        if (p->config_slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->top_output_count; ++i) {
        if (p->top_outputs[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->row_count; ++i) {
        const ControlModelOpRow *r = &p->rows[i];
        if (r->op >= CONTROL_MODEL_OP_COUNT ||
            r->in_count != control_model_ops[r->op].input_count ||
            r->out_count != control_model_ops[r->op].output_count ||
            r->cfg_count != control_model_ops[r->op].config_count ||
            r->state_count != control_model_ops[r->op].state_count ||
            !within(r->in_offset, r->in_count, p->slot_count) ||
            !within(r->out_offset, r->out_count, p->slot_count) ||
            !within(r->cfg_offset, r->cfg_count, p->slot_count) ||
            !within(r->state_offset, r->state_count, p->slot_count) ||
            !within(r->next_offset, r->state_count, p->next_state_count)) {
            return false;
        }
    }
    for (uint32_t i = 0; i < p->domain_count; ++i) {
        const ControlModelDomainDesc *d = &p->domains[i];
        if (!within(d->row_offset, d->row_count, p->row_count) ||
            d->min_dt > d->max_dt || !isfinite(d->min_dt) || !isfinite(d->max_dt) ||
            (d->has_default_dt && !isfinite(d->default_dt))) {
            return false;
        }
        for (uint32_t j = 0; j < d->row_count; ++j) {
            if (p->domain_rows[d->row_offset + j] >= p->row_count) return false;
        }
    }
    return true;
}

bool control_model_pipeline_init(ControlModelPipeline *pipeline) {
    if (!control_model_pipeline_validate(pipeline)) return false;
    const ControlModelPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->pool_size; ++i) pipeline->pool[i] = p->init_pool[i];
    for (uint32_t i = 0; i < p->next_state_count; ++i) pipeline->next_state[i] = 0.0f;
    pipeline->enabled = true;
    return control_model_cdc_reset(&pipeline->cdc);
}

void control_model_pipeline_reset(ControlModelPipeline *pipeline) {
    const ControlModelPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->pool_size; ++i) {
        bool config = false;
        for (uint32_t j = 0; j < p->config_count; ++j) {
            if (p->config_slots[j] == i) { config = true; break; }
        }
        if (!config) pipeline->pool[i] = p->init_pool[i];
    }
    for (uint32_t i = 0; i < p->next_state_count; ++i) pipeline->next_state[i] = 0.0f;
    (void)control_model_cdc_reset(&pipeline->cdc);
}

bool control_model_pipeline_step(ControlModelPipeline *pipeline, uint32_t domain, float dt, bool has_dt) {
    const ControlModelPipelinePlan *p = pipeline->plan;
    if (domain >= p->domain_count) return false;
    const ControlModelDomainDesc *d = &p->domains[domain];
    if (!pipeline->enabled) {
        for (uint32_t i = 0; i < p->top_output_count; ++i) pipeline->pool[p->top_outputs[i]] = 0.0f;
        return true;
    }
    const float raw_dt = has_dt ? dt : (d->has_default_dt ? d->default_dt : 0.0f);
    const float safe_dt = fmaxf(d->min_dt, fminf(d->max_dt, raw_dt));
    control_model_cdc_begin_domain(&pipeline->cdc, domain);

    for (uint32_t i = 0; i < d->row_count; ++i) {
        const ControlModelOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (r->op == CONTROL_MODEL_OP_UNIT_DELAY) {
            pipeline->pool[p->slots[r->out_offset]] = pipeline->pool[p->slots[r->state_offset]];
        }
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const ControlModelOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (r->op == CONTROL_MODEL_OP_UNIT_DELAY) continue;
        control_model_ops[r->op].step(
            safe_dt, pipeline->pool, &p->slots[r->in_offset], &p->slots[r->out_offset],
            &p->slots[r->cfg_offset], &p->slots[r->state_offset], &pipeline->next_state[r->next_offset]
        );
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const ControlModelOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (r->op == CONTROL_MODEL_OP_UNIT_DELAY) {
            pipeline->next_state[r->next_offset] = pipeline->pool[p->slots[r->in_offset]];
        }
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const ControlModelOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        for (uint32_t j = 0; j < r->state_count; ++j) {
            pipeline->pool[p->slots[r->state_offset + j]] = pipeline->next_state[r->next_offset + j];
        }
    }
    control_model_cdc_end_domain(&pipeline->cdc, domain);
    return true;
}
