/* Load and step a TemperatureSample graph with ZOH channels.
 * Decode the wire sample into one typed value. Evaluate a domain against
 * pending slots, then publish its signals and outgoing ZOH values on success.
 */

#include "cs_temperature_graph.h"

#include "cs_node_graph.h"
#include "cs_node_wire.h"

#include <math.h>

bool cs_temperature_sample_decode(const uint8_t *data, size_t length, CsTemperatureSample *sample) {
    if (!data || !sample || length != CS_TEMPERATURE_SAMPLE_WIRE_SIZE) return false;
    CsArray reader = {.items = data, .count = length};
    CsTemperatureSample next;
    if (!cs_wire_f32(&reader, &next.temperature) || !isfinite(next.temperature) || data[4] > 1u)
        return false;
    next.valid = data[4] != 0;
    *sample = next;
    return true;
}

static bool read_channel(CsArray *reader, CsTemperatureChannel *link) {
    const uint8_t *direction = cs_wire_take(reader, 1);
    if (!direction || *direction > CS_TEMPERATURE_OUTBOUND_ZOH ||
        !cs_wire_u16(reader, &link->source_slot) || !cs_wire_u16(reader, &link->destination_slot) ||
        !cs_wire_u16(reader, &link->producer_domain) || !cs_wire_u16(reader, &link->consumer_domain))
        return false;
    link->direction = (CsTemperatureDirection)*direction;
    const uint8_t *initial = cs_wire_take(reader, CS_TEMPERATURE_SAMPLE_WIRE_SIZE);
    if (!cs_temperature_sample_decode(initial, CS_TEMPERATURE_SAMPLE_WIRE_SIZE, &link->held))
        return false;
    link->source = cs_wire_name(reader);
    link->destination = cs_wire_name(reader);
    return link->source && link->destination;
}

static bool read_name(CsArray *reader, const char *expected) {
    const char *actual = cs_wire_name(reader);
    return actual && strcmp(actual, expected) == 0;
}

static bool read_call(CsArray *reader, CsTemperatureCall *call, const CsTemperatureTarget *target) {
    call->path = cs_wire_name(reader);
    call->target = *target;
    return call->path && target->type && target->step && read_name(reader, target->type) &&
           cs_wire_u16(reader, &call->domain) && cs_wire_u16(reader, &call->input_slot);
}

static size_t call_slot(const CsTemperatureGraph *graph, size_t index) {
    return (size_t)graph->input_count + graph->local_channel_count + index;
}

static bool valid_metadata(const CsTemperatureGraph *graph) {
    CsArray domains = graph->domains;
    CsGraphDomain domain;
    for (size_t i = 0; i < graph->domain_count; ++i) {
        if (!cs_graph_read_domain(&domains, &domain)) return false;
    }
    CsArray inputs = graph->inputs;
    for (size_t i = 0; i < graph->input_count; ++i) {
        if (!cs_wire_name(&inputs)) return false;
    }
    CsArray outputs = graph->outputs;
    for (size_t i = 0; i < graph->output_count; ++i) {
        uint16_t slot;
        if (!cs_wire_name(&outputs) || !cs_wire_u16(&outputs, &slot) ||
            slot >= call_slot(graph, graph->call_count)) return false;
    }
    return !domains.count && !inputs.count && !outputs.count;
}

static bool valid_channel(const CsTemperatureGraph *graph, const CsTemperatureChannel *link, size_t index) {
    if (link->producer_domain >= graph->domain_count || link->consumer_domain >= graph->domain_count)
        return false;
    const size_t slots = call_slot(graph, graph->call_count);
    if (index < graph->local_channel_count) {
        return link->direction == CS_TEMPERATURE_LOCAL_ZOH && link->source_slot < slots &&
               link->destination_slot == (size_t)graph->input_count + index;
    }
    if (link->direction == CS_TEMPERATURE_INBOUND_ZOH) {
        return link->source_slot == UINT16_MAX && link->destination_slot < graph->input_count;
    }
    return link->direction == CS_TEMPERATURE_OUTBOUND_ZOH && link->source_slot < slots &&
           link->destination_slot == UINT16_MAX;
}

static bool load_plan(const CsTemperatureGraph *graph, const CsTemperatureTarget *targets,
                      CsArray call_data, CsArray channel_data, bool apply) {
    CsArray calls = call_data;
    for (size_t i = 0; i < graph->call_count; ++i) {
        CsTemperatureCall call;
        if (!read_call(&calls, &call, &targets[i]) || call.domain >= graph->domain_count ||
            call.input_slot >= call_slot(graph, i)) return false;
        if (apply) graph->calls[i] = call;
    }
    CsArray channels = channel_data;
    for (size_t i = 0; i < graph->channel_count; ++i) {
        CsTemperatureChannel link;
        if (!read_channel(&channels, &link) || !valid_channel(graph, &link, i)) return false;
        if (apply) graph->channels[i] = link;
        if (!apply && link.direction == CS_TEMPERATURE_INBOUND_ZOH) {
            CsArray earlier = channel_data;
            for (size_t j = 0; j < i; ++j) {
                CsTemperatureChannel other;
                if (!read_channel(&earlier, &other) ||
                    (other.direction == CS_TEMPERATURE_INBOUND_ZOH &&
                     other.destination_slot == link.destination_slot)) return false;
            }
        }
    }
    return !calls.count && !channels.count;
}

bool cs_temperature_graph_load(CsTemperatureGraph *graph, const uint8_t *data, size_t length,
                               const CsTemperatureTarget *targets, size_t target_count) {
    static const uint8_t header[] = {'C', 'S', 'N', 3};
    if (!graph || !data || length < sizeof header || memcmp(data, header, sizeof header) != 0 ||
        !targets || !graph->signals || !graph->pending || !graph->calls ||
        graph->signals == graph->pending) return false;

    CsTemperatureGraph next = *graph;
    CsArray reader = {.items = data + sizeof header, .count = length - sizeof header};
    next.id = cs_wire_name(&reader);
    next.unit = cs_wire_text(&reader);
    CsArray calls, channels;
    if (!next.id || !next.unit || !read_name(&reader, "TemperatureSample") ||
        !read_name(&reader, "temperature") || !read_name(&reader, "f32") ||
        !read_name(&reader, "valid") || !read_name(&reader, "bool") ||
        !cs_wire_u16(&reader, &next.domain_count) || !next.domain_count ||
        !cs_wire_u16(&reader, &next.input_count) || !cs_wire_u16(&reader, &next.output_count) ||
        !cs_wire_u16(&reader, &next.call_count) || !next.call_count || next.call_count != target_count ||
        !cs_wire_u16(&reader, &next.local_channel_count) || !cs_wire_u16(&reader, &next.channel_count))
        return false;
    if (next.local_channel_count > next.channel_count ||
        next.call_count > next.call_capacity || next.channel_count > next.channel_capacity ||
        (next.channel_count && !next.channels) || call_slot(&next, next.call_count) >= UINT16_MAX ||
        call_slot(&next, next.call_count) > next.signal_capacity) return false;
    if (!cs_wire_block(&reader, &next.domains) || !cs_wire_block(&reader, &next.inputs) ||
        !cs_wire_block(&reader, &next.outputs) || !cs_wire_block(&reader, &calls) ||
        !cs_wire_block(&reader, &channels) || reader.count || !valid_metadata(&next)) return false;
    if (!load_plan(&next, targets, calls, channels, false) ||
        !load_plan(&next, targets, calls, channels, true))
        return false;

    for (size_t i = 0; i < call_slot(&next, next.call_count); ++i) {
        next.signals[i] = (CsTemperatureSample){0};
    }
    *graph = next;
    return true;
}

static bool input_slot(const CsTemperatureGraph *graph, const char *port, uint16_t *slot) {
    if (!graph || !graph->id || !port) return false;
    CsArray inputs = graph->inputs;
    for (uint16_t i = 0; i < graph->input_count; ++i) {
        const char *name = cs_wire_name(&inputs);
        if (name && strcmp(name, port) == 0) {
            *slot = i;
            return true;
        }
    }
    return false;
}

static CsTemperatureChannel *inbound_channel(const CsTemperatureGraph *graph, uint16_t slot) {
    for (size_t i = graph->local_channel_count; i < graph->channel_count; ++i) {
        CsTemperatureChannel *link = &graph->channels[i];
        if (link->direction == CS_TEMPERATURE_INBOUND_ZOH && link->destination_slot == slot)
            return link;
    }
    return NULL;
}

bool cs_temperature_graph_receive(CsTemperatureGraph *graph, const char *port,
                                  const uint8_t *data, size_t length) {
    uint16_t slot;
    if (!input_slot(graph, port, &slot)) return false;
    CsTemperatureChannel *link = inbound_channel(graph, slot);
    return link && cs_temperature_sample_decode(data, length, &link->held);
}

bool cs_temperature_graph_set_input(CsTemperatureGraph *graph, const char *port,
                                    CsTemperatureSample sample) {
    uint16_t slot;
    if (!isfinite(sample.temperature) || !input_slot(graph, port, &slot) || inbound_channel(graph, slot))
        return false;
    graph->signals[slot] = sample;
    return true;
}

bool cs_temperature_graph_step(CsTemperatureGraph *graph, uint16_t domain, float dt) {
    if (!graph || !graph->id || domain >= graph->domain_count)
        return false;

    CsArray domains = graph->domains;
    CsGraphDomain description;
    for (size_t i = 0; i <= domain; ++i) {
        if (!cs_graph_read_domain(&domains, &description)) return false;
    }
    if (!(description.flags & CS_GRAPH_LOCAL)) return false;
    if (!cs_graph_resolve_dt(&description, dt, true, &dt)) return false;

    const size_t bytes = call_slot(graph, graph->call_count) * sizeof *graph->signals;
    memcpy(graph->pending, graph->signals, bytes);
    for (size_t i = 0; i < graph->channel_count; ++i) {
        const CsTemperatureChannel *link = &graph->channels[i];
        if (link->direction != CS_TEMPERATURE_OUTBOUND_ZOH && link->consumer_domain == domain)
            graph->pending[link->destination_slot] = link->held;
    }
    for (size_t i = 0; i < graph->call_count; ++i) {
        const CsTemperatureCall *call = &graph->calls[i];
        if (call->domain != domain) continue;
        CsTemperatureSample output = {0};
        if (!call->target.step(call->target.context, &graph->pending[call->input_slot], dt, &output) ||
            !isfinite(output.temperature)) return false;
        graph->pending[call_slot(graph, i)] = output;
    }

    for (size_t i = 0; i < graph->channel_count; ++i) {
        CsTemperatureChannel *link = &graph->channels[i];
        if (link->direction != CS_TEMPERATURE_INBOUND_ZOH && link->producer_domain == domain)
            link->held = graph->pending[link->source_slot];
    }
    memcpy(graph->signals, graph->pending, bytes);
    return true;
}

bool cs_temperature_graph_output(const CsTemperatureGraph *graph, const char *port,
                                 CsTemperatureSample *sample) {
    if (!graph || !graph->id || !port || !sample) return false;
    CsArray outputs = graph->outputs;
    for (size_t i = 0; i < graph->output_count; ++i) {
        const char *name = cs_wire_name(&outputs);
        uint16_t slot;
        if (!name || !cs_wire_u16(&outputs, &slot)) return false;
        if (strcmp(name, port) == 0) {
            *sample = graph->signals[slot];
            return true;
        }
    }
    return false;
}
