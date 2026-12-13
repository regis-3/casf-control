/* Load and execute a scalar .csn v2 graph in caller-owned storage.
 * Decode domains, ports, boundary CDC metadata, and calls. Each step prepares
 * calls in one domain before committing their state and outputs.
 */

#include "cs_node_graph.h"
#include "cs_node_wire.h"
#include "cs_time.h"

#include <float.h>

bool cs_graph_read_domain(CsArray *reader, CsGraphDomain *domain) {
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

bool cs_graph_resolve_dt(const CsGraphDomain *domain, float dt, bool has_dt, float *resolved) {
    if (!has_dt) dt = domain->flags & CS_GRAPH_DEFAULT_DT ? domain->dt : 0.0f;
    const float minimum = domain->flags & CS_GRAPH_MIN_DT ? domain->min_dt : 0.0f;
    const float maximum = domain->flags & CS_GRAPH_MAX_DT ? domain->max_dt : FLT_MAX;
    return cs_resolve_dt(dt, minimum, maximum, resolved);
}

bool cs_graph_read_boundary(CsArray *reader, CsGraphBoundary *boundary) {
    const uint8_t *direction = cs_wire_take(reader, 1);
    if (!direction || *direction > 1 ||
        !cs_wire_u16(reader, &boundary->port) ||
        !cs_wire_u16(reader, &boundary->producer_domain) ||
        !cs_wire_u16(reader, &boundary->consumer_domain)) return false;
    const uint8_t *mode = cs_wire_take(reader, 1);
    if (!mode || *mode > CS_CDC_PULSE ||
        !cs_wire_u32(reader, &boundary->capacity) ||
        (*mode == CS_CDC_FIFO && boundary->capacity == 0) ||
        !cs_wire_f32(reader, &boundary->init) || !isfinite(boundary->init)) return false;
    boundary->outbound = *direction != 0;
    boundary->mode = (CsCdcMode)*mode;
    boundary->source = cs_wire_name(reader);
    boundary->destination = cs_wire_name(reader);
    return boundary->source && boundary->destination;
}

static bool read_ports(CsArray reader, uint16_t count, bool output, size_t slots) {
    for (uint16_t i = 0; i < count; ++i) {
        uint16_t slot;
        if (!cs_wire_name(&reader) || (output && (!cs_wire_u16(&reader, &slot) || slot >= slots)))
            return false;
    }
    return reader.count == 0;
}

const char *cs_node_graph_port(const CsNodeGraph *graph, bool output, uint16_t port) {
    if (!graph || port >= (output ? graph->output_count : graph->input_count)) return NULL;
    CsArray reader = output ? graph->output_ports : graph->input_ports;
    for (uint16_t i = 0; i < port; ++i) {
        if (!cs_wire_name(&reader) || (output && !cs_wire_take(&reader, 2))) return NULL;
    }
    return cs_wire_name(&reader);
}

static bool valid_metadata(const CsNodeGraph *graph) {
    CsArray domain_data = graph->domains;
    CsGraphDomain domain;
    for (uint16_t i = 0; i < graph->domain_count; ++i) {
        if (!cs_graph_read_domain(&domain_data, &domain)) return false;
    }
    if (domain_data.count) return false;

    CsArray boundary_data = graph->boundary_cdc;
    while (boundary_data.count) {
        CsGraphBoundary boundary;
        if (!cs_graph_read_boundary(&boundary_data, &boundary) ||
            boundary.port >= (boundary.outbound ? graph->output_count : graph->input_count) ||
            boundary.producer_domain >= graph->domain_count ||
            boundary.consumer_domain >= graph->domain_count) return false;
    }
    return read_ports(graph->input_ports, graph->input_count, false, 0) &&
           read_ports(graph->output_ports, graph->output_count, true,
                      (size_t)graph->input_count + graph->call_count);
}

static bool load_calls(CsArray reader, const CsNodeGraph *graph, const CsNodeTarget *targets,
                       bool apply) {
    for (uint16_t i = 0; i < graph->call_count; ++i) {
        const CsNodeTarget *target = &targets[i];
        const CsNodeType *type = target->type;
        const char *id = cs_wire_name(&reader);
        const char *name = cs_wire_name(&reader);
        CsGraphCall call = {.node = target->node};
        if (!id || !name || strcmp(name, type->name) != 0 ||
            !cs_wire_u16(&reader, &call.domain) || call.domain >= graph->domain_count) return false;

        const uint8_t *count = cs_wire_take(&reader, 1);
        if (!count || *count != (type->step_binary ? 2 : 1)) return false;
        for (uint8_t j = 0; j < *count; ++j) {
            if (!cs_wire_u16(&reader, &call.inputs[j]) ||
                call.inputs[j] >= (size_t)graph->input_count + i) return false;
        }
        CsNodeConfig config;
        if (!cs_wire_block(&reader, &config.params) || !cs_wire_block(&reader, &config.initial_state) ||
            !type->init(apply ? call.node : NULL, &config)) return false;
        if (apply) {
            *call.node = (CsNode){.id = id, .type = type, .parent = graph->root,
                                 .input = type->input, .output = type->output};
            graph->calls[i] = call;
        }
    }
    return reader.count == 0;
}

bool cs_node_graph_load(CsNodeGraph *graph, const uint8_t *data, size_t length,
                        const CsNodeTarget *targets, size_t target_count,
                        CsGraphCall *calls, size_t call_capacity) {
    static const uint8_t header[] = {'C', 'S', 'N', 2};
    if (!graph || !data || length < sizeof header || memcmp(data, header, sizeof header) != 0 ||
        !targets || !target_count || !calls || !targets[0].node ||
        targets[0].type != &cs_pipeline_node_type || targets[0].size < sizeof(CsNode)) return false;

    CsArray reader = {.items = data + sizeof header, .count = length - sizeof header};
    const char *id = cs_wire_name(&reader);
    CsNodeGraph next = {.root = targets[0].node, .calls = calls, .unit = cs_wire_text(&reader)};
    if (!id || !next.unit || !cs_wire_u16(&reader, &next.domain_count) || !next.domain_count ||
        !cs_wire_u16(&reader, &next.input_count) || !cs_wire_u16(&reader, &next.output_count) ||
        !cs_wire_u16(&reader, &next.call_count) || !next.call_count ||
        (size_t)next.input_count + next.call_count > UINT16_MAX ||
        target_count - 1 != next.call_count || call_capacity < next.call_count ||
        !targets[0].children || targets[0].child_capacity < next.call_count ||
        !cs_wire_block(&reader, &next.domains) || !cs_wire_block(&reader, &next.boundary_cdc) ||
        !cs_wire_block(&reader, &next.input_ports) || !cs_wire_block(&reader, &next.output_ports) ||
        !valid_metadata(&next)) return false;

    for (size_t i = 1; i < target_count; ++i) {
        const CsNodeTarget *target = &targets[i];
        if (!target->node || !target->type || !target->type->name || !target->type->init ||
            (!target->type->step && !target->type->step_binary) ||
            target->type->size < sizeof(CsNode) || target->size < target->type->size) return false;
        for (size_t j = 0; j < i; ++j) {
            if (target->node == targets[j].node) return false;
        }
    }
    if (!load_calls(reader, &next, targets + 1, false) ||
        !load_calls(reader, &next, targets + 1, true)) return false;
    for (size_t i = 0; i < next.call_count; ++i) targets[0].children[i] = calls[i].node;
    *next.root = (CsNode){
        .id = id, .type = targets[0].type,
        .children = {.items = targets[0].children, .count = next.call_count},
    };
    *graph = next;
    return true;
}

static float argument(const CsNodeGraph *graph, const float *inputs, uint16_t slot, uint16_t domain) {
    if (slot < graph->input_count) return inputs[slot];
    const CsGraphCall *producer = &graph->calls[slot - graph->input_count];
    return producer->domain == domain ? producer->pending : NAN;
}

bool cs_node_graph_step(CsNodeGraph *graph, uint16_t domain, float dt, bool has_dt,
                        const float *inputs, size_t input_count,
                        float *outputs, size_t output_count) {
    if (!graph || !graph->root || domain >= graph->domain_count ||
        input_count != graph->input_count || output_count != graph->output_count ||
        (input_count && !inputs) || (output_count && !outputs)) return false;
    for (size_t i = 0; i < input_count; ++i) {
        if (!isfinite(inputs[i])) return false;
    }

    CsArray domains = graph->domains;
    CsGraphDomain info;
    for (size_t i = 0; i <= domain; ++i) {
        if (!cs_graph_read_domain(&domains, &info)) return false;
    }
    if (!(info.flags & CS_GRAPH_LOCAL)) return false;
    if (!cs_graph_resolve_dt(&info, dt, has_dt, &dt)) return false;

    bool ran = false;
    for (size_t i = 0; i < graph->call_count; ++i) {
        CsGraphCall *call = &graph->calls[i];
        if (call->domain != domain) continue;
        ran = true;
        CsNode *node = call->node;
        const float left = argument(graph, inputs, call->inputs[0], domain);
        if (!isfinite(left)) return false;
        if (node->type->step_binary) {
            const float right = argument(graph, inputs, call->inputs[1], domain);
            if (!isfinite(right)) return false;
            call->pending = node->type->step_binary(node, left, right, dt);
        } else {
            call->pending = node->type->step(node, left, dt);
        }
        if (!isfinite(call->pending)) return false;
    }
    if (!ran) return false;

    for (size_t i = 0; i < graph->call_count; ++i) {
        CsGraphCall *call = &graph->calls[i];
        if (call->domain != domain) continue;
        if (call->node->type->commit) call->node->type->commit(call->node);
        call->value = call->pending;
    }
    CsArray ports = graph->output_ports;
    for (size_t i = 0; i < output_count; ++i) {
        uint16_t slot = 0;
        (void)cs_wire_name(&ports);
        (void)cs_wire_u16(&ports, &slot);
        outputs[i] = slot < graph->input_count ? inputs[slot] : graph->calls[slot - graph->input_count].value;
    }
    return true;
}
