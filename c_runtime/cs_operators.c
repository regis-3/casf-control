/* Built-in operators and their state updates. */

#include "cs_operators.h"

#include <math.h>

static CsValue pid_prepare(CsNode *node, const CsValue *inputs, float dt) {
    CsPid *pid = (CsPid *)node;
    pid->pending = pid->state;
    return cs_f32(cs_pid_step(inputs[0].as.scalar.f32, dt, &pid->params, &pid->pending));
}

static void pid_commit(CsNode *node) {
    CsPid *pid = (CsPid *)node;
    pid->state = pid->pending;
}

static CsValue pi_prepare(CsNode *node, const CsValue *inputs, float dt) {
    CsPi *pi = (CsPi *)node;
    pi->pending = pi->state;
    if (!isfinite(inputs[0].as.scalar.f32) || !isfinite(dt) || dt < 0.0f ||
        !isfinite(pi->params.kp) || !isfinite(pi->params.ki) ||
        !isfinite(pi->params.i_limit) || pi->params.i_limit < 0.0f ||
        !isfinite(pi->state.integral)) return cs_f32(NAN);
    if (dt > 0.0f) {
        float integral = pi->state.integral + inputs[0].as.scalar.f32 * pi->params.ki * dt;
        if (!isfinite(integral)) return cs_f32(NAN);
        pi->pending.integral = fmaxf(-pi->params.i_limit, fminf(pi->params.i_limit, integral));
    }
    return cs_f32(pi->params.kp * inputs[0].as.scalar.f32 + pi->pending.integral);
}

static void pi_commit(CsNode *node) {
    CsPi *pi = (CsPi *)node;
    pi->state = pi->pending;
}

static CsValue pd_node_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    const CsPd *pd = (const CsPd *)node;
    return cs_f32(pd->params.kp * inputs[0].as.scalar.f32 +
                  pd->params.kd * inputs[1].as.scalar.f32);
}

static CsValue truncate_i32_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    const float value = inputs[0].as.scalar.f32;
    if (!isfinite(value) || value < -2147483648.0f || value > 2147483647.0f) return cs_i32(0);
    return cs_i32((int32_t)value);
}

float cs_gain_step(const CsGain *gain, float input) {
    return input * gain->k;
}

static CsValue gain_node_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    return cs_f32(cs_gain_step((const CsGain *)node, inputs[0].as.scalar.f32));
}

static CsValue constant_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)inputs;
    (void)dt;
    return cs_f32(((const CsConstant *)node)->value);
}

static CsValue subtractor_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return cs_f32(inputs[0].as.scalar.f32 - inputs[1].as.scalar.f32);
}

static CsValue clamp_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    const float limit = ((const CsClamp *)node)->limit;
    return cs_f32(fmaxf(-limit, fminf(limit, inputs[0].as.scalar.f32)));
}

static CsValue adder_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return cs_f32(inputs[0].as.scalar.f32 + inputs[1].as.scalar.f32);
}

static CsValue integrator_step(CsNode *node, const CsValue *inputs, float dt) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->pending = integrator->state.val + inputs[0].as.scalar.f32 * integrator->gain * dt;
    return cs_f32(integrator->pending);
}

static void integrator_commit(CsNode *node) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->state.val = integrator->pending;
}

static CsValue derivative_step(CsNode *node, const CsValue *inputs, float dt) {
    CsDerivative *derivative = (CsDerivative *)node;
    derivative->pending = derivative->state;
    if (!isfinite(inputs[0].as.scalar.f32) || !isfinite(dt)) return cs_f32(NAN);
    if (dt <= 0.0f) return cs_f32(0.0f);
    float result = 0.0f;
    if (derivative->state.first != 0.0f) {
        derivative->pending.first = 0.0f;
    } else {
        result = (inputs[0].as.scalar.f32 - derivative->state.prev) / dt;
    }
    derivative->pending.prev = inputs[0].as.scalar.f32;
    return cs_f32(result);
}

static void derivative_commit(CsNode *node) {
    CsDerivative *derivative = (CsDerivative *)node;
    derivative->state = derivative->pending;
}

static CsValue time_scale_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    if (!isfinite(inputs[0].as.scalar.f32) || !isfinite(dt) || dt < 0.0f) return cs_f32(NAN);
    return cs_f32(inputs[0].as.scalar.f32 * dt);
}

static CsValue unit_delay_previous(const CsNode *node) {
    return cs_f32(((const CsUnitDelay *)node)->state.prev);
}

static CsValue unit_delay_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    ((CsUnitDelay *)node)->pending = inputs[0].as.scalar.f32;
    return unit_delay_previous(node);
}

static void unit_delay_commit(CsNode *node) {
    CsUnitDelay *delay = (CsUnitDelay *)node;
    delay->state.prev = delay->pending;
}

float cs_pid_step(float error, float dt, const CsPidParams *params, CsPidState *state) {
    if (!isfinite(error) || !isfinite(dt) || dt < 0.0f ||
        !isfinite(params->kp) || !isfinite(params->ki) || !isfinite(params->kd) ||
        !isfinite(params->i_limit) || params->i_limit < 0.0f ||
        !isfinite(params->d_tau) || params->d_tau < 0.0f ||
        !isfinite(state->integral) || !isfinite(state->previous_error) ||
        !isfinite(state->derivative)) {
        return NAN;
    }

    CsPidState next = *state;
    if (dt > 0.0f) {
        const float integral = state->integral + error * params->ki * dt;
        if (!isfinite(integral)) return NAN;
        next.integral = fmaxf(-params->i_limit, fminf(params->i_limit, integral));
        next.previous_error = error;
        next.derivative = 0.0f;
        if (params->kd != 0.0f) {
            const float filter_time = params->d_tau + dt;
            if (!isfinite(filter_time)) return NAN;
            const float slope = (error - state->previous_error) / dt;
            const float alpha = dt / filter_time;
            next.derivative = state->derivative + alpha * (slope - state->derivative);
        }
    }

    const float output = params->kp * error + next.integral + params->kd * next.derivative;
    if (!isfinite(next.derivative) || !isfinite(output)) return NAN;
    *state = next;
    return output;
}

static CsValue relay_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return inputs[0];
}

static CsValue math_result(float value) {
    return cs_f32(isfinite(value) ? value : NAN);
}

#define CS_UNARY_MATH(name, function) \
    static CsValue name##_step(CsNode *node, const CsValue *inputs, float dt) { \
        (void)node; (void)dt; \
        return math_result(function(inputs[0].as.scalar.f32)); \
    } \
    const CsNodeType Cs##name##Type = { \
        .sample_type = CS_VALUE_F32, .input_count = 1, .step = name##_step, \
    }

#define CS_BINARY_MATH(name, function) \
    static CsValue name##_step(CsNode *node, const CsValue *inputs, float dt) { \
        (void)node; (void)dt; \
        return math_result(function(inputs[0].as.scalar.f32, inputs[1].as.scalar.f32)); \
    } \
    const CsNodeType Cs##name##Type = { \
        .sample_type = CS_VALUE_F32, .input_count = 2, .step = name##_step, \
    }

static float cs_op_multiply(float left, float right) { return left * right; }
static float cs_op_divide(float left, float right) { return left / right; }
static float cs_op_minimum(float left, float right) { return fminf(left, right); }
static float cs_op_maximum(float left, float right) { return fmaxf(left, right); }

CS_BINARY_MATH(Multiply, cs_op_multiply);
CS_BINARY_MATH(Divide, cs_op_divide);
CS_BINARY_MATH(Modulo, fmodf);
CS_BINARY_MATH(Power, powf);
CS_BINARY_MATH(Minimum, cs_op_minimum);
CS_BINARY_MATH(Maximum, cs_op_maximum);
CS_BINARY_MATH(Atan2, atan2f);
CS_UNARY_MATH(Negate, -);
CS_UNARY_MATH(Absolute, fabsf);
CS_UNARY_MATH(SquareRoot, sqrtf);
CS_UNARY_MATH(Exponential, expf);
CS_UNARY_MATH(NaturalLog, logf);
CS_UNARY_MATH(Log10, log10f);
CS_UNARY_MATH(Sine, sinf);
CS_UNARY_MATH(Cosine, cosf);
CS_UNARY_MATH(Tangent, tanf);
CS_UNARY_MATH(ArcSine, asinf);
CS_UNARY_MATH(ArcCosine, acosf);
CS_UNARY_MATH(ArcTangent, atanf);
CS_UNARY_MATH(HyperbolicSine, sinhf);
CS_UNARY_MATH(HyperbolicCosine, coshf);
CS_UNARY_MATH(HyperbolicTangent, tanhf);
CS_UNARY_MATH(InverseHyperbolicSine, asinhf);
CS_UNARY_MATH(InverseHyperbolicCosine, acoshf);
CS_UNARY_MATH(InverseHyperbolicTangent, atanhf);
CS_UNARY_MATH(Floor, floorf);
CS_UNARY_MATH(Ceil, ceilf);
static float cs_op_sign(float value) { return (value > 0.0f) - (value < 0.0f); }
CS_UNARY_MATH(Sign, cs_op_sign);

#undef CS_UNARY_MATH
#undef CS_BINARY_MATH

static const CsValueType multiplexer_inputs[] = {CS_VALUE_F32, CS_VALUE_F32, CS_VALUE_BOOL};
static CsValue multiplexer_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return inputs[2].as.scalar.boolean ? inputs[1] : inputs[0];
}
const CsNodeType CsMultiplexerType = {
    .sample_type = CS_VALUE_EMPTY, .input_count = 3, .step = multiplexer_step,
    .input_types = multiplexer_inputs, .output_type = CS_VALUE_F32,
};

#define CS_COMPARE(name, operation) \
    static const CsValueType name##_inputs[] = {CS_VALUE_F32, CS_VALUE_F32}; \
    static CsValue name##_step(CsNode *node, const CsValue *inputs, float dt) { \
        (void)node; (void)dt; \
        return cs_bool(inputs[0].as.scalar.f32 operation inputs[1].as.scalar.f32); \
    } \
    const CsNodeType Cs##name##Type = { \
        .sample_type = CS_VALUE_EMPTY, .input_count = 2, .step = name##_step, \
        .input_types = name##_inputs, .output_type = CS_VALUE_BOOL, \
    }

CS_COMPARE(LessThan, <);
CS_COMPARE(LessThanOrEqual, <=);
CS_COMPARE(Equal, ==);
CS_COMPARE(NotEqual, !=);
CS_COMPARE(GreaterThan, >);
CS_COMPARE(GreaterThanOrEqual, >=);
#undef CS_COMPARE

static const CsValueType boolean_binary_inputs[] = {CS_VALUE_BOOL, CS_VALUE_BOOL};
static CsValue boolean_and_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node; (void)dt;
    return cs_bool(inputs[0].as.scalar.boolean && inputs[1].as.scalar.boolean);
}
static CsValue boolean_or_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node; (void)dt;
    return cs_bool(inputs[0].as.scalar.boolean || inputs[1].as.scalar.boolean);
}
static CsValue boolean_not_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node; (void)dt;
    return cs_bool(!inputs[0].as.scalar.boolean);
}
const CsNodeType CsBooleanAndType = {
    .sample_type = CS_VALUE_EMPTY, .input_count = 2, .step = boolean_and_step,
    .input_types = boolean_binary_inputs, .output_type = CS_VALUE_BOOL,
};
const CsNodeType CsBooleanOrType = {
    .sample_type = CS_VALUE_EMPTY, .input_count = 2, .step = boolean_or_step,
    .input_types = boolean_binary_inputs, .output_type = CS_VALUE_BOOL,
};
static const CsValueType boolean_not_inputs[] = {CS_VALUE_BOOL};
const CsNodeType CsBooleanNotType = {
    .sample_type = CS_VALUE_EMPTY, .input_count = 1, .step = boolean_not_step,
    .input_types = boolean_not_inputs, .output_type = CS_VALUE_BOOL,
};

const CsNodeType CsPidType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = pid_prepare,
    .commit = pid_commit,
};

const CsNodeType CsPiType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = pi_prepare,
    .commit = pi_commit,
};

const CsNodeType CsPdType = {
    .sample_type = CS_VALUE_EMPTY,
    .input_count = 2,
    .step = pd_node_step,
    .input_types = (const CsValueType[]){CS_VALUE_F32, CS_VALUE_F32},
    .output_type = CS_VALUE_F32,
};

const CsNodeType CsTruncateI32Type = {
    .sample_type = CS_VALUE_EMPTY,
    .input_count = 1,
    .step = truncate_i32_step,
    .input_types = (const CsValueType[]){CS_VALUE_F32},
    .output_type = CS_VALUE_I32,
};

const CsNodeType CsGainType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = gain_node_step,
};

const CsNodeType CsConstantType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 0,
    .step = constant_step,
};

const CsNodeType CsSubtractorType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 2,
    .step = subtractor_step,
};

const CsNodeType CsClampType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = clamp_step,
};

const CsNodeType CsAdderType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 2,
    .step = adder_step,
};

const CsNodeType CsIntegratorType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = integrator_step,
    .commit = integrator_commit,
};

const CsNodeType CsDerivativeType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = derivative_step,
    .commit = derivative_commit,
};

const CsNodeType CsTimeScaleType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = time_scale_step,
};

const CsNodeType CsUnitDelayType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = unit_delay_step,
    .commit = unit_delay_commit,
    .previous_output = unit_delay_previous,
};

const CsNodeType CsRelayType = {
    .sample_type = CS_VALUE_EMPTY,
    .input_count = 1,
    .step = relay_step,
};
