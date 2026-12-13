/* Bind a scalar .csn v4 execution table to static storage.
 * Decode domain spans, ports, channels, and instructions, then check wiring
 * and initialize node targets. Run the resulting table through cs_pipeline.
 */

#include "cs_schema_session.h"
#include "cs_node_wire.h"

#include <math.h>

typedef struct {
    uint16_t domains, inputs, outputs, instructions, slots, channels;
} Counts;

static bool read_domains(CsArray data, CsDomainDesc *domains, const Counts *counts) {
    uint32_t offset = 0;
    for (uint16_t i = 0; i < counts->domains; ++i) {
        CsGraphDomain domain;
        uint16_t rows;
        if (!cs_graph_read_domain(&data, &domain) || !cs_wire_u16(&data, &rows) ||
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
        if (!storage->signal_names[i]) return false;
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
        const uint8_t *mode = cs_wire_take(&data, 1);
        uint16_t source, destination, producer, consumer;
        uint32_t capacity;
        float initial;
        if (!mode || *mode > CS_CDC_PULSE ||
            !cs_wire_u16(&data, &source) || source >= counts->slots ||
            !cs_wire_u16(&data, &destination) || destination >= counts->slots || destination < counts->inputs ||
            !cs_wire_u16(&data, &producer) || producer >= counts->domains ||
            !cs_wire_u16(&data, &consumer) || consumer >= counts->domains ||
            storage->domains[producer].boundary_only || storage->domains[consumer].boundary_only ||
            !cs_wire_u32(&data, &capacity) || ((*mode == CS_CDC_FIFO) != (capacity != 0)) ||
            capacity > storage->fifo_capacity - fifo_used ||
            !cs_wire_f32(&data, &initial) || !isfinite(initial)) return false;
        storage->channels[i] = (CsCdcDesc){
            .mode = (CsCdcMode)*mode, .src_slot = source, .dst_slot = destination,
            .producer_domain = producer, .consumer_domain = consumer,
            .fifo_offset = fifo_used, .fifo_capacity = capacity, .init = initial,
        };
        fifo_used += capacity;
    }
    return data.count == 0;
}

static bool read_instructions(CsArray data, const CsNodeTarget *targets, const Counts *counts,
                              const CsSchemaStorage *storage, bool apply) {
    for (uint16_t i = 0; i < counts->instructions; ++i) {
        const CsNodeTarget *target = &targets[i];
        const CsNodeType *type = target->type;
        const char *path = cs_wire_name(&data);
        const char *name = cs_wire_name(&data);
        const uint8_t *size = cs_wire_take(&data, 1);
        if (!path || !name || !size || !type || !type->name || strcmp(name, type->name) != 0 ||
            !type->init || !target->node || target->size < type->size || type->size < sizeof(CsNode) ||
            (!type->step && !type->step_binary) || *size != (type->step_binary ? 2 : 1)) return false;
        CsInstruction instruction = {.node = target->node, .path = path, .input_count = *size};
        for (uint8_t j = 0; j < *size; ++j) {
            uint16_t slot;
            if (!cs_wire_u16(&data, &slot) || slot >= counts->slots) return false;
            instruction.inputs[j] = slot;
        }
        uint16_t output;
        CsNodeConfig config;
        if (!cs_wire_u16(&data, &output) || output >= counts->slots || output < counts->inputs ||
            !cs_wire_block(&data, &config.params) || !cs_wire_block(&data, &config.initial_state) ||
            !type->init(apply ? target->node : NULL, &config)) return false;
        if (apply) {
            const char *separator = strrchr(path, '.');
            *target->node = (CsNode){.id = separator ? separator + 1 : path, .type = type,
                                     .input = type->input, .output = type->output};
        } else {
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
        if (s->channels[i].dst_slot == slot) return s->channels[i].consumer_domain == domain;
    }
    for (uint16_t i = 0; i < c->instructions; ++i) {
        if (s->instructions[i].output == slot)
            return row_domain(s, c, i) == domain && (i < before || targets[i].type->previous_output);
    }
    return false;
}

static bool valid_wiring(const CsSchemaStorage *s, const Counts *c, const CsNodeTarget *targets) {
    for (uint16_t i = 0; i < c->channels; ++i) {
        const CsCdcDesc *channel = &s->channels[i];
        for (uint16_t j = 0; j < i; ++j) {
            if (s->channels[j].dst_slot == channel->dst_slot) return false;
        }
        if (!can_read(s, c, targets, channel->src_slot, channel->producer_domain, c->instructions))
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
            if (!can_read(s, c, targets, row->inputs[j], domain, i)) return false;
        }
    }
    return true;
}

static bool valid_storage(const CsSchemaStorage *s, const Counts *c) {
    return s->domain_capacity >= c->domains && s->domains &&
           s->input_capacity >= c->inputs && (!c->inputs || s->input_slots) &&
           s->output_capacity >= c->outputs && (!c->outputs || s->output_slots) &&
           s->slot_capacity >= c->slots && (!c->slots || s->signal_names) &&
           s->pool && s->pending_pool && s->pool != s->pending_pool &&
           s->instruction_capacity >= c->instructions &&
           (!c->instructions || (s->instructions && s->domain_rows)) &&
           s->channel_capacity >= c->channels &&
           (!c->channels || (s->channels && s->states && s->pending_states && s->states != s->pending_states)) &&
           (!s->fifo_capacity || s->fifo);
}

bool cs_schema_session_load(CsSchemaSession *session, const uint8_t *data, size_t length,
                            const CsNodeTarget *targets, size_t target_count,
                            const CsSchemaStorage *storage) {
    static const uint8_t header[] = {'C', 'S', 'N', 4};
    if (!session || !data || length < sizeof header ||
        memcmp(data, header, sizeof header) != 0 || !storage || (target_count && !targets)) return false;

    CsArray reader = {.items = data + sizeof header, .count = length - sizeof header};
    const char *model = cs_wire_name(&reader);
    const char *unit = cs_wire_text(&reader);
    Counts c;
    CsArray domains, boundary, outputs, names, channels;
    if (!model || !unit || !cs_wire_u16(&reader, &c.domains) || !c.domains ||
        !cs_wire_u16(&reader, &c.inputs) || !cs_wire_u16(&reader, &c.outputs) ||
        !cs_wire_u16(&reader, &c.instructions) || c.instructions != target_count ||
        !cs_wire_u16(&reader, &c.slots) || c.slots < c.inputs ||
        !cs_wire_u16(&reader, &c.channels) || !valid_storage(storage, &c) ||
        !cs_wire_block(&reader, &domains) || !cs_wire_block(&reader, &boundary) ||
        !cs_wire_block(&reader, &outputs) || !cs_wire_block(&reader, &names) ||
        !cs_wire_block(&reader, &channels)) return false;

    CsArray entries = boundary;
    while (entries.count) {
        CsGraphBoundary entry;
        if (!cs_graph_read_boundary(&entries, &entry) ||
            entry.port >= (entry.outbound ? c.outputs : c.inputs) ||
            entry.producer_domain >= c.domains || entry.consumer_domain >= c.domains) return false;
    }
    if (!read_domains(domains, storage->domains, &c) || !read_ports(names, outputs, storage, &c) ||
        !read_channels(channels, storage, &c) || !read_instructions(reader, targets, &c, storage, false) ||
        !valid_wiring(storage, &c, targets) ||
        !read_instructions(reader, targets, &c, storage, true)) return false;

    CsSchemaSession next = {
        .model = model, .unit = unit, .boundary_cdc = boundary, .output_ports = outputs,
        .plan = {
            .rows = storage->instructions, .row_count = c.instructions, .domain_rows = storage->domain_rows,
            .domains = storage->domains, .domain_count = c.domains,
            .input_slots = storage->input_slots, .input_count = c.inputs,
            .output_slots = storage->output_slots, .output_count = c.outputs,
            .signal_names = storage->signal_names, .pool_size = c.slots,
        },
        .execution = {
            .pool = storage->pool, .pending_pool = storage->pending_pool, .pending_channels = storage->pending_states,
            .cdc = {
                .descs = storage->channels, .states = storage->states, .channel_count = c.channels,
                .fifo = storage->fifo, .fifo_size = storage->fifo_capacity,
                .pool = storage->pool, .pool_size = c.slots, .domain_count = c.domains,
            },
        },
    };
    next.execution.plan = &next.plan;
    if (!cs_execution_session_init(&next.execution)) return false;
    *session = next;
    session->execution.plan = &session->plan;
    return true;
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
