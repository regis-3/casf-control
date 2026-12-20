/* Execute one domain from a scalar instruction table.
 * The executor publishes node state, CDC writes, and outputs on success.
 */

#include "cs_execution.h"

#include "cs_expression.h"

#include <math.h>
#include <string.h>

void cs_execution_runtime_capabilities(CsRuntimeCapabilities *capabilities)
{
    if (!capabilities) return;
    *capabilities = (CsRuntimeCapabilities){
        .csn_version = CS_CSN_VERSION,
        .c_artifact_version = CS_C_ARTIFACT_VERSION,
        .max_node_inputs = CS_MAX_NODE_INPUTS,
        .max_expression_instructions = CS_EXPRESSION_MAX_INSTRUCTIONS,
        .max_expression_stack = CS_EXPRESSION_MAX_STACK,
        .supports_runtime_table = true,
        .supports_expression = true,
    };
}

static bool cs_resolve_dt(float dt, float minimum, float maximum, float *resolved) {
    if (!isfinite(dt) || dt < 0.0f) return false;
    *resolved = fmaxf(minimum, fminf(maximum, dt));
    return true;
}

static bool within(uint32_t offset, uint32_t count, uint32_t total) {
    return offset <= total && count <= total - offset;
}

static bool instruction_input_slot(const CsExecutionPlan *plan,
                                   const CsInstruction *instruction,
                                   uint32_t index, uint32_t *slot) {
    if (!plan || !instruction || !slot || index >= instruction->input_count ||
        !within(instruction->input_offset, instruction->input_count,
                plan->instruction_input_count) || !plan->instruction_inputs)
        return false;
    *slot = plan->instruction_inputs[instruction->input_offset + index];
    return true;
}

static CsValue zero_value(CsValueType type) {
    return (CsValue){.type = type, .as.structure.bytes = {0}};
}

static bool scalar_backend(const CsExecutionSession *session) {
    return session && session->scalar_pool && session->pending_scalar_pool;
}

static bool storage_ready(const CsExecutionSession *session) {
    if (!session) return false;
    const bool value_backend = session->pool && session->pending_pool;
    const bool scalar = scalar_backend(session);
    return value_backend != scalar;
}

static bool storage_get(const CsExecutionSession *session, bool pending,
                        uint32_t slot, CsValue *value) {
    if (!session || !session->plan || !value || slot >= session->plan->pool_size) return false;
    if (scalar_backend(session)) {
        const CsScalarStorage *storage = pending ? session->pending_scalar_pool : session->scalar_pool;
        return cs_scalar_storage_get(storage, slot, session->plan->slot_types[slot], value);
    }
    const CsValue *pool = pending ? session->pending_pool : session->pool;
    if (!pool) return false;
    *value = pool[slot];
    return true;
}

static bool storage_set(const CsExecutionSession *session, bool pending,
                        uint32_t slot, CsValue value) {
    if (!session || !session->plan || slot >= session->plan->pool_size) return false;
    if (scalar_backend(session)) {
        CsScalarStorage *storage = pending ? session->pending_scalar_pool : session->scalar_pool;
        return cs_scalar_storage_set(storage, slot, value);
    }
    CsValue *pool = pending ? session->pending_pool : session->pool;
    if (!pool) return false;
    pool[slot] = value;
    return true;
}

static void storage_zero(const CsExecutionSession *session, bool pending) {
    if (scalar_backend(session)) {
        cs_scalar_storage_zero(pending ? session->pending_scalar_pool : session->scalar_pool);
    } else if (session) {
        CsValue *pool = pending ? session->pending_pool : session->pool;
        if (pool) {
            for (uint32_t i = 0; i < session->plan->pool_size; ++i) pool[i] = (CsValue){0};
        }
    }
}

static bool storage_copy(const CsExecutionSession *session) {
    if (scalar_backend(session)) {
        return cs_scalar_storage_copy(session->pending_scalar_pool, session->scalar_pool);
    }
    if (!session || !session->pool || !session->pending_pool) return false;
    memcpy(session->pending_pool, session->pool,
           session->plan->pool_size * sizeof *session->pool);
    return true;
}

static void zero_outputs(CsExecutionSession *pipeline) {
    const CsExecutionPlan *p = pipeline->plan;
    for (uint32_t i = 0; i < p->output_count; ++i) {
        const uint32_t slot = p->output_slots[i];
        (void)storage_set(pipeline, false, slot, zero_value(p->slot_types[slot]));
    }
}

static bool slot_in_list(uint32_t slot, const uint32_t *list, uint32_t count) {
    for (uint32_t i = 0; i < count; ++i) {
        if (list[i] == slot) return true;
    }
    return false;
}

static bool buffered_input(const CsCdcDesc *channel, uint32_t slot) {
    return channel->from_domain == CS_EXTERNAL_DOMAIN && channel->src_slot == slot;
}

static void initialize_values(const CsFloatField *fields, uint32_t count) {
    for (uint32_t i = 0; i < count; ++i) {
        *fields[i].value = fields[i].initial;
    }
}

typedef enum {
    ADVANCE_CHANNELS, READ_CHANNELS, READ_DELAYS, RUN_NODES, WRITE_CHANNELS, END_TICK
} TickPhase;

typedef struct {
    TickPhase phase;
    uint32_t index;
} TickCursor;

/* .csn carries node rows and channel bindings. Expand those into the same
 * operations as the explicit generated table, without extra caller storage. */
static bool next_bound_row(const CsExecutionSession *session, uint32_t domain,
                           TickCursor *cursor, CsTickRow *row) {
    const CsExecutionPlan *plan = session->plan;
    const CsDomainDesc *clock = &plan->domains[domain];
    while (cursor->phase != END_TICK) {
        if (cursor->phase == READ_DELAYS || cursor->phase == RUN_NODES) {
            while (cursor->index < clock->row_count) {
                const uint32_t index = plan->domain_rows[clock->row_offset + cursor->index++];
                const bool delay = plan->rows[index].node->type->previous_output != NULL;
                if (cursor->phase == READ_DELAYS) {
                    if (!delay) continue;
                    *row = (CsTickRow){CS_TICK_ROW_DELAY_READ, index};
                } else {
                    *row = (CsTickRow){delay ? CS_TICK_ROW_DELAY_STORE : CS_TICK_ROW_NODE, index};
                }
                return true;
            }
        } else {
            while (cursor->index < session->cdc.channel_count) {
                const uint32_t index = cursor->index++;
                const CsCdcDesc *channel = &session->cdc.descs[index];
                if (cursor->phase == ADVANCE_CHANNELS && channel->from_domain == domain &&
                    channel->mode == CS_CDC_UNIT_DELAY) {
                    *row = (CsTickRow){CS_TICK_ROW_CDC_ADVANCE, index};
                    return true;
                }
                if (cursor->phase == READ_CHANNELS && channel->to_domain == domain) {
                    *row = (CsTickRow){CS_TICK_ROW_CDC_READ, index};
                    return true;
                }
                if (cursor->phase == WRITE_CHANNELS && channel->from_domain == domain) {
                    *row = (CsTickRow){CS_TICK_ROW_CDC_WRITE, index};
                    return true;
                }
            }
        }
        ++cursor->phase;
        cursor->index = 0;
    }
    return false;
}

static bool next_tick_row(const CsExecutionSession *session, uint32_t domain,
                          TickCursor *cursor, CsTickRow *row) {
    const CsDomainDesc *clock = &session->plan->domains[domain];
    if (!clock->tick_rows) return next_bound_row(session, domain, cursor, row);
    if (cursor->index >= clock->tick_row_count) return false;
    *row = clock->tick_rows[cursor->index++];
    return true;
}

static bool valid_tick_rows(const CsExecutionSession *session, uint32_t domain) {
    const CsDomainDesc *clock = &session->plan->domains[domain];
    if (!clock->tick_rows) return clock->tick_row_count == 0;
    TickCursor cursor = {0};
    CsTickRow expected;
    for (uint32_t i = 0; i < clock->tick_row_count; ++i) {
        const CsTickRow *row = &clock->tick_rows[i];
        if (!next_bound_row(session, domain, &cursor, &expected) ||
            row->kind != expected.kind || row->index != expected.index) return false;
    }
    return !next_bound_row(session, domain, &cursor, &expected);
}

bool cs_execution_session_validate(const CsExecutionSession *pipeline) {
    if (pipeline == 0 || pipeline->plan == 0) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!storage_ready(pipeline) ||
        (pipeline->cdc.channel_count != 0 &&
         (!pipeline->pending_channels || pipeline->pending_channels == pipeline->cdc.states)) ||
        (p->row_count != 0 && p->rows == 0) ||
        (p->row_count != 0 && !p->instruction_inputs) ||
        (p->row_count != 0 && p->domain_rows == 0) ||
        (p->domain_count != 0 && p->domains == 0) ||
        (p->config_count != 0 && p->config == 0) ||
        (p->node_state_count != 0 && p->node_initial_state == 0) ||
        (p->input_count != 0 && p->input_slots == 0) ||
        (p->output_count != 0 && p->output_slots == 0) ||
        (p->pool_size != 0 && !p->slot_types) || pipeline->cdc.slot_types != p->slot_types ||
        (pipeline->cdc.channel_count != 0 &&
         (pipeline->cdc.pool != pipeline->pool || pipeline->cdc.pool_size != p->pool_size)) ||
        pipeline->cdc.domain_count != p->domain_count ||
        (scalar_backend(pipeline) && pipeline->cdc.channel_count != 0) ||
        !cs_cdc_validate(&pipeline->cdc)) {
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
    for (uint32_t i = 0; i < pipeline->cdc.channel_count; ++i) {
        const CsCdcDesc *channel = &pipeline->cdc.descs[i];
        if (channel->from_domain == CS_EXTERNAL_DOMAIN &&
            !slot_in_list(channel->src_slot, p->input_slots, p->input_count)) return false;
    }
    for (uint32_t i = 0; i < p->pool_size; ++i) {
        if (!cs_value_wire_size(p->slot_types[i])) return false;
    }
    for (uint32_t i = 0; i < p->row_count; ++i) {
        const CsInstruction *r = &p->rows[i];
        if (!r->node || !r->node->type || r->output >= p->pool_size) return false;
        const CsNodeType *type = r->node->type;
        const bool has_state_size = type->state_size != NULL;
        const bool has_state_save = type->state_save != NULL;
        const bool has_state_load = type->state_load != NULL;
        if (has_state_size != has_state_save || has_state_size != has_state_load) return false;
        if (!type->step || r->input_count > CS_MAX_NODE_INPUTS ||
            !within(r->input_offset, r->input_count, p->instruction_input_count) ||
            r->input_count != type->input_count) return false;
        const CsValueType output_type = p->slot_types[r->output];
        if (type->sample_type != CS_VALUE_EMPTY && output_type != type->sample_type) return false;
        if (type->output_type != CS_VALUE_EMPTY && output_type != type->output_type) return false;
        for (uint32_t j = 0; j < r->input_count; ++j) {
            uint32_t slot;
            if (!instruction_input_slot(p, r, j, &slot) || slot >= p->pool_size) return false;
            const CsValueType expected = type->input_types ? type->input_types[j] :
                (type->sample_type != CS_VALUE_EMPTY ? type->sample_type :
                 (type->output_type == CS_VALUE_EMPTY ? output_type : CS_VALUE_EMPTY));
            if (expected != CS_VALUE_EMPTY && p->slot_types[slot] != expected) return false;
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
        if (!valid_tick_rows(pipeline, i)) return false;
    }
    return true;
}

static bool cs_node_oid_equal(const CsNodeOid *left, const CsNodeOid *right) {
    if (!left || !right || left->component_count == 0 ||
        left->component_count != right->component_count ||
        left->component_count > CS_NODE_OID_MAX_COMPONENTS) return false;
    return memcmp(left->components, right->components,
                  (size_t)left->component_count * sizeof(left->components[0])) == 0;
}

bool cs_execution_session_find_node(const CsExecutionSession *session, const CsNodeOid *oid,
                                    CsNode **node, const char **path) {
    if (!session || !session->plan || !oid || !node || !session->plan->node_oids) return false;
    const CsExecutionPlan *plan = session->plan;
    const uint32_t count = plan->node_oid_count < plan->row_count ? plan->node_oid_count : plan->row_count;
    for (uint32_t index = 0; index < count; ++index) {
        if (!cs_node_oid_equal(&plan->node_oids[index], oid)) continue;
        if (!plan->rows[index].node) return false;
        *node = plan->rows[index].node;
        if (path) *path = plan->node_oids[index].path;
        return true;
    }
    return false;
}

uint32_t cs_execution_session_node_count(const CsExecutionSession *session) {
    if (!session || !session->plan || !session->plan->rows) return 0u;
    return session->plan->row_count;
}

bool cs_execution_session_node_info(const CsExecutionSession *session, uint32_t index,
                                    CsExecutionNodeInfo *info) {
    if (!session || !session->plan || !info || index >= session->plan->row_count) return false;
    const CsExecutionPlan *plan = session->plan;
    const CsInstruction *row = &plan->rows[index];
    info->path = row->path;
    info->type_name = plan->node_type_names ? plan->node_type_names[index] : NULL;
    info->node = row->node;
    info->oid = (plan->node_oids && index < plan->node_oid_count) ? plan->node_oids[index] : (CsNodeOid){0};
    info->instruction = index;
    info->domain = UINT32_MAX;
    info->input_count = row->input_count;
    info->output = row->output;
    for (uint32_t domain = 0; domain < plan->domain_count; ++domain) {
        const CsDomainDesc *descriptor = &plan->domains[domain];
        if (index >= descriptor->row_offset && index < descriptor->row_offset + descriptor->row_count) {
            info->domain = domain;
            break;
        }
    }
    return row->node != NULL && row->path != NULL;
}

static bool reset_state(CsExecutionSession *pipeline) {
    const CsExecutionPlan *p = pipeline->plan;
    if (!cs_cdc_reset(&pipeline->cdc)) return false;
    storage_zero(pipeline, false);
    storage_zero(pipeline, true);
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
        !storage_ready(pipeline)) return;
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
    CsNode *node = instruction->node;
    const CsNodeType *type = node->type;
    CsValue inputs[CS_MAX_NODE_INPUTS];
    for (uint32_t i = 0; i < instruction->input_count; ++i) {
        uint32_t slot;
        if (!instruction_input_slot(session->plan, instruction, i, &slot))
            return fail(session, CS_TICK_INVALID_INPUT, instruction->path, 0u);
        if (!storage_get(session, true, slot, &inputs[i]))
            return fail(session, CS_TICK_INVALID_INPUT, instruction->path, slot);
        if (!cs_value_valid(inputs[i], session->plan->slot_types[slot]))
            return fail(session, CS_TICK_INVALID_INPUT, instruction->path, slot);
    }
    const CsValue value = type->step(node, inputs, dt);
    if (!cs_value_valid(value, session->plan->slot_types[instruction->output]))
        return fail(session, CS_TICK_INVALID_OUTPUT, instruction->path, instruction->output);
    return storage_set(session, true, instruction->output, value);
}

static bool execute_row(CsExecutionSession *session, CsCdcRuntime *pending, CsTickRow row, float dt) {
    switch (row.kind) {
        case CS_TICK_ROW_CDC_ADVANCE:
            cs_cdc_advance(pending, row.index);
            return true;
        case CS_TICK_ROW_CDC_READ:
            cs_cdc_read(pending, row.index);
            return true;
        case CS_TICK_ROW_DELAY_READ: {
            const CsInstruction *node = &session->plan->rows[row.index];
            const CsValue sample = node->node->type->previous_output(node->node);
            if (!cs_value_valid(sample, session->plan->slot_types[node->output]))
                return fail(session, CS_TICK_INVALID_OUTPUT, node->path, node->output);
            return storage_set(session, true, node->output, sample);
        }
        case CS_TICK_ROW_NODE:
        case CS_TICK_ROW_DELAY_STORE:
            return evaluate(session, &session->plan->rows[row.index], dt);
        case CS_TICK_ROW_CDC_WRITE:
            break; /* The executor publishes these rows after validation. */
    }
    return false;
}

static bool validate_ports(const CsExecutionSession *session, const CsPortValue *inputs, uint32_t input_count,
                           const CsPortValue *outputs, uint32_t output_count) {
    const CsExecutionPlan *plan = session->plan;
    if ((input_count && !inputs) || (output_count && !outputs)) return false;
    for (uint32_t i = 0; i < input_count; ++i) {
        const uint32_t slot = inputs[i].slot;
        if (!slot_in_list(slot, plan->input_slots, plan->input_count) ||
            !cs_value_valid(inputs[i].value, plan->slot_types[slot])) return false;
        for (uint32_t j = 0; j < session->cdc.channel_count; ++j) {
            if (buffered_input(&session->cdc.descs[j], slot)) return false;
        }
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
    if (!session || !session->plan || !storage_ready(session)) return false;
    const CsExecutionPlan *plan = session->plan;
    session->fault = (CsTickFault){0};
    if (domain >= plan->domain_count)
        return fail(session, CS_TICK_INVALID_DOMAIN, NULL, UINT32_MAX);
    const CsDomainDesc *clock = &plan->domains[domain];
    session->fault.domain = clock->name;
    if (clock->boundary_only) return fail(session, CS_TICK_INVALID_DOMAIN, NULL, UINT32_MAX);
    if (!validate_ports(session, inputs, input_count, outputs, output_count))
        return fail(session, CS_TICK_INVALID_IO, NULL, UINT32_MAX);
    if (!cs_resolve_dt(has_dt ? dt : (clock->has_default_dt ? clock->default_dt : 0.0f),
                       clock->min_dt, clock->max_dt, &dt))
        return fail(session, CS_TICK_INVALID_DT, NULL, UINT32_MAX);
    if (!session->enabled) {
        for (uint32_t i = 0; i < output_count; ++i)
            outputs[i].value = zero_value(plan->slot_types[outputs[i].slot]);
        return true;
    }

    if (!storage_copy(session)) return false;
    for (uint32_t i = 0; i < input_count; ++i) {
        if (!storage_set(session, true, inputs[i].slot, inputs[i].value)) return false;
    }

    CsCdcRuntime pending = session->cdc;
    pending.pool = session->scalar_pool ? NULL : session->pending_pool;
    const size_t channel_bytes = pending.channel_count * sizeof *pending.states;
    if (channel_bytes) {
        pending.states = session->pending_channels;
        memcpy(pending.states, session->cdc.states, channel_bytes);
    }
    TickCursor cursor = {0};
    CsTickRow row = {0};
    bool has_row = next_tick_row(session, domain, &cursor, &row);
    while (has_row && row.kind != CS_TICK_ROW_CDC_WRITE) {
        if (!execute_row(session, &pending, row, dt)) return false;
        if (session->event_listener != NULL &&
            (row.kind == CS_TICK_ROW_NODE || row.kind == CS_TICK_ROW_DELAY_STORE)) {
            const CsInstruction *instruction = &plan->rows[row.index];
            CsValue output = {0};
            if (!storage_get(session, true, instruction->output, &output))
                return fail(session, CS_TICK_INVALID_OUTPUT, instruction->path, instruction->output);
            const CsExecutionEvent event = {
                .kind = CS_EXECUTION_EVENT_NODE_STEP,
                .tick = session->tick + 1u,
                .domain = domain,
                .instruction = row.index,
                .dt = dt,
                .output = output,
            };
            session->event_listener(&event, session->event_listener_context);
        }
        has_row = next_tick_row(session, domain, &cursor, &row);
    }
    for (uint32_t i = 0; i < output_count; ++i) {
        const uint32_t slot = outputs[i].slot;
        CsValue value;
        if (!storage_get(session, true, slot, &value) ||
            !cs_value_valid(value, plan->slot_types[slot]))
            return fail(session, CS_TICK_INVALID_OUTPUT, NULL, outputs[i].slot);
    }

    /* Validate all writes before touching the shared FIFO storage. */
    TickCursor writes = cursor;
    CsTickRow first_write = row;
    for (bool has_write = has_row; has_write; has_write = next_tick_row(session, domain, &cursor, &row)) {
        const uint32_t slot = pending.descs[row.index].src_slot;
        CsValue value;
        if (!storage_get(session, true, slot, &value) ||
            !cs_value_valid(value, plan->slot_types[slot]))
            return fail(session, CS_TICK_INVALID_OUTPUT, NULL, slot);
    }
    row = first_write;
    for (bool has_write = has_row; has_write; has_write = next_tick_row(session, domain, &writes, &row))
        cs_cdc_write(&pending, row.index);
    for (uint32_t i = 0; i < clock->row_count; ++i) {
        CsNode *node = plan->rows[plan->domain_rows[clock->row_offset + i]].node;
        if (node->type->commit) node->type->commit(node);
    }
    if (scalar_backend(session)) {
        if (!cs_scalar_storage_copy(session->scalar_pool, session->pending_scalar_pool)) return false;
    } else {
        const size_t pool_bytes = plan->pool_size * sizeof *session->pool;
        memcpy(session->pool, session->pending_pool, pool_bytes);
    }
    if (channel_bytes) memcpy(session->cdc.states, pending.states, channel_bytes);
    ++session->tick;
    for (uint32_t i = 0; i < output_count; ++i) {
        if (!storage_get(session, false, outputs[i].slot, &outputs[i].value)) return false;
    }
    return true;
}

bool cs_execution_session_set_enabled(CsExecutionSession *session, bool enabled) {
    if (!session || !session->plan || !storage_ready(session)) return false;
    session->enabled = enabled;
    if (!enabled) zero_outputs(session);
    return true;
}

bool cs_execution_session_read_signal(const CsExecutionSession *session, const char *name, float *value) {
    CsValue sample;
    if (!value || !cs_execution_session_read_value(session, name, &sample) || sample.type != CS_VALUE_F32)
        return false;
    *value = sample.as.scalar.f32;
    return true;
}

bool cs_execution_session_read_value(const CsExecutionSession *session, const char *name, CsValue *value) {
    if (!session || !session->plan || !storage_ready(session) || !name || !value) return false;
    const CsExecutionPlan *plan = session->plan;
    if (!plan->signal_names) return false;
    for (uint32_t slot = 0; slot < plan->pool_size; ++slot) {
        if (strcmp(name, plan->signal_names[slot]) == 0 &&
            storage_get(session, false, slot, value) &&
            cs_value_valid(*value, plan->slot_types[slot])) {
            return true;
        }
    }
    return false;
}

bool cs_execution_session_read_channel(const CsExecutionSession *session, const char *link_id, CsCdcState *state) {
    if (!session || !link_id || !state || !session->cdc.descs || !session->cdc.states) return false;
    for (uint32_t i = 0; i < session->cdc.channel_count; ++i) {
        const char *id = session->cdc.descs[i].link_id;
        if (id && strcmp(id, link_id) == 0) {
            *state = session->cdc.states[i];
            return true;
        }
    }
    return false;
}

bool cs_execution_session_set_input(CsExecutionSession *pipeline, uint32_t slot, CsValue value) {
    if (pipeline == 0 || pipeline->plan == 0 || !storage_ready(pipeline)) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->input_slots, p->input_count) || !cs_value_valid(value, p->slot_types[slot])) {
        return false;
    }
    if (!storage_set(pipeline, false, slot, value)) return false;
    for (uint32_t i = 0; i < pipeline->cdc.channel_count; ++i) {
        if (buffered_input(&pipeline->cdc.descs[i], slot)) cs_cdc_write(&pipeline->cdc, i);
    }
    return true;
}

bool cs_execution_session_get_output(const CsExecutionSession *pipeline, uint32_t slot, CsValue *value) {
    if (value == 0 || pipeline == 0 || pipeline->plan == 0 || !storage_ready(pipeline)) {
        return false;
    }
    const CsExecutionPlan *p = pipeline->plan;
    if (!slot_in_list(slot, p->output_slots, p->output_count)) {
        return false;
    }
    if (!storage_get(pipeline, false, slot, value) ||
        !cs_value_valid(*value, p->slot_types[slot])) return false;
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

uint32_t cs_execution_session_signal_count(const CsExecutionSession *session) {
    return cs_execution_session_validate(session) ? session->plan->pool_size : 0u;
}

bool cs_execution_session_signal_info(const CsExecutionSession *session, uint32_t index,
                                     const char **name, CsValueType *type) {
    if (!cs_execution_session_validate(session) || !name || !type || index >= session->plan->pool_size ||
        !session->plan->signal_names) return false;
    *name = session->plan->signal_names[index];
    *type = session->plan->slot_types[index];
    return *name != NULL;
}

uint32_t cs_execution_session_config_count(const CsExecutionSession *session) {
    return cs_execution_session_validate(session) ? session->plan->config_count : 0u;
}

bool cs_execution_session_config_info(const CsExecutionSession *session, uint32_t index,
                                     const char **name, float *value, bool *nonnegative) {
    if (!cs_execution_session_validate(session) || !name || !value || !nonnegative ||
        index >= session->plan->config_count || !session->plan->config[index].name) return false;
    *name = session->plan->config[index].name;
    *value = *session->plan->config[index].value;
    *nonnegative = session->plan->config[index].nonnegative;
    return true;
}
