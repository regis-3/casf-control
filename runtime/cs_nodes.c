/* Adapt built-in scalar operators to the CsNodeType contract.
 * Initializers decode named parameters and initial state. Stateful step
 * callbacks write pending values for the executor to commit.
 */

#include "cs_nodes.h"
#include "cs_node_wire.h"

#include <math.h>

typedef struct { const char *name; float *value; } Field;

static bool read_fields(CsArray values, const Field *fields, size_t field_count) {
    uint32_t seen = 0;
    while (values.count) {
        const char *name = cs_wire_name(&values);
        float value;
        if (!name || !cs_wire_f32(&values, &value) || !isfinite(value)) return false;
        size_t field = 0;
        while (field < field_count && strcmp(name, fields[field].name) != 0) ++field;
        if (field == field_count) return false;
        const uint32_t bit = UINT32_C(1) << field;
        if (seen & bit) return false;
        seen |= bit;

        *fields[field].value = value;
    }
    return true;
}

static bool pid_init(CsNode *node, const CsNodeConfig *config) {
    CsPid pid = {.params = {.kp = 1.0f, .i_limit = 1e9f}};
    const Field parameters[] = {
        {"kp", &pid.params.kp}, {"ki", &pid.params.ki}, {"kd", &pid.params.kd},
        {"i_limit", &pid.params.i_limit}, {"d_tau", &pid.params.d_tau},
    };
    const Field state[] = {
        {"integral", &pid.state.integral}, {"previous_error", &pid.state.previous_error},
        {"derivative", &pid.state.derivative},
    };
    if (!read_fields(config->params, parameters, sizeof parameters / sizeof parameters[0]) ||
        !read_fields(config->initial_state, state, sizeof state / sizeof state[0]) ||
        pid.params.i_limit < 0.0f || pid.params.d_tau < 0.0f) return false;
    if (node) *(CsPid *)node = pid;
    return true;
}

static bool gain_init(CsNode *node, const CsNodeConfig *config) {
    CsGain gain = {.k = 1.0f};
    const Field parameter = {"k", &gain.k};
    if (config->initial_state.count || !read_fields(config->params, &parameter, 1)) return false;
    if (node) *(CsGain *)node = gain;
    return true;
}

static float pid_prepare(CsNode *node, float error, float dt) {
    CsPid *pid = (CsPid *)node;
    pid->pending = pid->state;
    return cs_pid_step(error, dt, &pid->params, &pid->pending);
}

static void pid_commit(CsNode *node) {
    CsPid *pid = (CsPid *)node;
    pid->state = pid->pending;
}

float cs_gain_step(const CsGain *gain, float input) {
    return input * gain->k;
}

static float gain_node_step(CsNode *node, float input, float dt) {
    (void)dt;
    return cs_gain_step((const CsGain *)node, input);
}

const CsNodeType cs_pid_type = {
    .name = "PID", .input = "in", .output = "out", .size = sizeof(CsPid),
    .init = pid_init, .step = pid_prepare, .commit = pid_commit,
};

const CsNodeType cs_gain_type = {
    .name = "Gain", .input = "in", .output = "out", .size = sizeof(CsGain),
    .init = gain_init, .step = gain_node_step,
};

static bool stateless_init(CsNode *node, const CsNodeConfig *config) {
    (void)node;
    return config->params.count == 0 && config->initial_state.count == 0;
}

static float subtractor_step(CsNode *node, float left, float right, float dt) {
    (void)node;
    (void)dt;
    return left - right;
}

static bool clamp_init(CsNode *node, const CsNodeConfig *config) {
    CsClamp clamp = {.limit = 1.0f};
    const Field field = {"limit", &clamp.limit};
    if (config->initial_state.count || !read_fields(config->params, &field, 1) || clamp.limit < 0.0f)
        return false;
    if (node) *(CsClamp *)node = clamp;
    return true;
}

static float clamp_step(CsNode *node, float input, float dt) {
    (void)dt;
    const float limit = ((const CsClamp *)node)->limit;
    return fmaxf(-limit, fminf(limit, input));
}

const CsNodeType cs_subtractor_type = {
    .name = "Subtractor", .output = "out", .size = sizeof(CsNode),
    .init = stateless_init, .step_binary = subtractor_step,
};

const CsNodeType cs_clamp_type = {
    .name = "Clamp", .input = "in", .output = "out", .size = sizeof(CsClamp),
    .init = clamp_init, .step = clamp_step,
};

static float adder_step(CsNode *node, float left, float right, float dt) {
    (void)node;
    (void)dt;
    return left + right;
}

const CsNodeType cs_adder_type = {
    .name = "Adder", .output = "out", .size = sizeof(CsNode),
    .init = stateless_init, .step_binary = adder_step,
};

static bool integrator_init(CsNode *node, const CsNodeConfig *config) {
    CsIntegrator integrator = {.gain = 1.0f};
    const Field gain = {"gain", &integrator.gain};
    const Field initial = {"val", &integrator.state.val};
    if (!read_fields(config->params, &gain, 1) ||
        !read_fields(config->initial_state, &initial, 1)) return false;
    if (node) *(CsIntegrator *)node = integrator;
    return true;
}

static float integrator_step(CsNode *node, float input, float dt) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->pending = integrator->state.val + input * integrator->gain * dt;
    return integrator->pending;
}

static void integrator_commit(CsNode *node) {
    CsIntegrator *integrator = (CsIntegrator *)node;
    integrator->state.val = integrator->pending;
}

const CsNodeType cs_integrator_type = {
    .name = "Integrator", .input = "in", .output = "out", .size = sizeof(CsIntegrator),
    .init = integrator_init, .step = integrator_step, .commit = integrator_commit,
};

static bool unit_delay_init(CsNode *node, const CsNodeConfig *config) {
    CsUnitDelay delay = {0};
    const Field initial = {"prev", &delay.state.prev};
    if (config->params.count || !read_fields(config->initial_state, &initial, 1)) return false;
    if (node) *(CsUnitDelay *)node = delay;
    return true;
}

static float unit_delay_previous(const CsNode *node) {
    return ((const CsUnitDelay *)node)->state.prev;
}

static float unit_delay_step(CsNode *node, float input, float dt) {
    (void)dt;
    ((CsUnitDelay *)node)->pending = input;
    return unit_delay_previous(node);
}

static void unit_delay_commit(CsNode *node) {
    CsUnitDelay *delay = (CsUnitDelay *)node;
    delay->state.prev = delay->pending;
}

const CsNodeType cs_unit_delay_type = {
    .name = "UnitDelay", .input = "in", .output = "out", .size = sizeof(CsUnitDelay),
    .init = unit_delay_init, .step = unit_delay_step, .commit = unit_delay_commit,
    .previous_output = unit_delay_previous,
};
