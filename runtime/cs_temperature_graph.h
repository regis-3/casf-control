/* Typed .csn v3 graph API for TemperatureSample and ZOH.
 * Each slot and channel holds temperature and validity together. The
 * application supplies callbacks, storage, and the domain tick order.
 */

#ifndef CS_TEMPERATURE_GRAPH_H
#define CS_TEMPERATURE_GRAPH_H

#include "cs_node.h"

#define CS_TEMPERATURE_SAMPLE_WIRE_SIZE 5u

typedef struct {
    float temperature;
    bool valid;
} CsTemperatureSample;

typedef struct {
    const char *type;
    const void *context;
    bool (*step)(const void *context, const CsTemperatureSample *input,
                 float dt, CsTemperatureSample *output);
} CsTemperatureTarget;

typedef struct {
    const char *path;
    CsTemperatureTarget target;
    uint16_t domain;
    uint16_t input_slot;
} CsTemperatureCall;

typedef enum {
    CS_TEMPERATURE_LOCAL_ZOH,
    CS_TEMPERATURE_INBOUND_ZOH,
    CS_TEMPERATURE_OUTBOUND_ZOH,
} CsTemperatureDirection;

typedef struct {
    CsTemperatureDirection direction;
    uint16_t source_slot, destination_slot;
    uint16_t producer_domain, consumer_domain;
    const char *source, *destination;
    CsTemperatureSample held;
} CsTemperatureChannel;

typedef struct {
    CsTemperatureSample *signals;
    CsTemperatureSample *pending;
    size_t signal_capacity;
    CsTemperatureCall *calls;
    size_t call_capacity;
    CsTemperatureChannel *channels;
    size_t channel_capacity;

    const char *id;
    const char *unit;
    CsArray domains;
    CsArray inputs;
    CsArray outputs;
    uint16_t domain_count;
    uint16_t input_count;
    uint16_t output_count;
    uint16_t call_count;
    uint16_t local_channel_count;
    uint16_t channel_count;
} CsTemperatureGraph;

bool cs_temperature_sample_decode(const uint8_t *data, size_t length, CsTemperatureSample *sample);

/* Initialize signals, pending, calls and channels with separate caller-owned storage.
 * Keep schema bytes alive while loaded. Use one owner for receive and step.
 * Typed callbacks compute one output without changing persistent state. */
bool cs_temperature_graph_load(CsTemperatureGraph *graph, const uint8_t *data, size_t length,
                               const CsTemperatureTarget *targets, size_t target_count);
bool cs_temperature_graph_receive(CsTemperatureGraph *graph, const char *port,
                                  const uint8_t *data, size_t length);
bool cs_temperature_graph_set_input(CsTemperatureGraph *graph, const char *port,
                                    CsTemperatureSample sample);
bool cs_temperature_graph_step(CsTemperatureGraph *graph, uint16_t domain, float dt);
bool cs_temperature_graph_output(const CsTemperatureGraph *graph, const char *port,
                                 CsTemperatureSample *sample);

#endif
