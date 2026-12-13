/* Execute one domain from a scalar instruction table.
 * Stage inputs and CDC reads, expose previous delay outputs, and evaluate
 * the selected rows. Commit node state, CDC writes, and outputs on success.
 */

#include "cs_pipeline.h"

#include <math.h>
#include <string.h>

#include "cs_time.h"

static bool within(uint32_t offset, uint32_t count, uint32_t total) {
    return offset <= total && count <= total - offset;
}

static void zero_outputs(CsExecutionSession *pipeline) {
    const CsExecutionPlan *p = pipeline->plan;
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

static void initialize_values(const CsFloatField *fields, uint32_t count) {
    for (uint32_t i = 0; i < count; ++i) {
        *fields[i].value = fields[i].initial;
    }
}

bool cs_execution_session_validate(const CsExecutionSession *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!pipeline->pool || !pipeline->pending_pool || pipeline->pool == pipeline->pending_pool ||
        (pipeline->cdc.channel_count != 0 &&
         (!pipeline->pending_channels || pipeline->pending_channels == pipeline->cdc.states)) ||
        (p->row_count != 0 && p->rows == 0) ||
        (p->row_count != 0 && p->domain_rows == 0) ||
        (p->domain_count != 0 && p->domains == 0) ||
        (p->config_count != 0 && p->config == 0) ||
        (p->node_state_count != 0 && p->node_initial_state == 0) ||
        (p->input_count != 0 && p->input_slots == 0) ||
        (p->output_count != 0 && p->output_slots == 0) ||
        (pipeline->cdc.pool != pipeline->pool || pipeline->cdc.pool_size != p->pool_size ||
         pipeline->cdc.domain_count != p->domain_count) || !cs_cdc_validate(&pipeline->cdc)) {
        return false;
    }
    for (uint32_t i = 0; i < p->config_count; ++i) {
        if (!p->config[i].value || !isfinite(p->config[i].initial) ||
            (p->config[i].nonnegative && p->config[i].initial < 0.0f)) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (p->config[j].value == p->config[i].value) return false;
        }
    }
    for (uint32_t i = 0; i < p->node_state_count; ++i) {
        if (p->node_initial_state[i].value == 0 || !isfinite(p->node_initial_state[i].initial)) return false;
    }
    for (uint32_t i = 0; i < p->input_count; ++i) {
        if (p->input_slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->output_count; ++i) {
        if (p->output_slots[i] >= p->pool_size) return false;
    }
    for (uint32_t i = 0; i < p->row_count; ++i) {
        const CsInstruction *r = &p->rows[i];
        if (!r->node || !r->node->type || r->output >= p->pool_size) return false;
        const CsNodeType *type = r->node->type;
        if (!type->step && !type->step_binary) return false;
        if (r->input_count != (type->step_binary ? 2u : 1u)) return false;
        for (uint32_t j = 0; j < r->input_count; ++j) {
            if (r->inputs[j] >= p->pool_size) return false;
        }
    }
    for (uint32_t i = 0; i < p->domain_count; ++i) {
        const CsDomainDesc *d = &p->domains[i];
        if (!within(d->row_offset, d->row_count, p->row_count) ||
            d->min_dt < 0.0f || d->min_dt > d->max_dt || !isfinite(d->min_dt) || !isfinite(d->max_dt) ||
            (d->has_default_dt && (!isfinite(d->default_dt) || d->default_dt < d->min_dt ||
                                   d->default_dt > d->max_dt))) {
            return false;
        }
        for (uint32_t j = 0; j < d->row_count; ++j) {
            if (p->domain_rows[d->row_offset + j] >= p->row_count) return false;
        }
    }
    return true;
}

static bool reset_state(CsExecutionSession *pipeline) {
    const CsExecutionPlan *p = pipeline->plan;
    if (!cs_cdc_reset(&pipeline->cdc)) return false;
    for (uint32_t i = 0; i < p->pool_size; ++i) pipeline->pool[i] = NAN;
    initialize_values(p->node_initial_state, p->node_state_count);
    pipeline->tick = 0;
    pipeline->fault = (CsTickFault){0};
    return true;
}

bool cs_execution_session_init(CsExecutionSession *pipeline) {
    if (!cs_execution_session_validate(pipeline)) return false;
    const CsExecutionPlan *p = pipeline->plan;
    initialize_values(p->config, p->config_count);
    pipeline->enabled = reset_state(pipeline);
    return pipeline->enabled;
}

void cs_execution_session_reset(CsExecutionSession *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0 ||
        (pipeline->plan->pool_size != 0 && pipeline->pool == 0)) return;
    (void)reset_state(pipeline);
}

static bool fail(CsExecutionSession *session, CsTickStatus status, const char *node, uint32_t slot) {
    const CsExecutionPlan *plan = session->plan;
    session->fault.status = status;
    session->fault.node = node;
    session->fault.signal = plan->signal_names && slot < plan->pool_size ? plan->signal_names[slot] : NULL;
    return false;
}

static bool evaluate(CsExecutionSession *session, const CsInstruction *instruction, float dt) {
    float *pool = session->pending_pool;
    const float left = pool[instruction->inputs[0]];
    if (!isfinite(left))
        return fail(session, CS_TICK_INVALID_INPUT, instruction->path, instruction->inputs[0]);

    CsNode *node = instruction->node;
    const CsNodeType *type = node->type;
    float value;
    if (instruction->input_count == 2) {
        const float right = pool[instruction->inputs[1]];
        if (!isfinite(right))
            return fail(session, CS_TICK_INVALID_INPUT, instruction->path, instruction->inputs[1]);
        value = type->step_binary(node, left, right, dt);
    } else {
        value = type->step(node, left, dt);
    }
    if (!isfinite(value))
        return fail(session, CS_TICK_INVALID_OUTPUT, instruction->path, instruction->output);
    pool[instruction->output] = value;
    return true;
}

static bool validate_ports(const CsExecutionPlan *plan, const CsPortValue *inputs, uint32_t input_count,
                           const CsPortValue *outputs, uint32_t output_count) {
    if ((input_count && !inputs) || (output_count && !outputs)) return false;
    for (uint32_t i = 0; i < input_count; ++i) {
        if (!slot_in_list(inputs[i].slot, plan->input_slots, plan->input_count) ||
            !isfinite(inputs[i].value)) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (inputs[j].slot == inputs[i].slot) return false;
        }
    }
    for (uint32_t i = 0; i < output_count; ++i) {
        if (!slot_in_list(outputs[i].slot, plan->output_slots, plan->output_count)) return false;
    }
    return true;
}

bool cs_execution_session_step(CsExecutionSession *session, uint32_t domain, float dt, bool has_dt,
                               const CsPortValue *inputs, uint32_t input_count,
                               CsPortValue *outputs, uint32_t output_count) {
    if (!session || !session->plan || !session->pool || !session->pending_pool) return false;
    const CsExecutionPlan *plan = session->plan;
    session->fault = (CsTickFault){0};
    if (domain >= plan->domain_count)
        return fail(session, CS_TICK_INVALID_DOMAIN, NULL, UINT32_MAX);
    const CsDomainDesc *clock = &plan->domains[domain];
    session->fault.domain = clock->name;
    if (clock->boundary_only) return fail(session, CS_TICK_INVALID_DOMAIN, NULL, UINT32_MAX);
    if (!validate_ports(plan, inputs, input_count, outputs, output_count))
        return fail(session, CS_TICK_INVALID_IO, NULL, UINT32_MAX);
    if (!cs_resolve_dt(has_dt ? dt : (clock->has_default_dt ? clock->default_dt : 0.0f),
                       clock->min_dt, clock->max_dt, &dt))
        return fail(session, CS_TICK_INVALID_DT, NULL, UINT32_MAX);
    if (!session->enabled) {
        for (uint32_t i = 0; i < output_count; ++i) outputs[i].value = 0.0f;
        return true;
    }

    const size_t pool_bytes = plan->pool_size * sizeof *session->pool;
    float *pool = session->pending_pool;
    memcpy(pool, session->pool, pool_bytes);
    for (uint32_t i = 0; i < input_count; ++i) pool[inputs[i].slot] = inputs[i].value;

    CsCdcRuntime pending = session->cdc;
    pending.pool = pool;
    const size_t channel_bytes = pending.channel_count * sizeof *pending.states;
    if (channel_bytes) {
        pending.states = session->pending_channels;
        memcpy(pending.states, session->cdc.states, channel_bytes);
    }
    if (!cs_cdc_begin_domain(&pending, domain)) return false;

    for (uint32_t i = 0; i < clock->row_count; ++i) {
        const CsInstruction *row = &plan->rows[plan->domain_rows[clock->row_offset + i]];
        const CsNodeType *type = row->node->type;
        if (type->previous_output) {
            const float previous = type->previous_output(row->node);
            if (!isfinite(previous)) return fail(session, CS_TICK_INVALID_OUTPUT, row->path, row->output);
            pool[row->output] = previous;
        }
    }
    for (uint32_t i = 0; i < clock->row_count; ++i) {
        const CsInstruction *row = &plan->rows[plan->domain_rows[clock->row_offset + i]];
        if (!evaluate(session, row, dt)) return false;
    }
    for (uint32_t i = 0; i < output_count; ++i) {
        if (!isfinite(pool[outputs[i].slot]))
            return fail(session, CS_TICK_INVALID_OUTPUT, NULL, outputs[i].slot);
    }

    for (uint32_t i = 0; i < pending.channel_count; ++i) {
        const CsCdcDesc *channel = &pending.descs[i];
        if (channel->producer_domain == domain && !isfinite(pool[channel->src_slot]))
            return fail(session, CS_TICK_INVALID_OUTPUT, NULL, channel->src_slot);
    }

    /* FIFO storage is shared: begin only reads it, and end runs after all checks. */
    if (!cs_cdc_end_domain(&pending, domain)) return false;
    for (uint32_t i = 0; i < clock->row_count; ++i) {
        CsNode *node = plan->rows[plan->domain_rows[clock->row_offset + i]].node;
        if (node->type->commit) node->type->commit(node);
    }
    memcpy(session->pool, pool, pool_bytes);
    if (channel_bytes) memcpy(session->cdc.states, pending.states, channel_bytes);
    ++session->tick;
    for (uint32_t i = 0; i < output_count; ++i) outputs[i].value = pool[outputs[i].slot];
    return true;
}

bool cs_execution_session_set_enabled(CsExecutionSession *session, bool enabled) {
    if (!session || !session->plan || !session->pool) return false;
    session->enabled = enabled;
    if (!enabled) zero_outputs(session);
    return true;
}

bool cs_execution_session_read_signal(const CsExecutionSession *session, const char *name, float *value) {
    if (!session || !session->plan || !session->pool || !name || !value) return false;
    const CsExecutionPlan *plan = session->plan;
    if (!plan->signal_names) return false;
    for (uint32_t slot = 0; slot < plan->pool_size; ++slot) {
        if (strcmp(name, plan->signal_names[slot]) == 0 && isfinite(session->pool[slot])) {
            *value = session->pool[slot];
            return true;
        }
    }
    return false;
}

bool cs_execution_session_set_input(CsExecutionSession *pipeline, uint32_t slot, float value) {
    if (pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0 || !isfinite(value)) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->input_slots, p->input_count)) {
        return false;
    }
    pipeline->pool[slot] = value;
    return true;
}

bool cs_execution_session_get_output(const CsExecutionSession *pipeline, uint32_t slot, float *value) {
    if (value == 0 || pipeline == 0 || pipeline->plan == 0 || pipeline->pool == 0) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->output_slots, p->output_count)) {
        return false;
    }
    if (!isfinite(pipeline->pool[slot])) return false;
    *value = pipeline->pool[slot];
    return true;
}

bool cs_execution_session_apply_config(CsExecutionSession *pipeline,
                                         const CsConfigUpdate *updates, uint32_t count) {
    if (!cs_execution_session_validate(pipeline) || (count != 0u && updates == 0))
        return false;

    const CsExecutionPlan *p = pipeline->plan;

    for (uint32_t i = 0; i < count; ++i) {
        const CsConfigUpdate update = updates[i];
        if (update.index >= p->config_count || !isfinite(update.value) ||
            (p->config[update.index].nonnegative && update.value < 0.0f)) return false;
        for (uint32_t j = 0; j < i; ++j) {
            if (updates[j].index == updates[i].index) return false;
        }
    }
    for (uint32_t i = 0; i < count; ++i) {
        *p->config[updates[i].index].value = updates[i].value;
    }
    return true;
}

bool cs_execution_session_get_config(const CsExecutionSession *pipeline,
                                       uint32_t index, float *value) {
    if (value == 0 || !cs_execution_session_validate(pipeline) || index >= pipeline->plan->config_count)
        return false;
    *value = *pipeline->plan->config[index].value;

    return true;
}
