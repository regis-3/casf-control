/* Load a scalar .csn v4 table into a C execution session.
 * The caller supplies node targets, plan storage, and working buffers. The
 * loaded plan borrows names from the schema bytes.
 */

#ifndef CS_SCHEMA_SESSION_H
#define CS_SCHEMA_SESSION_H

#include "cs_node_graph.h"
#include "cs_pipeline.h"

typedef struct {
    CsInstruction *instructions;
    uint32_t *domain_rows;
    size_t instruction_capacity;
    CsDomainDesc *domains;
    size_t domain_capacity;
    const char **signal_names;
    float *pool;
    float *pending_pool;
    size_t slot_capacity;
    uint32_t *input_slots;
    size_t input_capacity;
    uint32_t *output_slots;
    size_t output_capacity;
    CsCdcDesc *channels;
    CsCdcState *states;
    CsCdcState *pending_states;
    size_t channel_capacity;
    float *fifo;
    uint32_t fifo_capacity;
} CsSchemaStorage;

typedef struct {
    CsExecutionSession execution;
    CsExecutionPlan plan;
    const char *model;
    const char *unit;
    CsArray boundary_cdc;
    CsArray output_ports;
} CsSchemaSession;

/* Load .csn v4 between ticks. Supply one static leaf target per instruction, in
 * domain and execution order. Payload and storage must outlive the session.
 * Use separate staging storage and targets to replace a live configuration. */
bool cs_schema_session_load(CsSchemaSession *session, const uint8_t *data, size_t length,
                            const CsNodeTarget *targets, size_t target_count,
                            const CsSchemaStorage *storage);


/* Resolve a model port name to its instruction-pool slot. */
bool cs_schema_session_port(const CsSchemaSession *session, bool output, const char *name, uint32_t *slot);

#endif
