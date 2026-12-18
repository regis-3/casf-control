#include "cs_expression.h"

#include <math.h>

static bool push(CsValue *stack, uint8_t *depth, uint8_t limit, CsValue value)
{
    if (*depth >= limit || *depth >= CS_EXPRESSION_MAX_STACK) return false;
    stack[(*depth)++] = value;
    return true;
}

static bool pop(CsValue *stack, uint8_t *depth, CsValue *value)
{
    if (!*depth || !value) return false;
    *value = stack[--*depth];
    return true;
}

static bool pop_f32(CsValue *stack, uint8_t *depth, float *value)
{
    CsValue sample;
    if (!pop(stack, depth, &sample) || sample.type != CS_VALUE_F32 ||
        !isfinite(sample.as.scalar.f32)) return false;
    *value = sample.as.scalar.f32;
    return true;
}

static bool pop_bool(CsValue *stack, uint8_t *depth, bool *value)
{
    CsValue sample;
    if (!pop(stack, depth, &sample) || sample.type != CS_VALUE_BOOL) return false;
    *value = sample.as.scalar.boolean;
    return true;
}

static bool binary_f32(CsValue *stack, uint8_t *depth, uint8_t opcode)
{
    float right, left, value;
    if (!pop_f32(stack, depth, &right) || !pop_f32(stack, depth, &left)) return false;
    switch (opcode) {
        case CS_EXPR_ADD: value = left + right; break;
        case CS_EXPR_SUB: value = left - right; break;
        case CS_EXPR_MUL: value = left * right; break;
        case CS_EXPR_DIV: value = left / right; break;
        case CS_EXPR_POW: value = powf(left, right); break;
        case CS_EXPR_MOD: value = fmodf(left, right); break;
        default: return false;
    }
    return isfinite(value) && push(stack, depth, CS_EXPRESSION_MAX_STACK, cs_f32(value));
}

static bool compare_f32(CsValue *stack, uint8_t *depth, uint8_t opcode)
{
    float right, left;
    if (!pop_f32(stack, depth, &right) || !pop_f32(stack, depth, &left)) return false;
    bool value;
    switch (opcode) {
        case CS_EXPR_CMP_EQ: value = left == right; break;
        case CS_EXPR_CMP_NE: value = left != right; break;
        case CS_EXPR_CMP_LT: value = left < right; break;
        case CS_EXPR_CMP_LE: value = left <= right; break;
        case CS_EXPR_CMP_GT: value = left > right; break;
        case CS_EXPR_CMP_GE: value = left >= right; break;
        default: return false;
    }
    return push(stack, depth, CS_EXPRESSION_MAX_STACK, cs_bool(value));
}

static bool call_function(CsValue *stack, uint8_t *depth, uint8_t limit, uint16_t argument)
{
    const uint8_t count = (uint8_t)(argument & UINT16_C(0xff));
    const uint8_t function = (uint8_t)(argument >> 8);
    float args[CS_EXPRESSION_MAX_STACK];
    if (!count || count > CS_EXPRESSION_MAX_STACK || count > *depth) return false;
    for (uint8_t index = count; index; --index)
        if (!pop_f32(stack, depth, &args[index - 1u])) return false;
    float value;
    switch (function) {
        case CS_EXPR_FN_ABS: if (count != 1u) return false; value = fabsf(args[0]); break;
        case CS_EXPR_FN_MIN:
            if (count < 2u) return false;
            value = args[0];
            for (uint8_t i = 1u; i < count; ++i) value = fminf(value, args[i]);
            break;
        case CS_EXPR_FN_MAX:
            if (count < 2u) return false;
            value = args[0];
            for (uint8_t i = 1u; i < count; ++i) value = fmaxf(value, args[i]);
            break;
        case CS_EXPR_FN_SQRT: if (count != 1u) return false; value = sqrtf(args[0]); break;
        case CS_EXPR_FN_EXP: if (count != 1u) return false; value = expf(args[0]); break;
        case CS_EXPR_FN_LOG: if (count < 1u || count > 2u) return false;
            value = count == 1u ? logf(args[0]) : logf(args[0]) / logf(args[1]); break;
        case CS_EXPR_FN_LOG10: if (count != 1u) return false; value = log10f(args[0]); break;
        case CS_EXPR_FN_SIN: if (count != 1u) return false; value = sinf(args[0]); break;
        case CS_EXPR_FN_COS: if (count != 1u) return false; value = cosf(args[0]); break;
        case CS_EXPR_FN_TAN: if (count != 1u) return false; value = tanf(args[0]); break;
        case CS_EXPR_FN_ASIN: if (count != 1u) return false; value = asinf(args[0]); break;
        case CS_EXPR_FN_ACOS: if (count != 1u) return false; value = acosf(args[0]); break;
        case CS_EXPR_FN_ATAN: if (count != 1u) return false; value = atanf(args[0]); break;
        case CS_EXPR_FN_ATAN2: if (count != 2u) return false; value = atan2f(args[0], args[1]); break;
        case CS_EXPR_FN_SINH: if (count != 1u) return false; value = sinhf(args[0]); break;
        case CS_EXPR_FN_COSH: if (count != 1u) return false; value = coshf(args[0]); break;
        case CS_EXPR_FN_TANH: if (count != 1u) return false; value = tanhf(args[0]); break;
        case CS_EXPR_FN_ASINH: if (count != 1u) return false; value = asinhf(args[0]); break;
        case CS_EXPR_FN_ACOSH: if (count != 1u) return false; value = acoshf(args[0]); break;
        case CS_EXPR_FN_ATANH: if (count != 1u) return false; value = atanhf(args[0]); break;
        case CS_EXPR_FN_FLOOR: if (count != 1u) return false; value = floorf(args[0]); break;
        case CS_EXPR_FN_CEIL: if (count != 1u) return false; value = ceilf(args[0]); break;
        case CS_EXPR_FN_FMOD: if (count != 2u) return false; value = fmodf(args[0], args[1]); break;
        default: return false;
    }
    return isfinite(value) && push(stack, depth, limit, cs_f32(value));
}

bool cs_expression_eval(const CsExpressionProgram *program,
                        const float *inputs, uint16_t input_count,
                        CsValue *result)
{
    CsValue stack[CS_EXPRESSION_MAX_STACK];
    uint8_t depth = 0;
    uint16_t pc = 0;
    uint32_t steps = 0;
    if (!program || !program->instructions || !program->instruction_count || !result ||
        program->instruction_count > CS_EXPRESSION_MAX_INSTRUCTIONS ||
        !program->max_stack || program->max_stack > CS_EXPRESSION_MAX_STACK ||
        (!inputs && input_count)) return false;
    while (pc < program->instruction_count && steps++ <= CS_EXPRESSION_MAX_INSTRUCTIONS) {
        const CsExpressionInstruction instruction = program->instructions[pc];
        switch (instruction.opcode) {
            case CS_EXPR_END:
                return depth == 1u && (*result = stack[0], cs_value_valid(*result, result->type));
            case CS_EXPR_PUSH_F32:
                if (!isfinite(instruction.constant) ||
                    !push(stack, &depth, program->max_stack, cs_f32(instruction.constant))) return false;
                break;
            case CS_EXPR_LOAD_F32:
                if (instruction.argument >= input_count ||
                    !push(stack, &depth, program->max_stack, cs_f32(inputs[instruction.argument]))) return false;
                break;
            case CS_EXPR_ADD:
            case CS_EXPR_SUB:
            case CS_EXPR_MUL:
            case CS_EXPR_DIV:
            case CS_EXPR_POW:
            case CS_EXPR_MOD:
                if (!binary_f32(stack, &depth, instruction.opcode)) return false;
                break;
            case CS_EXPR_NEG:
            case CS_EXPR_POS: {
                float value;
                if (!pop_f32(stack, &depth, &value) ||
                    !push(stack, &depth, program->max_stack,
                          cs_f32(instruction.opcode == CS_EXPR_NEG ? -value : value))) return false;
                break;
            }
            case CS_EXPR_NOT: {
                bool value;
                if (!pop_bool(stack, &depth, &value) ||
                    !push(stack, &depth, program->max_stack, cs_bool(!value))) return false;
                break;
            }
            case CS_EXPR_CMP_EQ:
            case CS_EXPR_CMP_NE:
            case CS_EXPR_CMP_LT:
            case CS_EXPR_CMP_LE:
            case CS_EXPR_CMP_GT:
            case CS_EXPR_CMP_GE:
                if (!compare_f32(stack, &depth, instruction.opcode)) return false;
                break;
            case CS_EXPR_BOOL_AND:
            case CS_EXPR_BOOL_OR: {
                bool right, left;
                if (!pop_bool(stack, &depth, &right) || !pop_bool(stack, &depth, &left) ||
                    !push(stack, &depth, program->max_stack,
                          cs_bool(instruction.opcode == CS_EXPR_BOOL_AND ? left && right : left || right))) return false;
                break;
            }
            case CS_EXPR_JUMP_IF_FALSE: {
                bool condition;
                if (!pop_bool(stack, &depth, &condition) || instruction.argument <= pc ||
                    instruction.argument >= program->instruction_count)
                    return false;
                if (!condition) { pc = instruction.argument; continue; }
                break;
            }
            case CS_EXPR_JUMP:
                if (instruction.argument <= pc || instruction.argument >= program->instruction_count) return false;
                pc = instruction.argument;
                continue;
            case CS_EXPR_CALL:
                if (!call_function(stack, &depth, program->max_stack, instruction.argument)) return false;
                break;
            default:
                return false;
        }
        ++pc;
    }
    return false;
}

CsValue cs_expression_node_step(CsNode *base, const CsValue *inputs, float dt)
{
    CsExpressionNode *node = (CsExpressionNode *)base;
    float values[CS_MAX_NODE_INPUTS];
    CsValue result = cs_f32(NAN);
    (void)dt;
    if (!node || !node->program || !node->node.type ||
        (node->node.type->input_count && !inputs) ||
        node->node.type->input_count > CS_MAX_NODE_INPUTS) return result;
    for (uint32_t index = 0; index < node->node.type->input_count; ++index) {
        if (inputs[index].type != CS_VALUE_F32 || !isfinite(inputs[index].as.scalar.f32)) return result;
        values[index] = inputs[index].as.scalar.f32;
    }
    return cs_expression_eval(node->program, values,
                              (uint16_t)node->node.type->input_count, &result) ? result : cs_f32(NAN);
}
