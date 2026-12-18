#ifndef CS_EXPRESSION_H
#define CS_EXPRESSION_H

#include <stdbool.h>
#include <stdint.h>

#include "cs_nodes.h"
#include "cs_value.h"

#define CS_EXPRESSION_MAX_INSTRUCTIONS 128u
#define CS_EXPRESSION_MAX_STACK 32u

typedef enum {
    CS_EXPR_END = 0,
    CS_EXPR_PUSH_F32,
    CS_EXPR_LOAD_F32,
    CS_EXPR_ADD,
    CS_EXPR_SUB,
    CS_EXPR_MUL,
    CS_EXPR_DIV,
    CS_EXPR_POW,
    CS_EXPR_MOD,
    CS_EXPR_NEG,
    CS_EXPR_POS,
    CS_EXPR_NOT,
    CS_EXPR_CMP_EQ,
    CS_EXPR_CMP_NE,
    CS_EXPR_CMP_LT,
    CS_EXPR_CMP_LE,
    CS_EXPR_CMP_GT,
    CS_EXPR_CMP_GE,
    CS_EXPR_BOOL_AND,
    CS_EXPR_BOOL_OR,
    CS_EXPR_JUMP_IF_FALSE,
    CS_EXPR_JUMP,
    CS_EXPR_CALL
} CsExpressionOpcode;

typedef enum {
    CS_EXPR_FN_ABS,
    CS_EXPR_FN_MIN,
    CS_EXPR_FN_MAX,
    CS_EXPR_FN_SQRT,
    CS_EXPR_FN_EXP,
    CS_EXPR_FN_LOG,
    CS_EXPR_FN_LOG10,
    CS_EXPR_FN_SIN,
    CS_EXPR_FN_COS,
    CS_EXPR_FN_TAN,
    CS_EXPR_FN_ASIN,
    CS_EXPR_FN_ACOS,
    CS_EXPR_FN_ATAN,
    CS_EXPR_FN_ATAN2,
    CS_EXPR_FN_SINH,
    CS_EXPR_FN_COSH,
    CS_EXPR_FN_TANH,
    CS_EXPR_FN_ASINH,
    CS_EXPR_FN_ACOSH,
    CS_EXPR_FN_ATANH,
    CS_EXPR_FN_FLOOR,
    CS_EXPR_FN_CEIL,
    CS_EXPR_FN_FMOD
} CsExpressionFunction;

/* Pack function id and argument count into one instruction operand. */
#define CS_EXPR_CALL_ARGUMENT(function, count) \
    ((uint16_t)((((uint16_t)(function)) << 8) | ((uint16_t)(count) & UINT16_C(0xff))))

typedef struct {
    uint8_t opcode;
    uint8_t reserved;
    uint16_t argument;
    float constant;
} CsExpressionInstruction;

typedef struct {
    const CsExpressionInstruction *instructions;
    uint16_t instruction_count;
    uint8_t max_stack;
} CsExpressionProgram;

typedef struct {
    CsNode node;
    const CsExpressionProgram *program;
} CsExpressionNode;

/* Evaluate one bounded scalar program without allocating memory. */
bool cs_expression_eval(const CsExpressionProgram *program,
                        const float *inputs, uint16_t input_count,
                        CsValue *result);

/* Node ABI adapter. The node type supplies input_count and port contracts. */
CsValue cs_expression_node_step(CsNode *node, const CsValue *inputs, float dt);

#endif
