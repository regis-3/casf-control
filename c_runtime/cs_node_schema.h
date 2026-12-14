/* Load a typed .csn table into a C execution session.
 * The caller supplies node targets, plan storage, and working buffers. The
 * loaded plan borrows names from the schema bytes.
 */

#ifndef CS_NODE_SCHEMA_H
#define CS_NODE_SCHEMA_H

#include "cs_execution.h"


typedef struct {
    const void *items;
    size_t count;
} CsArray;

typedef struct {
    CsArray params;
    CsArray initial_state;
} CsNodeConfig;

typedef struct {
    const char *name;
    size_t size;
    const CsNodeType *type;
    /* With node == NULL, validate the configuration without applying it. */
    bool (*init)(CsNode *node, const CsNodeConfig *config);
    bool (*has_parameter)(const char *name);
    /* Return a live float parameter by its schema field name, or NULL. */
    float *(*parameter)(CsNode *node, const char *name);
} CsNodeSchema;

typedef struct {
    CsNode *node;
    const CsNodeSchema *schema;
    size_t size;
} CsNodeTarget;

typedef struct {
    CsInstruction *instructions;
    uint32_t *domain_rows;
    size_t instruction_capacity;
    CsDomainDesc *domains;
    size_t domain_capacity;
    const char **signal_names;
    CsValueType *slot_types;
    CsValue *pool;
    CsValue *pending_pool;
    size_t slot_capacity;
    uint32_t *input_slots;
    size_t input_capacity;
    uint32_t *output_slots;
    size_t output_capacity;
    CsCdcDesc *channels;
    CsCdcState *states;
    CsCdcState *pending_states;
    size_t channel_capacity;
    CsValue *fifo;
    uint32_t fifo_capacity;
    CsFloatField *config;
    const char **config_names;
    size_t config_capacity;
} CsSchemaStorage;

typedef struct {
    CsExecutionSession execution;
    CsExecutionPlan plan;
    const char *model;
    const char *unit;
    CsArray boundary_cdc;
    CsArray output_ports;
} CsSchemaSession;

typedef struct {
    bool outbound;
    uint16_t port;
    uint16_t from_domain;
    uint16_t to_domain;
    CsCdcMode mode;
    uint32_t capacity;
    CsValue init;
    const char *from;
    const char *to;
} CsBoundary;

bool cs_schema_read_boundary(CsArray *reader, CsBoundary *boundary);

/* Load .csn v6 or v7 between ticks. Supply one static leaf target per node,
 * in domain and execution order. For v7, storage must also provide config,
 * config_names, and config_capacity sized for every parameter. Payload and
 * storage must outlive the session. Use separate staging storage and targets
 * to replace a live configuration. */
bool cs_schema_session_load(CsSchemaSession *session, const uint8_t *data, size_t length,
                            const CsNodeTarget *targets, size_t target_count,
                            const CsSchemaStorage *storage);


/* Resolve a model port name to its instruction-pool slot. */
bool cs_schema_session_port(const CsSchemaSession *session, bool output, const char *name, uint32_t *slot);
bool cs_schema_session_domain(const CsSchemaSession *session, const char *name, uint32_t *domain);

extern const CsNodeSchema CsPidSchema;
extern const CsNodeSchema CsGainSchema;
extern const CsNodeSchema CsSubtractorSchema;
extern const CsNodeSchema CsClampSchema;
extern const CsNodeSchema CsAdderSchema;
extern const CsNodeSchema CsIntegratorSchema;
extern const CsNodeSchema CsUnitDelaySchema;
extern const CsNodeSchema CsRelaySchema;
#define CS_DECLARE_MATH_SCHEMA(name) extern const CsNodeSchema Cs##name##Schema
CS_DECLARE_MATH_SCHEMA(Multiply);
CS_DECLARE_MATH_SCHEMA(Divide);
CS_DECLARE_MATH_SCHEMA(Modulo);
CS_DECLARE_MATH_SCHEMA(Power);
CS_DECLARE_MATH_SCHEMA(Minimum);
CS_DECLARE_MATH_SCHEMA(Maximum);
CS_DECLARE_MATH_SCHEMA(Atan2);
CS_DECLARE_MATH_SCHEMA(Negate);
CS_DECLARE_MATH_SCHEMA(Absolute);
CS_DECLARE_MATH_SCHEMA(SquareRoot);
CS_DECLARE_MATH_SCHEMA(Exponential);
CS_DECLARE_MATH_SCHEMA(NaturalLog);
CS_DECLARE_MATH_SCHEMA(Log10);
CS_DECLARE_MATH_SCHEMA(Sine);
CS_DECLARE_MATH_SCHEMA(Cosine);
CS_DECLARE_MATH_SCHEMA(Tangent);
CS_DECLARE_MATH_SCHEMA(ArcSine);
CS_DECLARE_MATH_SCHEMA(ArcCosine);
CS_DECLARE_MATH_SCHEMA(ArcTangent);
CS_DECLARE_MATH_SCHEMA(HyperbolicSine);
CS_DECLARE_MATH_SCHEMA(HyperbolicCosine);
CS_DECLARE_MATH_SCHEMA(HyperbolicTangent);
CS_DECLARE_MATH_SCHEMA(InverseHyperbolicSine);
CS_DECLARE_MATH_SCHEMA(InverseHyperbolicCosine);
CS_DECLARE_MATH_SCHEMA(InverseHyperbolicTangent);
CS_DECLARE_MATH_SCHEMA(Floor);
CS_DECLARE_MATH_SCHEMA(Ceil);
CS_DECLARE_MATH_SCHEMA(Sign);
#undef CS_DECLARE_MATH_SCHEMA
extern const CsNodeSchema CsMultiplexerSchema;
extern const CsNodeSchema CsLessThanSchema;
extern const CsNodeSchema CsLessThanOrEqualSchema;
extern const CsNodeSchema CsEqualSchema;
extern const CsNodeSchema CsNotEqualSchema;
extern const CsNodeSchema CsGreaterThanSchema;
extern const CsNodeSchema CsGreaterThanOrEqualSchema;
extern const CsNodeSchema CsBooleanAndSchema;
extern const CsNodeSchema CsBooleanOrSchema;
extern const CsNodeSchema CsBooleanNotSchema;

#endif
