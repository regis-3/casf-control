#include "control_model_ops.h"

#include <math.h>

static void const_source(float dt, float *p, const uint32_t *in, const uint32_t *out,
                         const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)in; (void)state; (void)next;
    p[out[0]] = p[cfg[0]];
}

static void integrator(float dt, float *p, const uint32_t *in, const uint32_t *out,
                       const uint32_t *cfg, const uint32_t *state, float *next) {
    next[0] = p[state[0]] + p[in[0]] * p[cfg[0]] * dt;
    p[out[0]] = next[0];
}

static void kinematics_cos(float dt, float *p, const uint32_t *in, const uint32_t *out,
                           const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float divisor = fmaxf(p[cfg[0]], fabsf(cosf(p[in[1]])));
    p[out[0]] = p[in[0]] / divisor;
}

static void pid(float dt, float *p, const uint32_t *in, const uint32_t *out,
                const uint32_t *cfg, const uint32_t *state, float *next) {
    const float limit = p[cfg[2]];
    const float error = p[in[0]];
    next[0] = fmaxf(-limit, fminf(limit, p[state[0]] + error * p[cfg[1]] * dt));
    p[out[0]] = p[cfg[0]] * error + next[0];
}

static void subtractor(float dt, float *p, const uint32_t *in, const uint32_t *out,
                       const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]] - p[in[1]];
}

static void clamp(float dt, float *p, const uint32_t *in, const uint32_t *out,
                  const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    const float limit = p[cfg[0]];
    p[out[0]] = fmaxf(-limit, fminf(limit, p[in[0]]));
}

static void motor_inertia_1d(float dt, float *p, const uint32_t *in, const uint32_t *out,
                             const uint32_t *cfg, const uint32_t *state, float *next) {
    const float torque = p[in[0]] * p[cfg[2]];
    const float alpha = (torque - p[cfg[1]] * p[state[0]]) / p[cfg[0]];
    next[0] = p[state[0]] + alpha * dt;
    next[1] = p[state[1]] + next[0] * dt;
    p[out[0]] = next[0];
    p[out[1]] = next[1];
}

static void gain(float dt, float *p, const uint32_t *in, const uint32_t *out,
                 const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)state; (void)next;
    p[out[0]] = p[in[0]] * p[cfg[0]];
}

static void mux2(float dt, float *p, const uint32_t *in, const uint32_t *out,
                 const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    const float selector = p[in[0]];
    /* Python round(selector) == 1 only for this open interval (ties to even). */
    p[out[0]] = (selector > 0.5f && selector < 1.5f) ? p[in[2]] : p[in[1]];
}

static void zoh(float dt, float *p, const uint32_t *in, const uint32_t *out,
                const uint32_t *cfg, const uint32_t *state, float *next) {
    (void)dt; (void)cfg; (void)state; (void)next;
    p[out[0]] = p[in[0]];
}

const ControlModelOpSpec control_model_ops[CONTROL_MODEL_OP_COUNT] = {
    [CONTROL_MODEL_OP_CONST_SOURCE] = {0, 1, 1, 0, const_source},
    [CONTROL_MODEL_OP_INTEGRATOR] = {1, 1, 1, 1, integrator},
    [CONTROL_MODEL_OP_KINEMATICS_COS] = {2, 1, 1, 0, kinematics_cos},
    [CONTROL_MODEL_OP_PID_ADVANCED] = {1, 1, 3, 1, pid},
    [CONTROL_MODEL_OP_PID_BASIC] = {1, 1, 3, 1, pid},
    [CONTROL_MODEL_OP_SUBTRACTOR] = {2, 1, 0, 0, subtractor},
    [CONTROL_MODEL_OP_CLAMP] = {1, 1, 1, 0, clamp},
    [CONTROL_MODEL_OP_MOTOR_INERTIA_1D] = {1, 2, 3, 2, motor_inertia_1d},
    [CONTROL_MODEL_OP_GAIN] = {1, 1, 1, 0, gain},
    [CONTROL_MODEL_OP_MUX2] = {3, 1, 0, 0, mux2},
    [CONTROL_MODEL_OP_ZOH] = {1, 1, 0, 0, zoh},
    [CONTROL_MODEL_OP_UNIT_DELAY] = {1, 1, 0, 1, 0}
};
