/* Built-in operators and their state updates. */

#include "cs_operators.h"

#include <math.h>

static CsValue pid_prepare(CsNode *node, const CsValue *inputs, float dt) {
    CsPid *pid = (CsPid *)node;
    pid->pending = pid->state;
    return cs_f32(cs_pid_step(inputs[0].as.f32, dt, &pid->params, &pid->pending));
}

static void pid_commit(CsNode *node) {
    CsPid *pid = (CsPid *)node;
    pid->state = pid->pending;
}

float cs_gain_step(const CsGain *gain, float input) {
    return input * gain->k;
}

static CsValue gain_node_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    return cs_f32(cs_gain_step((const CsGain *)node, inputs[0].as.f32));
}

static CsValue subtractor_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return cs_f32(inputs[0].as.f32 - inputs[1].as.f32);
}

static CsValue clamp_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    const float limit = ((const CsClamp *)node)->limit;
    return cs_f32(fmaxf(-limit, fminf(limit, inputs[0].as.f32)));
}

static CsValue adder_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return cs_f32(inputs[0].as.f32 + inputs[1].as.f32);
}

static CsValue integrator_step(CsNode *node, const CsValue *inputs, float dt) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->pending = integrator->state.val + inputs[0].as.f32 * integrator->gain * dt;
    return cs_f32(integrator->pending);
}

static void integrator_commit(CsNode *node) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->state.val = integrator->pending;
}

static CsValue unit_delay_previous(const CsNode *node) {
    return cs_f32(((const CsUnitDelay *)node)->state.prev);
}

static CsValue unit_delay_step(CsNode *node, const CsValue *inputs, float dt) {
    (void)dt;
    ((CsUnitDelay *)node)->pending = inputs[0].as.f32;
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

static CsValue temperature_relay(CsNode *node, const CsValue *inputs, float dt) {
    (void)node;
    (void)dt;
    return inputs[0];
}

const CsNodeType CsPidType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = pid_prepare,
    .commit = pid_commit,
};

const CsNodeType CsGainType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = gain_node_step,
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

const CsNodeType CsUnitDelayType = {
    .sample_type = CS_VALUE_F32,
    .input_count = 1,
    .step = unit_delay_step,
    .commit = unit_delay_commit,
    .previous_output = unit_delay_previous,
};

const CsNodeType CsTemperatureRelayType = {
    .sample_type = CS_VALUE_TEMPERATURE,
    .input_count = 1,
    .step = temperature_relay,
};
