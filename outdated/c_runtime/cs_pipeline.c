#include "cs_pipeline.h"

#include <math.h>

static bool within(uint32_t offset, uint32_t count, uint32_t total) {
    return offset <= total && count <= total - offset;
}

static void zero_outputs(CsPipeline *pipeline) {
    const CsPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->top_output_count; ++i) {
        pipeline->pool[p->top_outputs[i]] = 0.0f;
    }
    for (uint32_t i = 0; i < p->output_count; ++i) {
        pipeline->pool[p->output_slots[i]] = 0.0f;
    }
}

static bool slot_in_list(uint32_t slot, const uint32_t *list, uint32_t count) {
    for (uint32_t i = 0; i < count; ++i) {
        if (list[i] == slot) return true;
    }
    return false;
}

bool cs_pipeline_validate(const CsPipeline *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0) {
        return false;
    }
    const CsPipelinePlan *p = pipeline->plan;
    if ((p->pool_size != 0 && (pipeline->pool == 0 || p->init_pool == 0)) ||
        (p->next_state_count != 0 && pipeline->next_state == 0) ||
        (p->row_count != 0 && p->rows == 0) ||
        (p->row_count != 0 && p->domain_rows == 0) ||
        (p->slot_count != 0 && p->slots == 0) ||
        (p->domain_count != 0 && p->domains == 0) ||
        (p->config_count != 0 && p->config_slots == 0) ||
        (p->top_output_count != 0 && p->top_outputs == 0) ||
        (p->input_count != 0 && p->input_slots == 0) ||
        (p->output_count != 0 && p->output_slots == 0) ||
        (pipeline->cdc.pool != pipeline->pool || pipeline->cdc.pool_size != p->pool_size ||
         pipeline->cdc.domain_count != p->domain_count) || !cs_cdc_validate(&pipeline->cdc)) {
        return false;
    }
    for (uint32_t i = 0; i < p->slot_count; ++i) {
        if (p->slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->config_count; ++i) {
        if (p->config_slots[i] >= p->pool_size) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (p->config_slots[j] == p->config_slots[i]) return false;
        }
    }
    for (uint32_t i = 0; i < p->top_output_count; ++i) {
        if (p->top_outputs[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->input_count; ++i) {
        if (p->input_slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->output_count; ++i) {
        if (p->output_slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->row_count; ++i) {
        const CsOpRow *r = &p->rows[i];
        if (r->op >= CS_OP_COUNT ||
            r->in_count != cs_ops[r->op].input_count ||
            r->out_count != cs_ops[r->op].output_count ||
            r->cfg_count != cs_ops[r->op].config_count ||
            r->state_count != cs_ops[r->op].state_count ||
            !within(r->in_offset, r->in_count, p->slot_count) ||
            !within(r->out_offset, r->out_count, p->slot_count) ||
            !within(r->cfg_offset, r->cfg_count, p->slot_count) ||
            !within(r->state_offset, r->state_count, p->slot_count) ||
            !within(r->next_offset, r->state_count, p->next_state_count)) {
            return false;
        }
        for (uint32_t cfg = 0; cfg < r->cfg_count; ++cfg) {
            if (!slot_in_list(p->slots[r->cfg_offset + cfg], p->config_slots, p->config_count)) {
                return false;
            }
        }
    }
    for (uint32_t i = 0; i < p->config_count; ++i) {
        bool found = false;
        for (uint32_t row = 0; row < p->row_count && !found; ++row) {
            const CsOpRow *r = &p->rows[row];
            for (uint32_t cfg = 0; cfg < r->cfg_count; ++cfg) {
                if (p->slots[r->cfg_offset + cfg] == p->config_slots[i]) {
                    found = true;
                    break;
                }
            }
        }
        if (!found) return false;
    }
    for (uint32_t i = 0; i < p->domain_count; ++i) {
        const CsDomainDesc *d = &p->domains[i];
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

bool cs_pipeline_init(CsPipeline *pipeline) {
    if (!cs_pipeline_validate(pipeline)) return false;
    const CsPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->pool_size; ++i) pipeline->pool[i] = p->init_pool[i];
    for (uint32_t i = 0; i < p->next_state_count; ++i) pipeline->next_state[i] = 0.0f;
    pipeline->enabled = true;
    return cs_cdc_init(&pipeline->cdc);
}

void cs_pipeline_reset(CsPipeline *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0) return;
    const CsPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->pool_size; ++i) {
        if (!slot_in_list(i, p->config_slots, p->config_count)) {
            pipeline->pool[i] = p->init_pool[i];
        }
    }
    for (uint32_t i = 0; i < p->next_state_count; ++i) pipeline->next_state[i] = 0.0f;
    (void)cs_cdc_reset(&pipeline->cdc);
}

bool cs_pipeline_step(CsPipeline *pipeline, uint32_t domain, float dt, bool has_dt) {
    if (pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0) return false;
    const CsPipelinePlan *p = pipeline->plan;
    if (domain >= p->domain_count) return false;
    if (has_dt && !isfinite(dt)) {
        zero_outputs(pipeline);
        return false;
    }
    const CsDomainDesc *d = &p->domains[domain];
    if (!pipeline->enabled) {
        zero_outputs(pipeline);
        return true;
    }
    const float raw_dt = has_dt ? dt : (d->has_default_dt ? d->default_dt : 0.0f);
    const float safe_dt = fmaxf(d->min_dt, fminf(d->max_dt, raw_dt));
    if (!cs_cdc_begin_domain(&pipeline->cdc, domain)) {
        zero_outputs(pipeline);
        return false;
    }

    for (uint32_t i = 0; i < d->row_count; ++i) {
        const CsOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (cs_ops[r->op].flags & CS_OP_FLAG_DELAY) {
            const float st = pipeline->pool[p->slots[r->state_offset]];
            if (!isfinite(st)) {
                zero_outputs(pipeline);
                return false;
            }
            pipeline->pool[p->slots[r->out_offset]] = st;
        }
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const CsOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (cs_ops[r->op].flags & CS_OP_FLAG_DELAY) continue;
        for (uint32_t j = 0; j < r->in_count; ++j) {
            if (!isfinite(pipeline->pool[p->slots[r->in_offset + j]])) {
                zero_outputs(pipeline);
                return false;
            }
        }
        const CsOpContext ctx = {
            .dt = safe_dt,
            .inputs = {pipeline->pool, &p->slots[r->in_offset]},
            .parameters = {pipeline->pool, &p->slots[r->cfg_offset]},
            .state = {pipeline->pool, &p->slots[r->state_offset]},
            .outputs = {pipeline->pool, &p->slots[r->out_offset]},
            .next_state = &pipeline->next_state[r->next_offset],
        };
        cs_ops[r->op].step(&ctx);
        for (uint32_t j = 0; j < r->out_count; ++j) {
            if (!isfinite(pipeline->pool[p->slots[r->out_offset + j]])) {
                zero_outputs(pipeline);
                return false;
            }
        }
        for (uint32_t j = 0; j < r->state_count; ++j) {
            if (!isfinite(pipeline->next_state[r->next_offset + j])) {
                zero_outputs(pipeline);
                return false;
            }
        }
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const CsOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        if (cs_ops[r->op].flags & CS_OP_FLAG_DELAY) {
            const float inp = pipeline->pool[p->slots[r->in_offset]];
            if (!isfinite(inp)) {
                zero_outputs(pipeline);
                return false;
            }
            pipeline->next_state[r->next_offset] = inp;
        }
    }
    for (uint32_t i = 0; i < d->row_count; ++i) {
        const CsOpRow *r = &p->rows[p->domain_rows[d->row_offset + i]];
        for (uint32_t j = 0; j < r->state_count; ++j) {
            pipeline->pool[p->slots[r->state_offset + j]] = pipeline->next_state[r->next_offset + j];
        }
    }
    if (!cs_cdc_end_domain(&pipeline->cdc, domain)) {
        zero_outputs(pipeline);
        return false;
    }
    return true;
}

bool cs_pipeline_set_enabled(CsPipeline *pipeline, bool enabled) {
    if (pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0) return false;
    pipeline->enabled = enabled;
    if (!enabled) zero_outputs(pipeline);
    return true;
}

bool cs_pipeline_step_io(CsPipeline *pipeline, uint32_t domain,
                                    float dt, bool has_dt,
                                    const CsPortValue *inputs, uint32_t input_count,
                                    CsPortValue *outputs, uint32_t output_count) {
    if (pipeline == 0) return false;
    const CsPipelinePlan *p = pipeline->plan;
    if (p == 0 || pipeline->pool == 0 || domain >= p->domain_count ||
        (has_dt && !isfinite(dt)) ||
        (input_count != 0u && inputs == 0) || (output_count != 0u && outputs == 0)) return false;
    for (uint32_t i = 0; i < input_count; ++i) {
        if (!slot_in_list(inputs[i].slot, p->input_slots, p->input_count) ||
            !isfinite(inputs[i].value)) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (inputs[j].slot == inputs[i].slot) return false;
        }
    }
    for (uint32_t i = 0; i < output_count; ++i) {
        if (!slot_in_list(outputs[i].slot, p->output_slots, p->output_count)) return false;
    }
    for (uint32_t i = 0; i < input_count; ++i) {
        pipeline->pool[inputs[i].slot] = inputs[i].value;
    }
    if (!cs_pipeline_step(pipeline, domain, dt, has_dt)) return false;
    for (uint32_t i = 0; i < output_count; ++i) {
        if (!isfinite(pipeline->pool[outputs[i].slot])) {
            zero_outputs(pipeline);
            return false;
        }
    }
    for (uint32_t i = 0; i < output_count; ++i) {
        outputs[i].value = pipeline->pool[outputs[i].slot];
    }
    return true;
}

bool cs_pipeline_set_input(CsPipeline *pipeline, uint32_t slot, float value) {
    if (pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0 || !isfinite(value)) {
        return false;
    }
    const CsPipelinePlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->input_slots, p->input_count)) {
        return false;
    }
    pipeline->pool[slot] = value;
    return true;
}

bool cs_pipeline_get_output(const CsPipeline *pipeline, uint32_t slot, float *value) {
    if (value == 0 || pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0) {
        return false;
    }
    const CsPipelinePlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->output_slots, p->output_count)) {
        return false;
    }
    *value = pipeline->pool[slot];
    return true;
}

static float proposed_config(const CsPipeline *pipeline,
                             const CsConfigUpdate *updates, uint32_t count,
                             uint32_t slot) {
    const CsPipelinePlan *p = pipeline->plan;
    for (uint32_t i = 0; i < count; ++i) {
        if (p->config_slots[updates[i].index] == slot) return updates[i].value;
    }
    return pipeline->pool[slot];
}

static bool row_config_valid(const CsPipeline *pipeline, const CsOpRow *row,
                             const CsConfigUpdate *updates, uint32_t count) {
    const CsPipelinePlan *p = pipeline->plan;
    float cfg[CS_MAX_CONFIG_COUNT] = {0.0f};
    for (uint32_t i = 0; i < row->cfg_count; ++i) {
        cfg[i] = proposed_config(pipeline, updates, count, p->slots[row->cfg_offset + i]);
        if (!isfinite(cfg[i])) return false;
    }
    const CsOpSpec *spec = &cs_ops[row->op];
    for (uint32_t i = 0; i < spec->rule_count; ++i) {
        const CsOpRule *rule = &spec->rules[i];
        if (rule->index >= row->cfg_count ||
            (rule->kind == CS_RULE_LE_FIELD && rule->other_index >= row->cfg_count)) return false;
        const float value = cfg[rule->index];
        switch (rule->kind) {
        case CS_RULE_GE: if (!(value >= rule->bound)) return false; break;
        case CS_RULE_GT: if (!(value > rule->bound)) return false; break;
        case CS_RULE_LE: if (!(value <= rule->bound)) return false; break;
        case CS_RULE_LT: if (!(value < rule->bound)) return false; break;
        case CS_RULE_LE_FIELD: if (!(value <= cfg[rule->other_index])) return false; break;
        default: return false;
        }
    }
    return true;
}

bool cs_pipeline_apply_config(CsPipeline *pipeline,
                                         const CsConfigUpdate *updates, uint32_t count) {
    if (!cs_pipeline_validate(pipeline) || (count != 0u && updates == 0))
        return false;

    const CsPipelinePlan *p = pipeline->plan;

    for (uint32_t i = 0; i < count; ++i) {
        if (updates[i].index >= p->config_count || !isfinite(updates[i].value)) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (updates[j].index == updates[i].index) return false;
        }
    }
    for (uint32_t row = 0; row < p->row_count; ++row) {
        const CsOpRow *r = &p->rows[row];
        bool touched = false;

        for (uint32_t cfg = 0; cfg < r->cfg_count && !touched; ++cfg) {
            const uint32_t slot = p->slots[r->cfg_offset + cfg];

            for (uint32_t i = 0; i < count; ++i) {

                if (p->config_slots[updates[i].index] == slot) {
                    touched = true;
                    break;
                }
            }
        }
        if (touched && !row_config_valid(pipeline, r, updates, count))
            return false;
    }
    for (uint32_t i = 0; i < count; ++i) {
        pipeline->pool[p->config_slots[updates[i].index]] = updates[i].value;
    }
    return true;
}

bool cs_pipeline_get_config(const CsPipeline *pipeline,
                                       uint32_t index, float *value) {
    if (value == 0 || !cs_pipeline_validate(pipeline) || index >= pipeline->plan->config_count)
        return false;
    *value = pipeline->pool[pipeline->plan->config_slots[index]];

    return true;
}
