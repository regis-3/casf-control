/* Bind a typed .csn execution table to static storage.
 * Decode domain spans, ports, channels, and instructions, then check wiring
 * and initialize node targets for the executor.
 */

#include "cs_node_schema.h"
#include "cs_operators.h"
#include "cs_schema_wire.h"

#include <math.h>

typedef struct { const char *name; float *value; } Field;

static bool read_fields(CsArray values, const Field *fields, size_t field_count) {
    uint32_t seen = 0;
    while (values.count) {
        const char *name = cs_wire_name(&values);
        float value;
        if (!name || !cs_wire_f32(&values, &value) || !isfinite(value)) return false;
        size_t field = 0;
        while (field < field_count && strcmp(name, fields[field].name) != 0) ++field;
        if (field == field_count) return false;
        const uint32_t bit = UINT32_C(1) << field;
        if (seen & bit) return false;
        seen |= bit;

        *fields[field].value = value;
    }
    return true;
}

static bool pid_init(CsNode *node, const CsNodeConfig *config) {
    CsPid pid = {.params = {.kp = 1.0f, .i_limit = 1e9f}};
    const Field parameters[] = {
        {"kp", &pid.params.kp}, {"ki", &pid.params.ki}, {"kd", &pid.params.kd},
        {"i_limit", &pid.params.i_limit}, {"d_tau", &pid.params.d_tau},
    };
    const Field state[] = {
        {"integral", &pid.state.integral}, {"previous_error", &pid.state.previous_error},
        {"derivative", &pid.state.derivative},
    };
    if (!read_fields(config->params, parameters, sizeof parameters / sizeof parameters[0]) ||
        !read_fields(config->initial_state, state, sizeof state / sizeof state[0]) ||
        pid.params.i_limit < 0.0f || pid.params.d_tau < 0.0f) return false;
    if (node) *(CsPid *)node = pid;
    return true;
}

static bool pi_init(CsNode *node, const CsNodeConfig *config) {
    CsPi pi = {.params = {.kp = 1.0f, .i_limit = 1e9f}};
    const Field parameters[] = {
        {"kp", &pi.params.kp}, {"ki", &pi.params.ki}, {"i_limit", &pi.params.i_limit},
    };
    const Field state[] = {{"integral", &pi.state.integral}};
    if (!read_fields(config->params, parameters, sizeof parameters / sizeof parameters[0]) ||
        !read_fields(config->initial_state, state, 1) || pi.params.i_limit < 0.0f) return false;
    if (node) *(CsPi *)node = pi;
    return true;
}

static bool pd_init(CsNode *node, const CsNodeConfig *config) {
    CsPd pd = {.params = {.kp = 1.0f}};
    const Field parameters[] = {{"kp", &pd.params.kp}, {"kd", &pd.params.kd}};
    if (config->initial_state.count ||
        !read_fields(config->params, parameters, sizeof parameters / sizeof parameters[0])) return false;
    if (node) *(CsPd *)node = pd;
    return true;
}

static bool gain_init(CsNode *node, const CsNodeConfig *config) {
    CsGain gain = {.k = 1.0f};
    const Field parameter = {"k", &gain.k};
    if (config->initial_state.count || !read_fields(config->params, &parameter, 1)) return false;
    if (node) *(CsGain *)node = gain;
    return true;
}

static bool constant_init(CsNode *node, const CsNodeConfig *config) {
    CsConstant constant = {0};
    const Field value = {"value", &constant.value};
    if (config->initial_state.count || !read_fields(config->params, &value, 1)) return false;
    if (node) *(CsConstant *)node = constant;
    return true;
}

static float *constant_parameter(CsNode *node, const char *name) {
    return !strcmp(name, "value") ? &((CsConstant *)node)->value : NULL;
}

static bool constant_has_parameter(const char *name) { return !strcmp(name, "value"); }

static bool stateless_init(CsNode *node, const CsNodeConfig *config) {
    (void)node;
    return config->params.count == 0 && config->initial_state.count == 0;
}

static bool expression_opcode_valid(uint8_t opcode) {
    return opcode <= CS_EXPR_CALL;
}

static bool read_expression(CsArray data, const CsSchemaStorage *storage,
                            uint16_t index, uint32_t input_count,
                            const CsNodeSchema *schema) {
    uint16_t instruction_count;
    const uint8_t *max_stack;
    if (!schema->expression) return data.count == 0;
    if (!storage->expression_instructions || !storage->expression_programs ||
        !storage->expression_types || index >= storage->expression_program_capacity ||
        index >= storage->expression_type_capacity ||
        !cs_wire_u16(&data, &instruction_count) ||
        !instruction_count || instruction_count > CS_EXPRESSION_MAX_INSTRUCTIONS ||
        !(max_stack = cs_wire_take(&data, 1)) ||
        !*max_stack || *max_stack > CS_EXPRESSION_MAX_STACK ||
        instruction_count > storage->expression_instruction_capacity) return false;
    CsExpressionInstruction *instructions =
        &storage->expression_instructions[index * storage->expression_instruction_capacity];
    for (uint16_t instruction = 0; instruction < instruction_count; ++instruction) {
        const uint8_t *opcode = cs_wire_take(&data, 1);
        uint16_t argument;
        float constant;
        if (!opcode || !expression_opcode_valid(*opcode) ||
            !cs_wire_u16(&data, &argument) || !cs_wire_f32(&data, &constant) ||
            !isfinite(constant)) return false;
        instructions[instruction] = (CsExpressionInstruction){
            .opcode = *opcode, .argument = argument, .constant = constant,
        };
    }
    if (data.count || instructions[instruction_count - 1u].opcode != CS_EXPR_END) return false;
    storage->expression_programs[index] = (CsExpressionProgram){
        .instructions = instructions, .instruction_count = instruction_count,
        .max_stack = *max_stack,
    };
    storage->expression_types[index] = (CsNodeType){
        .sample_type = CS_VALUE_F32, .input_count = input_count,
        .step = cs_expression_node_step,
    };
    return true;
}

static bool clamp_init(CsNode *node, const CsNodeConfig *config) {
    CsClamp clamp = {.limit = 1.0f};
    const Field field = {"limit", &clamp.limit};
    if (config->initial_state.count || !read_fields(config->params, &field, 1) || clamp.limit < 0.0f)
        return false;
    if (node) *(CsClamp *)node = clamp;
    return true;
}

static bool integrator_init(CsNode *node, const CsNodeConfig *config) {
    CsIntegrator integrator = {.gain = 1.0f};
    const Field gain = {"gain", &integrator.gain};
    const Field initial = {"val", &integrator.state.val};
    if (!read_fields(config->params, &gain, 1) ||
        !read_fields(config->initial_state, &initial, 1)) return false;
    if (node) *(CsIntegrator *)node = integrator;
    return true;
}

static bool derivative_init(CsNode *node, const CsNodeConfig *config) {
    CsDerivative derivative = {0};
    const Field state[] = {
        {"prev", &derivative.state.prev}, {"first", &derivative.state.first},
    };
    if (config->params.count ||
        !read_fields(config->initial_state, state, sizeof state / sizeof state[0])) return false;
    if (node) *(CsDerivative *)node = derivative;
    return true;
}

static bool unit_delay_init(CsNode *node, const CsNodeConfig *config) {
    CsUnitDelay delay = {0};
    const Field initial = {"prev", &delay.state.prev};
    if (config->params.count || !read_fields(config->initial_state, &initial, 1)) return false;
    if (node) *(CsUnitDelay *)node = delay;
    return true;
}

static float *pid_parameter(CsNode *node, const char *name) {
    CsPid *p = (CsPid *)node;
    if (!strcmp(name, "kp")) return &p->params.kp;
    if (!strcmp(name, "ki")) return &p->params.ki;
    if (!strcmp(name, "kd")) return &p->params.kd;
    if (!strcmp(name, "i_limit")) return &p->params.i_limit;
    if (!strcmp(name, "d_tau")) return &p->params.d_tau;
    return NULL;
}
static float *pi_parameter(CsNode *node, const char *name) {
    CsPi *p = (CsPi *)node;
    if (!strcmp(name, "kp")) return &p->params.kp;
    if (!strcmp(name, "ki")) return &p->params.ki;
    if (!strcmp(name, "i_limit")) return &p->params.i_limit;
    return NULL;
}
static float *pd_parameter(CsNode *node, const char *name) {
    CsPd *p = (CsPd *)node;
    if (!strcmp(name, "kp")) return &p->params.kp;
    if (!strcmp(name, "kd")) return &p->params.kd;
    return NULL;
}
static float *gain_parameter(CsNode *node, const char *name) {
    return !strcmp(name, "k") ? &((CsGain *)node)->k : NULL;
}
static float *clamp_parameter(CsNode *node, const char *name) {
    return !strcmp(name, "limit") ? &((CsClamp *)node)->limit : NULL;
}
static float *integrator_parameter(CsNode *node, const char *name) {
    return !strcmp(name, "gain") ? &((CsIntegrator *)node)->gain : NULL;
}
static bool pid_has_parameter(const char *name) {
    return !strcmp(name, "kp") || !strcmp(name, "ki") || !strcmp(name, "kd") ||
           !strcmp(name, "i_limit") || !strcmp(name, "d_tau");
}
static bool pi_has_parameter(const char *name) {
    return !strcmp(name, "kp") || !strcmp(name, "ki") || !strcmp(name, "i_limit");
}
static bool pd_has_parameter(const char *name) {
    return !strcmp(name, "kp") || !strcmp(name, "kd");
}
static bool gain_has_parameter(const char *name) { return !strcmp(name, "k"); }
static bool clamp_has_parameter(const char *name) { return !strcmp(name, "limit"); }
static bool integrator_has_parameter(const char *name) { return !strcmp(name, "gain"); }

enum { CS_GRAPH_DEFAULT_DT = 1, CS_GRAPH_MIN_DT = 2, CS_GRAPH_MAX_DT = 4, CS_GRAPH_LOCAL = 8 };

typedef struct {
    const char *name, *mode;
    uint8_t flags;
    float dt, min_dt, max_dt;
} SchemaDomain;

static bool read_domain(CsArray *reader, SchemaDomain *domain) {
    domain->name = cs_wire_text(reader);
    domain->mode = cs_wire_text(reader);
    const uint8_t *flags = cs_wire_take(reader, 1);
    if (!domain->name || !domain->mode || !flags || (*flags & ~15u)) return false;
    domain->flags = *flags;
    if (!cs_wire_f32(reader, &domain->dt) || !isfinite(domain->dt) ||
        !cs_wire_f32(reader, &domain->min_dt) || !isfinite(domain->min_dt) ||
        !cs_wire_f32(reader, &domain->max_dt) || !isfinite(domain->max_dt)) return false;
    const float minimum = domain->flags & CS_GRAPH_MIN_DT ? domain->min_dt : 0.0f;
    const float maximum = domain->flags & CS_GRAPH_MAX_DT ? domain->max_dt : FLT_MAX;
    return minimum >= 0.0f && minimum <= maximum &&
           (!(domain->flags & CS_GRAPH_DEFAULT_DT) ||
            (domain->dt >= minimum && domain->dt <= maximum));
}


static bool read_value(CsArray *reader, CsValue *sample) {
    CsValueType type;
    if (!cs_wire_u32(reader, &type)) return false;
    const size_t size = cs_value_wire_size(type);
    return size && cs_value_decode(type, cs_wire_take(reader, size), size, sample);
}

bool cs_schema_read_boundary(CsArray *reader, CsBoundary *boundary) {
    const uint8_t *direction = cs_wire_take(reader, 1);
    if (!direction || *direction > 1 ||
        !cs_wire_u16(reader, &boundary->port) ||
        !cs_wire_u16(reader, &boundary->from_domain) ||
        !cs_wire_u16(reader, &boundary->to_domain)) return false;
    const uint8_t *mode = cs_wire_take(reader, 1);
    if (!mode || *mode > CS_CDC_PULSE || !cs_wire_u32(reader, &boundary->capacity) ||
        ((*mode == CS_CDC_FIFO) != (boundary->capacity != 0)) ||
        !read_value(reader, &boundary->init)) return false;
    boundary->outbound = *direction != 0;
    boundary->mode = (CsCdcMode)*mode;
    boundary->from = cs_wire_name(reader);
    boundary->to = cs_wire_name(reader);
    return boundary->from && boundary->to;
}

typedef struct {
    uint16_t domains, inputs, outputs, instructions, slots, channels;
} Counts;

static bool read_domains(CsArray data, CsDomainDesc *domains, const Counts *counts) {
    uint32_t offset = 0;
    for (uint16_t i = 0; i < counts->domains; ++i) {
        SchemaDomain domain;
        uint16_t rows;
        if (!read_domain(&data, &domain) || !cs_wire_u16(&data, &rows) ||
            rows > counts->instructions - offset || (rows && !(domain.flags & CS_GRAPH_LOCAL))) return false;
        domains[i] = (CsDomainDesc){
            .name = *domain.name ? domain.name : "default", .row_offset = offset, .row_count = rows,
            .default_dt = domain.dt, .has_default_dt = (domain.flags & CS_GRAPH_DEFAULT_DT) != 0,
            .min_dt = domain.flags & CS_GRAPH_MIN_DT ? domain.min_dt : 0.0f,
            .max_dt = domain.flags & CS_GRAPH_MAX_DT ? domain.max_dt : FLT_MAX,
            .boundary_only = !(domain.flags & CS_GRAPH_LOCAL),
        };
        offset += rows;
    }
    return data.count == 0 && offset == counts->instructions;
}

static bool read_ports(CsArray names, CsArray outputs, const CsSchemaStorage *storage, const Counts *counts) {
    for (uint16_t i = 0; i < counts->slots; ++i) {
        storage->signal_names[i] = cs_wire_name(&names);
        if (!storage->signal_names[i] || !cs_wire_u32(&names, &storage->slot_types[i]) ||
            !cs_value_wire_size(storage->slot_types[i])) return false;
    }
    for (uint16_t i = 0; i < counts->inputs; ++i) {
        if (strncmp(storage->signal_names[i], "in.", 3) != 0 || !storage->signal_names[i][3])
            return false;
        storage->input_slots[i] = i;
    }
    for (uint16_t i = 0; i < counts->outputs; ++i) {
        uint16_t slot;
        if (!cs_wire_name(&outputs) || !cs_wire_u16(&outputs, &slot) || slot >= counts->slots) return false;
        storage->output_slots[i] = slot;
    }
    return names.count == 0 && outputs.count == 0;
}

static bool read_channels(CsArray data, const CsSchemaStorage *storage, const Counts *counts) {
    uint32_t fifo_used = 0;
    for (uint16_t i = 0; i < counts->channels; ++i) {
        const char *link_id = cs_wire_name(&data);
        const uint8_t *mode = cs_wire_take(&data, 1);
        uint16_t source, destination, producer, consumer;
        uint32_t capacity;
        CsValue initial;
        if (!link_id || !mode || *mode > CS_CDC_PULSE ||
            !cs_wire_u16(&data, &source) || source >= counts->slots ||
            !cs_wire_u16(&data, &destination) || destination >= counts->slots || destination < counts->inputs ||
            !cs_wire_u16(&data, &producer) || (producer >= counts->domains && producer != UINT16_MAX) ||
            !cs_wire_u16(&data, &consumer) || consumer >= counts->domains ||
            (producer == UINT16_MAX ? (source >= counts->inputs || *mode == CS_CDC_UNIT_DELAY)
                                    : storage->domains[producer].boundary_only) ||
            storage->domains[consumer].boundary_only ||
            !cs_wire_u32(&data, &capacity) || ((*mode == CS_CDC_FIFO) != (capacity != 0)) ||
            capacity > storage->fifo_capacity - fifo_used ||
            storage->slot_types[source] != storage->slot_types[destination] ||
            !read_value(&data, &initial) || initial.type != storage->slot_types[destination]) return false;
        for (uint16_t j = 0; j < i; ++j) {
            if (strcmp(storage->channels[j].link_id, link_id) == 0) return false;
        }
        storage->channels[i] = (CsCdcDesc){
            .link_id = link_id,
            .mode = (CsCdcMode)*mode, .src_slot = source, .dst_slot = destination,
            .from_domain = producer == UINT16_MAX ? CS_EXTERNAL_DOMAIN : producer, .to_domain = consumer,
            .fifo_offset = fifo_used, .fifo_capacity = capacity, .init = initial,
        };
        fifo_used += capacity;
    }
    return data.count == 0;
}

static bool read_instructions(CsArray data, const CsNodeTarget *targets, const Counts *counts,
                              const CsSchemaStorage *storage, bool apply) {
    uint32_t input_used = 0u;
    for (uint16_t i = 0; i < counts->instructions; ++i) {
        const CsNodeTarget *target = &targets[i];
        const CsNodeSchema *schema = target->schema;
        if (!schema || !schema->type || !schema->name || !schema->init || !target->node ||
            schema->size < sizeof(CsNode) || target->size < schema->size) return false;
        const CsNodeType *type = schema->type;
        const char *path = cs_wire_name(&data);
        const char *name = cs_wire_name(&data);
        CsNodeOid oid = {.path = path};
        const uint8_t *oid_count = cs_wire_take(&data, 1);
        if (!oid_count || *oid_count > CS_NODE_OID_MAX_COMPONENTS) return false;
        oid.component_count = *oid_count;
        for (uint8_t component = 0; component < oid.component_count; ++component)
            if (!cs_wire_u16(&data, &oid.components[component])) return false;
        if (apply && oid.component_count &&
            (!storage->node_oids || i >= storage->node_oid_capacity)) return false;
        const uint8_t *size = cs_wire_take(&data, 1);
        if (!path || !name || !size || strcmp(name, schema->name) != 0 || !type->step ||
            *size > CS_MAX_NODE_INPUTS || (!schema->expression && *size != type->input_count)) return false;
        CsInstruction instruction = {.node = target->node, .path = path, .input_count = *size};
        uint32_t slots[CS_MAX_NODE_INPUTS];
        for (uint8_t j = 0; j < *size; ++j) {
            uint16_t slot;
            if (!cs_wire_u16(&data, &slot) || slot >= counts->slots) return false;
            slots[j] = slot;
        }
        uint16_t output;
        CsNodeConfig config;
        CsArray expression;
        if (!cs_wire_u16(&data, &output) || output >= counts->slots || output < counts->inputs ||
            !cs_wire_block(&data, &config.params) || !cs_wire_block(&data, &config.initial_state) ||
            !cs_wire_block(&data, &expression) ||
            !read_expression(expression, storage, i, *size, schema))
            return false;
        if (schema->expression) type = &storage->expression_types[i];
        const CsValueType output_type = storage->slot_types[output];
        if (type->sample_type != CS_VALUE_EMPTY && type->sample_type != output_type) return false;
        if (type->output_type != CS_VALUE_EMPTY && type->output_type != output_type) return false;
        for (uint8_t j = 0; j < *size; ++j) {
            const CsValueType expected = type->input_types ? type->input_types[j] :
                (type->sample_type != CS_VALUE_EMPTY ? type->sample_type :
                 (type->output_type == CS_VALUE_EMPTY ? output_type : CS_VALUE_EMPTY));
            if (expected != CS_VALUE_EMPTY && storage->slot_types[slots[j]] != expected)
                return false;
        }
        if (!schema->init(apply ? target->node : NULL, &config)) return false;
        if (apply) {
            target->node->type = type;
            if (schema->expression) {
                CsExpressionNode *expression_node = (CsExpressionNode *)target->node;
                expression_node->program = &storage->expression_programs[i];
            }
            if (storage->node_oids && i < storage->node_oid_capacity)
                storage->node_oids[i] = oid;
            if (storage->node_type_names) storage->node_type_names[i] = name;
        } else {
            if (!storage->instruction_inputs || *size > storage->instruction_input_capacity ||
                input_used > storage->instruction_input_capacity - *size) return false;
            instruction.input_offset = input_used;
            for (uint8_t j = 0; j < *size; ++j)
                storage->instruction_inputs[input_used + j] = slots[j];
            input_used += *size;
            for (uint16_t j = 0; j < i; ++j) {
                if (target->node == targets[j].node || strcmp(path, storage->instructions[j].path) == 0)
                    return false;
            }
            instruction.output = output;
            storage->instructions[i] = instruction;
            storage->domain_rows[i] = i;
        }
    }
    return data.count == 0;
}

static uint16_t row_domain(const CsSchemaStorage *s, const Counts *c, uint16_t row) {
    for (uint16_t i = 0; i < c->domains; ++i) {
        const CsDomainDesc *domain = &s->domains[i];
        if (row < domain->row_offset + domain->row_count) return i;
    }
    return UINT16_MAX;
}

static bool can_read(const CsSchemaStorage *s, const Counts *c, const CsNodeTarget *targets,
                     uint32_t slot, uint32_t domain, uint32_t before) {
    if (slot < c->inputs) return true;
    for (uint16_t i = 0; i < c->channels; ++i) {
        if (s->channels[i].dst_slot == slot) return s->channels[i].to_domain == domain;
    }
    for (uint16_t i = 0; i < c->instructions; ++i) {
        if (s->instructions[i].output == slot)
            return row_domain(s, c, i) == domain && (i < before || targets[i].schema->type->previous_output);
    }
    return false;
}

static bool valid_wiring(const CsSchemaStorage *s, const Counts *c, const CsNodeTarget *targets) {
    for (uint16_t i = 0; i < c->channels; ++i) {
        const CsCdcDesc *channel = &s->channels[i];
        for (uint16_t j = 0; j < i; ++j) {
            if (s->channels[j].dst_slot == channel->dst_slot) return false;
        }
        if (channel->from_domain != CS_EXTERNAL_DOMAIN &&
            !can_read(s, c, targets, channel->src_slot, channel->from_domain, c->instructions))
            return false;
    }
    for (uint16_t i = 0; i < c->instructions; ++i) {
        const CsInstruction *row = &s->instructions[i];
        const uint16_t domain = row_domain(s, c, i);
        for (uint16_t j = 0; j < i; ++j) {
            if (s->instructions[j].output == row->output) return false;
        }
        for (uint16_t j = 0; j < c->channels; ++j) {
            if (s->channels[j].dst_slot == row->output) return false;
        }
        for (uint32_t j = 0; j < row->input_count; ++j) {
            if (!can_read(s, c, targets, s->instruction_inputs[row->input_offset + j], domain, i)) return false;
        }
    }
    return true;
}

static bool valid_storage(const CsSchemaStorage *s, const Counts *c) {
    return s->domain_capacity >= c->domains && s->domains &&
           s->input_capacity >= c->inputs && (!c->inputs || s->input_slots) &&
           s->output_capacity >= c->outputs && (!c->outputs || s->output_slots) &&
           s->slot_capacity >= c->slots && (!c->slots || (s->signal_names && s->slot_types)) &&
           s->pool && s->pending_pool && s->pool != s->pending_pool &&
           s->instruction_capacity >= c->instructions &&
           (!c->instructions || (s->instructions && s->domain_rows && s->instruction_inputs)) &&
           s->channel_capacity >= c->channels &&
           (!c->channels || (s->channels && s->states && s->pending_states && s->states != s->pending_states)) &&
           (!s->fifo_capacity || s->fifo);
}

static bool validate_config_metadata(CsArray data, const CsSchemaStorage *storage,
                                     const CsNodeTarget *targets, const Counts *counts,
                                     uint32_t *config_count) {
    uint16_t declared_count;
    if (!cs_wire_u16(&data, &declared_count)) return false;
    uint32_t count = 0;
    const uint8_t *start = data.items;
    while (data.count) {
        const uint8_t *record = data.items;
        const char *path = cs_wire_name(&data), *field;
        uint16_t node_index;
        if (!path || !cs_wire_u16(&data, &node_index) || node_index >= counts->instructions ||
            !(field = cs_wire_name(&data))) return false;
        const uint8_t *flags = cs_wire_take(&data, 1);
        const CsNodeSchema *schema = targets[node_index].schema;
        const char *node_path = storage->instructions[node_index].path;
        if (!flags || *flags > 1 || !schema->has_parameter || !schema->has_parameter(field) ||
            !node_path || strlen(path) != strlen(node_path) + strlen(field) + 1u ||
            strncmp(path, node_path, strlen(node_path)) != 0 || path[strlen(node_path)] != '.' ||
            strcmp(path + strlen(node_path) + 1u, field) != 0 ||
            count >= storage->config_capacity || !storage->config || !storage->config_names) return false;
        CsArray previous = {.items = start, .count = (size_t)(record - start)};
        while (previous.count) {
            const char *previous_path = cs_wire_name(&previous), *previous_field;
            uint16_t previous_index;
            if (!previous_path || !cs_wire_u16(&previous, &previous_index) ||
                !(previous_field = cs_wire_name(&previous)) || !cs_wire_take(&previous, 1)) return false;
            if (!strcmp(path, previous_path)) return false;
        }
        ++count;
    }
    *config_count = count;
    return count == declared_count;
}

bool cs_schema_session_load(CsSchemaSession *session, const uint8_t *data, size_t length,
                            const CsNodeTarget *targets, size_t target_count,
                            const CsSchemaStorage *storage) {
    static const uint8_t header[] = {'C', 'S', 'N', 9};
    if (!session || !data || length < sizeof header || !storage || (target_count && !targets) ||
        memcmp(data, header, sizeof header) != 0) return false;

    CsArray reader = {.items = data + sizeof header, .count = length - sizeof header};
    const char *model = cs_wire_name(&reader);
    const char *unit = cs_wire_text(&reader);
    Counts c;
    CsArray domains, boundary, outputs, names, channels, config_data = {0};
    if (!model || !unit || !cs_wire_u16(&reader, &c.domains) || !c.domains ||
        !cs_wire_u16(&reader, &c.inputs) || !cs_wire_u16(&reader, &c.outputs) ||
        !cs_wire_u16(&reader, &c.instructions) || c.instructions != target_count ||
        !cs_wire_u16(&reader, &c.slots) || c.slots < c.inputs ||
        !cs_wire_u16(&reader, &c.channels) || !valid_storage(storage, &c) ||
        !cs_wire_block(&reader, &domains) || !cs_wire_block(&reader, &boundary) ||
        !cs_wire_block(&reader, &outputs) || !cs_wire_block(&reader, &names) ||
        !cs_wire_block(&reader, &channels) || !cs_wire_block(&reader, &config_data)) return false;

    if (!read_domains(domains, storage->domains, &c) || !read_ports(names, outputs, storage, &c) ||
        !read_channels(channels, storage, &c) || !read_instructions(reader, targets, &c, storage, false) ||
        !valid_wiring(storage, &c, targets)) return false;

    CsArray entries = boundary;
    while (entries.count) {
        CsBoundary entry;
        if (!cs_schema_read_boundary(&entries, &entry) ||
            entry.port >= (entry.outbound ? c.outputs : c.inputs) ||
            entry.from_domain >= c.domains || entry.to_domain >= c.domains) return false;
        const uint32_t slot = (entry.outbound ? storage->output_slots : storage->input_slots)[entry.port];
        if (entry.init.type != storage->slot_types[slot]) return false;
    }
    uint32_t config_count = 0;
    if (!validate_config_metadata(config_data, storage, targets, &c, &config_count)) return false;
    if (!read_instructions(reader, targets, &c, storage, true)) return false;

    config_count = 0;
    uint16_t declared_config_count = 0;
    if (!cs_wire_u16(&config_data, &declared_config_count)) return false;
    while (config_data.count) {
        const char *path = cs_wire_name(&config_data), *field = NULL;
        uint16_t node_index;
        if (!path || !cs_wire_u16(&config_data, &node_index) || node_index >= c.instructions ||
            !(field = cs_wire_name(&config_data))) return false;
        const uint8_t *flags = cs_wire_take(&config_data, 1);
        if (!flags || *flags > 1 || !targets[node_index].schema->parameter ||
            config_count >= storage->config_capacity || !storage->config || !storage->config_names) return false;
        float *value = targets[node_index].schema->parameter(targets[node_index].node, field);
        if (!value || !isfinite(*value)) return false;
        for (uint32_t i = 0; i < config_count; ++i)
            if (!strcmp(storage->config_names[i], path)) return false;
        storage->config_names[config_count] = path;
        storage->config[config_count] = (CsFloatField){
            .value = value, .initial = *value, .nonnegative = *flags != 0, .name = path,
        };
        ++config_count;
    }
    if (config_count != declared_config_count) return false;

    uint32_t instruction_input_count = 0u;
    for (uint16_t i = 0; i < c.instructions; ++i)
        instruction_input_count += storage->instructions[i].input_count;

    CsSchemaSession next = {
        .model = model, .unit = unit, .boundary_cdc = boundary, .output_ports = outputs,
        .plan = {
            .rows = storage->instructions, .row_count = c.instructions,
            .instruction_inputs = storage->instruction_inputs,
            .instruction_input_count = instruction_input_count,
            .domain_rows = storage->domain_rows,
            .node_oids = storage->node_oids,
            .node_oid_count = storage->node_oids ? c.instructions : 0u,
            .node_type_names = storage->node_type_names,
            .domains = storage->domains, .domain_count = c.domains,
            .input_slots = storage->input_slots, .input_count = c.inputs,
            .output_slots = storage->output_slots, .output_count = c.outputs,
            .signal_names = storage->signal_names, .slot_types = storage->slot_types, .pool_size = c.slots,
            .config = storage->config, .config_count = config_count,
        },
        .execution = {
            .pool = storage->pool, .pending_pool = storage->pending_pool, .pending_channels = storage->pending_states,
            .cdc = {
                .descs = storage->channels, .states = storage->states, .channel_count = c.channels,
                .fifo = storage->fifo, .fifo_size = storage->fifo_capacity,
                .pool = storage->pool, .slot_types = storage->slot_types, .pool_size = c.slots, .domain_count = c.domains,
            },
        },
    };
    next.execution.plan = &next.plan;
    if (!cs_execution_session_init(&next.execution)) return false;
    *session = next;
    session->execution.plan = &session->plan;
    return true;
}

static bool resolve_targets_from_schema(const uint8_t *data, size_t length,
                                        CsNodeTargetResolver resolver, void *context,
                                        CsNodeTarget *targets, size_t target_capacity,
                                        size_t *target_count) {
    static const uint8_t header[] = {'C', 'S', 'N', 9};
    CsArray reader;
    uint16_t domains, inputs, outputs, instructions, slots, channels;
    CsArray ignored;
    if (!data || length < sizeof header || !resolver || !targets || !target_count ||
        memcmp(data, header, sizeof header) != 0) return false;
    reader = (CsArray){.items = data + sizeof header, .count = length - sizeof header};
    if (!cs_wire_name(&reader) || !cs_wire_text(&reader) ||
        !cs_wire_u16(&reader, &domains) || !domains ||
        !cs_wire_u16(&reader, &inputs) || !cs_wire_u16(&reader, &outputs) ||
        !cs_wire_u16(&reader, &instructions) || !instructions ||
        !cs_wire_u16(&reader, &slots) || slots < inputs ||
        !cs_wire_u16(&reader, &channels) || instructions > target_capacity) return false;
    (void)domains; (void)outputs; (void)slots; (void)channels;
    for (uint8_t index = 0; index < 6u; ++index)
        if (!cs_wire_block(&reader, &ignored)) return false;
    for (uint16_t index = 0; index < instructions; ++index) {
        const char *path = cs_wire_name(&reader);
        const char *name = cs_wire_name(&reader);
        const uint8_t *oid_count = cs_wire_take(&reader, 1);
        const uint8_t *input_count = cs_wire_take(&reader, 1);
        uint16_t slot;
        if (!path || !name || !oid_count || *oid_count > CS_NODE_OID_MAX_COMPONENTS ||
            !cs_wire_take(&reader, (size_t)*oid_count * sizeof(uint16_t)) ||
            !input_count || *input_count > CS_MAX_NODE_INPUTS ||
            !resolver(name, index, &targets[index], context) || !targets[index].schema ||
            !targets[index].node || targets[index].size < targets[index].schema->size ||
            !cs_wire_u16(&reader, &slot)) return false;
        for (uint8_t input = 1u; input < *input_count; ++input)
            if (!cs_wire_u16(&reader, &slot)) return false;
        if (!cs_wire_u16(&reader, &slot) || !cs_wire_block(&reader, &ignored) ||
            !cs_wire_block(&reader, &ignored) || !cs_wire_block(&reader, &ignored)) return false;
    }
    if (reader.count != 0u) return false;
    *target_count = instructions;
    return true;
}

bool cs_schema_session_load_resolved(CsSchemaSession *session, const uint8_t *data, size_t length,
                                     CsNodeTargetResolver resolver, void *context,
                                     CsNodeTarget *targets, size_t target_capacity,
                                     const CsSchemaStorage *storage) {
    size_t target_count = 0;
    if (!resolve_targets_from_schema(data, length, resolver, context, targets,
                                     target_capacity, &target_count)) return false;
    return cs_schema_session_load(session, data, length, targets, target_count, storage);
}

bool cs_schema_session_port(const CsSchemaSession *session, bool output, const char *name, uint32_t *slot) {
    if (!session || !session->model || !name || !slot) return false;
    if (!output) {
        for (uint32_t i = 0; i < session->plan.input_count; ++i) {
            if (strcmp(session->plan.signal_names[i] + 3, name) == 0) {
                *slot = session->plan.input_slots[i];
                return true;
            }
        }
        return false;
    }
    CsArray ports = session->output_ports;
    while (ports.count) {
        const char *port = cs_wire_name(&ports);
        uint16_t index;
        if (!port || !cs_wire_u16(&ports, &index)) return false;
        if (strcmp(port, name) == 0) {
            *slot = index;
            return true;
        }
    }
    return false;
}

bool cs_schema_session_domain(const CsSchemaSession *session, const char *name, uint32_t *domain) {
    if (!session || !session->model || !name || !domain) return false;
    for (uint32_t index = 0; index < session->plan.domain_count; ++index) {
        if (strcmp(name, session->plan.domains[index].name) == 0) {
            *domain = index;
            return true;
        }
    }
    return false;
}

const CsNodeSchema CsPidSchema = {
    .name = "PID", .size = sizeof(CsPid), .type = &CsPidType, .init = pid_init,
    .has_parameter = pid_has_parameter, .parameter = pid_parameter,
};
const CsNodeSchema CsPiSchema = {
    .name = "PI", .size = sizeof(CsPi), .type = &CsPiType, .init = pi_init,
    .has_parameter = pi_has_parameter, .parameter = pi_parameter,
};
const CsNodeSchema CsPdSchema = {
    .name = "PD", .size = sizeof(CsPd), .type = &CsPdType, .init = pd_init,
    .has_parameter = pd_has_parameter, .parameter = pd_parameter,
};
const CsNodeSchema CsTruncateI32Schema = {
    .name = "TruncateI32", .size = sizeof(CsNode), .type = &CsTruncateI32Type,
    .init = stateless_init,
};
const CsNodeSchema CsGainSchema = {
    .name = "Gain", .size = sizeof(CsGain), .type = &CsGainType, .init = gain_init,
    .has_parameter = gain_has_parameter, .parameter = gain_parameter,
};
const CsNodeSchema CsConstantSchema = {
    .name = "Constant", .size = sizeof(CsConstant), .type = &CsConstantType,
    .init = constant_init, .has_parameter = constant_has_parameter,
    .parameter = constant_parameter,
};
const CsNodeSchema CsSubtractorSchema = {
    .name = "Subtractor", .size = sizeof(CsNode), .type = &CsSubtractorType, .init = stateless_init,
};
const CsNodeSchema CsClampSchema = {
    .name = "Clamp", .size = sizeof(CsClamp), .type = &CsClampType, .init = clamp_init,
    .has_parameter = clamp_has_parameter, .parameter = clamp_parameter,
};
const CsNodeSchema CsAdderSchema = {
    .name = "Adder", .size = sizeof(CsNode), .type = &CsAdderType, .init = stateless_init,
};
const CsNodeSchema CsIntegratorSchema = {
    .name = "Integrator", .size = sizeof(CsIntegrator), .type = &CsIntegratorType, .init = integrator_init,
    .has_parameter = integrator_has_parameter, .parameter = integrator_parameter,
};
const CsNodeSchema CsDerivativeSchema = {
    .name = "Derivative", .size = sizeof(CsDerivative), .type = &CsDerivativeType,
    .init = derivative_init,
};
const CsNodeSchema CsTimeScaleSchema = {
    .name = "TimeScale", .size = sizeof(CsNode), .type = &CsTimeScaleType,
    .init = stateless_init,
};
const CsNodeSchema CsUnitDelaySchema = {
    .name = "UnitDelay", .size = sizeof(CsUnitDelay), .type = &CsUnitDelayType, .init = unit_delay_init,
};
const CsNodeSchema CsRelaySchema = {
    .name = "Relay", .size = sizeof(CsNode), .type = &CsRelayType, .init = stateless_init,
};

#define CS_MATH_SCHEMA(op) \
    const CsNodeSchema Cs##op##Schema = { \
        .name = #op, .size = sizeof(CsNode), .type = &Cs##op##Type, .init = stateless_init, \
    }

CS_MATH_SCHEMA(Multiply);
CS_MATH_SCHEMA(Divide);
CS_MATH_SCHEMA(Modulo);
CS_MATH_SCHEMA(Power);
CS_MATH_SCHEMA(Minimum);
CS_MATH_SCHEMA(Maximum);
CS_MATH_SCHEMA(Atan2);
CS_MATH_SCHEMA(Negate);
CS_MATH_SCHEMA(Absolute);
CS_MATH_SCHEMA(SquareRoot);
CS_MATH_SCHEMA(Exponential);
CS_MATH_SCHEMA(NaturalLog);
CS_MATH_SCHEMA(Log10);
CS_MATH_SCHEMA(Sine);
CS_MATH_SCHEMA(Cosine);
CS_MATH_SCHEMA(Tangent);
CS_MATH_SCHEMA(ArcSine);
CS_MATH_SCHEMA(ArcCosine);
CS_MATH_SCHEMA(ArcTangent);
CS_MATH_SCHEMA(HyperbolicSine);
CS_MATH_SCHEMA(HyperbolicCosine);
CS_MATH_SCHEMA(HyperbolicTangent);
CS_MATH_SCHEMA(InverseHyperbolicSine);
CS_MATH_SCHEMA(InverseHyperbolicCosine);
CS_MATH_SCHEMA(InverseHyperbolicTangent);
CS_MATH_SCHEMA(Floor);
CS_MATH_SCHEMA(Ceil);
CS_MATH_SCHEMA(Sign);
CS_MATH_SCHEMA(LessThan);
CS_MATH_SCHEMA(LessThanOrEqual);
CS_MATH_SCHEMA(Equal);
CS_MATH_SCHEMA(NotEqual);
CS_MATH_SCHEMA(GreaterThan);
CS_MATH_SCHEMA(GreaterThanOrEqual);
CS_MATH_SCHEMA(BooleanAnd);
CS_MATH_SCHEMA(BooleanOr);
CS_MATH_SCHEMA(BooleanNot);

#undef CS_MATH_SCHEMA

const CsNodeSchema CsMultiplexerSchema = {
    .name = "Multiplexer", .size = sizeof(CsNode), .type = &CsMultiplexerType, .init = stateless_init,
};

static const CsNodeType cs_expression_schema_type = {
    .sample_type = CS_VALUE_F32, .input_count = 0, .step = cs_expression_node_step,
};

const CsNodeSchema CsExpressionSchema = {
    .name = "Expression", .size = sizeof(CsExpressionNode),
    .type = &cs_expression_schema_type, .init = stateless_init, .expression = true,
};
