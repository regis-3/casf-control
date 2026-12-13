/* Scalar graph API for .csn v2 and shared wire metadata readers.
 * The application supplies node and call storage and handles transport for
 * the boundary CDC records.
 */

#ifndef CS_NODE_GRAPH_H
#define CS_NODE_GRAPH_H

#include "cs_cdc.h"
#include "cs_node.h"

enum { CS_GRAPH_DEFAULT_DT = 1, CS_GRAPH_MIN_DT = 2, CS_GRAPH_MAX_DT = 4, CS_GRAPH_LOCAL = 8 };

typedef struct {
    const char *name;
    const char *mode;
    uint8_t flags;
    float dt;
    float min_dt;
    float max_dt;
} CsGraphDomain;

typedef struct {
    bool outbound;
    uint16_t port;
    uint16_t producer_domain;
    uint16_t consumer_domain;
    CsCdcMode mode;
    uint32_t capacity;
    float init;
    const char *source;
    const char *destination;
} CsGraphBoundary;

typedef struct {
    CsNode *node;
    uint16_t domain;
    uint16_t inputs[2];
    float value;
    float pending;
} CsGraphCall;

typedef struct {
    CsPipeline *root;
    CsGraphCall *calls;
    CsArray domains;
    CsArray boundary_cdc;
    CsArray input_ports;
    CsArray output_ports;
    uint16_t domain_count;
    uint16_t input_count;
    uint16_t output_count;
    uint16_t call_count;
    const char *unit;
} CsNodeGraph;

/* Load .csn v2 into a root and ordered leaf targets with caller-owned call storage.
 * Keep data immutable while the graph is active. Load between ticks. */
bool cs_node_graph_load(CsNodeGraph *graph, const uint8_t *data, size_t length,
                        const CsNodeTarget *targets, size_t target_count,
                        CsGraphCall *calls, size_t call_capacity);

/* Iterate over copies of graph.domains and graph.boundary_cdc. */
bool cs_graph_read_domain(CsArray *reader, CsGraphDomain *domain);
bool cs_graph_resolve_dt(const CsGraphDomain *domain, float dt, bool has_dt, float *resolved);
bool cs_graph_read_boundary(CsArray *reader, CsGraphBoundary *boundary);
const char *cs_node_graph_port(const CsNodeGraph *graph, bool output, uint16_t port);

/* The caller supplies all graph inputs in port order and owns every boundary channel.
 * Only calls in the selected domain run. Outputs are published on success. */
bool cs_node_graph_step(CsNodeGraph *graph, uint16_t domain, float dt, bool has_dt,
                        const float *inputs, size_t input_count,
                        float *outputs, size_t output_count);

#endif
