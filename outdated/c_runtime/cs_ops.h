#ifndef CS_OPS_H
#define CS_OPS_H

#include <stdint.h>
#include "cs_operator_catalog.h"

typedef enum {
    CS_RULE_GE, CS_RULE_GT, CS_RULE_LE, CS_RULE_LT, CS_RULE_LE_FIELD
} CsRuleKind;

#define CS_OP_FLAG_DELAY 1u

typedef struct {
    uint32_t index;
    CsRuleKind kind;
    uint32_t other_index;
    float bound;
} CsOpRule;

/* A tick owns one mutable pool. Views describe how this operator uses its slots. */
typedef struct {
    const float *pool;
    const uint32_t *slots;
} CsOpInputs;

typedef struct {
    const float *pool;
    const uint32_t *slots;
} CsOpParameters;

typedef struct {
    const float *pool;
    const uint32_t *slots;
} CsOpState;

typedef struct {
    float *pool;
    const uint32_t *slots;
} CsOpOutputs;

typedef struct {
    float dt;
    CsOpInputs inputs;
    CsOpParameters parameters;
    CsOpState state;
    CsOpOutputs outputs;
    float *next_state;
} CsOpContext;

static inline float cs_op_input(const CsOpContext *ctx, uint32_t port) {
    return ctx->inputs.pool[ctx->inputs.slots[port]];
}

static inline float cs_op_parameter(const CsOpContext *ctx, uint32_t field) {
    return ctx->parameters.pool[ctx->parameters.slots[field]];
}

static inline float cs_op_state(const CsOpContext *ctx, uint32_t field) {
    return ctx->state.pool[ctx->state.slots[field]];
}

static inline void cs_op_set_output(const CsOpContext *ctx, uint32_t port, float value) {
    ctx->outputs.pool[ctx->outputs.slots[port]] = value;
}

typedef void (*CsOpStep)(const CsOpContext *ctx);

typedef struct {
    uint32_t input_count;
    uint32_t output_count;
    uint32_t config_count;
    uint32_t state_count;
    CsOpStep step;
    const CsOpRule *rules;
    uint32_t rule_count;
    uint32_t flags;
} CsOpSpec;

extern const CsOpSpec cs_ops[CS_OP_COUNT];

#endif
